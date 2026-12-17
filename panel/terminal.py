"""Terminal web por aplicação: shell dentro do container, via WebSocket, com reautenticação, limites e gravação da sessão.

Regras: desligado por padrão (global e por aplicação); só administrador; senha (e 2FA, quando exigido) a cada abertura;
ticket de uso único; limite de sessões simultâneas, de inatividade e de duração; auditoria e gravação (.cast) da saída."""
import codecs
import fcntl
import json
import os
import pty
import re
import secrets
import select
import struct
import subprocess
import termios
import threading
import time
from pathlib import Path

from . import security

TICKET_TTL = 30
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]")


class Session:
    def __init__(self, sid, user, app, container, server, ip):
        self.id, self.user, self.app, self.container, self.server, self.ip = sid, user, app, container, server, ip
        self.started = time.time()
        self.last = self.started
        self.bytes_out = self.bytes_in = 0
        self.kill_reason = ""
        self.abort = None


class TerminalMixin:
    def _terminal_init(self):
        self._tickets, self._tsessions, self._tfail = {}, {}, {}
        self._tlock = threading.Lock()

    # ------------------------------------------------------------------ política
    def terminal_policy(self):
        g = self.db.setting

        def n(k, d, lo, hi):
            try:
                return max(lo, min(hi, int(g(k) or d)))
            except ValueError:
                return d
        return {"enabled": g("terminal_enabled") == "1", "need_2fa": g("terminal_need_2fa") != "0",
                "idle_minutes": n("terminal_idle_min", 15, 1, 240), "max_minutes": n("terminal_max_min", 60, 5, 720),
                "max_sessions": n("terminal_max_sessions", 4, 1, 20), "retention_days": n("terminal_retention_days", 90, 1, 3650)}

    def terminal_policy_set(self, actor, d):
        self.require(actor, "admin")
        if "enabled" in d:
            self.db.set_setting("terminal_enabled", "1" if d["enabled"] else "0")
        if "need_2fa" in d:
            self.db.set_setting("terminal_need_2fa", "1" if d["need_2fa"] else "0")
        for key, name, lo, hi in (("idle_minutes", "terminal_idle_min", 1, 240), ("max_minutes", "terminal_max_min", 5, 720),
                                  ("max_sessions", "terminal_max_sessions", 1, 20), ("retention_days", "terminal_retention_days", 1, 3650)):
            if key in d:
                try:
                    v = int(d[key])
                except (TypeError, ValueError):
                    raise self.Error(f"{key}: informe um número") from None
                if not lo <= v <= hi:
                    raise self.Error(f"{key}: entre {lo} e {hi}")
                self.db.set_setting(name, str(v))
        self.db.audit(actor["username"], "terminal.politica", ",".join(sorted(d)))
        return self.terminal_policy()

    def terminal_app_set(self, actor, app_id, enabled):
        self.require(actor, "admin")
        a = self.get_app(app_id)
        self.db.x("UPDATE apps SET terminal_enabled=? WHERE id=?", (1 if enabled else 0, app_id))
        self.db.audit(actor["username"], "terminal.app_ligado" if enabled else "terminal.app_desligado", a["name"])
        return self.terminal_info(actor, app_id)

    # ------------------------------------------------------------------ consulta
    def _terminal_targets(self, a):
        act, _ = self.placements(a, persist=False)
        res = []
        for pl in act:
            eng = self.engine.for_server(pl["server"])
            state = next((c["state"] for c in eng.list_containers() if c["name"] == pl["name"]), "absent")
            res.append({"idx": pl["idx"], "container": pl["name"], "where": pl["where"], "state": state})
        return res

    def terminal_info(self, actor, app_id):
        a = self.get_app(app_id)
        pol = self.terminal_policy()
        return {"global_enabled": pol["enabled"], "app_enabled": bool(a["terminal_enabled"]), "need_2fa": pol["need_2fa"],
                "has_2fa": bool(actor.get("totp_enabled")), "can_open": actor["role"] == "admin" and pol["enabled"] and bool(a["terminal_enabled"]),
                "containers": self._terminal_targets(a), "idle_minutes": pol["idle_minutes"], "max_minutes": pol["max_minutes"]}

    # ------------------------------------------------------------------ abertura
    def _terminal_throttle(self, username):
        now = time.time()
        fails = [t for t in self._tfail.get(username, []) if now - t < 600]
        self._tfail[username] = fails
        if len(fails) >= 5:
            raise self.Error("muitas confirmações incorretas; aguarde 10 minutos", 429)

    def terminal_ticket(self, actor, app_id, d, ip=""):
        self.require(actor, "admin")
        pol = self.terminal_policy()
        a = self.get_app(app_id)
        if not pol["enabled"]:
            raise self.Error("o terminal web está desligado (Configurações → Terminal web)", 403)
        if not a["terminal_enabled"]:
            raise self.Error("o terminal está desligado nesta aplicação; um administrador precisa ligá-lo na aba Terminal", 403)
        self._terminal_throttle(actor["username"])
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if pol["need_2fa"] and not u["totp_enabled"]:
            raise self.Error("ative a verificação em duas etapas na sua conta para usar o terminal (Configurações → Minha conta)", 403)
        if not security.verify_password(str(d.get("password", "")), u["pass_hash"]) or (u["totp_enabled"] and not self._check_2fa(u, d.get("code", ""))):
            self._tfail.setdefault(actor["username"], []).append(time.time())
            self.db.audit(actor["username"], "terminal.confirmacao_falhou", a["name"], "", ip)
            raise self.Error("senha ou código incorretos", 401)
        targets = self._terminal_targets(a)
        idx = int(d.get("replica", 0) or 0)
        t = next((x for x in targets if x["idx"] == idx), None)
        if not t:
            raise self.Error("réplica inexistente")
        if t["state"] != "running":
            raise self.Error(f"o container {t['container']} não está em execução ({t['state']})", 409)
        with self._tlock:
            now = time.time()
            for k in [k for k, v in self._tickets.items() if v["exp"] < now]:
                del self._tickets[k]
            tk = secrets.token_urlsafe(24)
            self._tickets[tk] = {"exp": now + TICKET_TTL, "user": actor["username"], "uid": actor["id"], "app_id": app_id, "idx": idx, "ip": ip}
        return {"ticket": tk, "expires_in": TICKET_TTL, "container": t["container"], "where": t["where"]}

    def terminal_session(self, ticket, ip):
        """Consome o ticket (uso único) e cria a sessão; chamado pelo handler do WebSocket."""
        with self._tlock:
            tk = self._tickets.pop(ticket or "", None)
        if not tk or tk["exp"] < time.time():
            raise self.Error("ticket inválido ou expirado", 401)
        if tk["ip"] and tk["ip"] != ip:
            raise self.Error("ticket emitido para outro endereço", 401)
        u = self.db.one("SELECT username, role, disabled FROM users WHERE id=?", (tk["uid"],))
        if not u or u["disabled"] or u["role"] != "admin":
            raise self.Error("usuário sem permissão", 403)
        pol = self.terminal_policy()
        a = self.get_app(tk["app_id"])
        if not pol["enabled"] or not a["terminal_enabled"]:
            raise self.Error("terminal desligado", 403)
        t = next((x for x in self._terminal_targets(a) if x["idx"] == tk["idx"]), None)
        if not t or t["state"] != "running":
            raise self.Error("container não está em execução", 409)
        with self._tlock:
            if len(self._tsessions) >= pol["max_sessions"]:
                raise self.Error(f"limite de {pol['max_sessions']} sessões simultâneas atingido", 429)
            sess = Session(secrets.token_hex(6), u["username"], a, t["container"], next((p["server"] for p in self.placements(a, persist=False)[0] if p["idx"] == tk["idx"]), None), ip)
            self._tsessions[sess.id] = sess
        return sess

    # ------------------------------------------------------------------ execução
    def terminal_run(self, sess, ws, abort=None):
        """Ponte entre o WebSocket e o shell (pty). Bloqueia até a sessão terminar."""
        pol = self.terminal_policy()
        sess.abort = abort
        tdir = Path(self.cfg.data_dir) / "terminal"
        tdir.mkdir(parents=True, exist_ok=True)
        os.chmod(tdir, 0o700)
        cast = tdir / f"{time.strftime('%Y%m%d-%H%M%S')}-{sess.user}-{sess.container}-{sess.id}.cast"
        fd = os.open(cast, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        castf = os.fdopen(fd, "w", encoding="utf-8")
        castf.write(json.dumps({"version": 2, "width": 80, "height": 24, "timestamp": int(sess.started), "title": f"{sess.container} ({sess.user})", "env": {"TERM": "xterm-256color"}}) + "\n")
        self.db.x("INSERT INTO terminal_sessions(id,user,app_id,app_name,container,server,ip,started,rec_file) VALUES(?,?,?,?,?,?,?,?,?)",
                  (sess.id, sess.user, sess.app["id"], sess.app["name"], sess.container, (sess.server or {}).get("name", ""), sess.ip, sess.started, cast.name))
        self.db.audit(sess.user, "terminal.abriu", f"{sess.app['name']}/{sess.container}", f"sessão {sess.id}", sess.ip)
        reason = "encerrada pelo usuário"
        master, slave = pty.openpty()
        proc = None
        try:
            argv, env = self.engine.for_server(sess.server).terminal_command(sess.container)
            proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True, close_fds=True)
        except OSError as e:
            reason = f"falha ao iniciar: {e.strerror}"
            self._finish_terminal(sess, castf, reason)
            os.close(master)
            os.close(slave)
            ws.close(1011, "falha ao iniciar")
            return
        os.close(slave)
        done = threading.Event()
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        castlock = threading.Lock()

        def pump():
            try:
                while not done.is_set():
                    r, _, _ = select.select([master], [], [], 0.5)
                    if not r:
                        if proc.poll() is not None:
                            break
                        continue
                    try:
                        data = os.read(master, 8192)
                    except OSError:
                        break
                    if not data:
                        break
                    sess.last = time.time()
                    sess.bytes_out += len(data)
                    with castlock:
                        castf.write(json.dumps([round(time.time() - sess.started, 4), "o", dec.decode(data)]) + "\n")
                        castf.flush()
                    ws.send_bytes(data)
            except Exception:  # noqa: BLE001
                pass
            finally:
                done.set()
                try:
                    code = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    code = None
                try:
                    ws.send_text(json.dumps({"t": "exit", "code": code}))
                    ws.close()
                except Exception:  # noqa: BLE001
                    pass
                if sess.abort:
                    try:
                        sess.abort()
                    except Exception:  # noqa: BLE001
                        pass

        def watchdog():
            nonlocal reason
            while not done.wait(2):
                now = time.time()
                why = sess.kill_reason
                if not why and now - sess.last > pol["idle_minutes"] * 60:
                    why = f"encerrada por inatividade ({pol['idle_minutes']} min)"
                elif not why and now - sess.started > pol["max_minutes"] * 60:
                    why = f"duração máxima atingida ({pol['max_minutes']} min)"
                if why:
                    reason = why
                    try:
                        ws.send_text(json.dumps({"t": "info", "msg": why}))
                    except Exception:  # noqa: BLE001
                        pass
                    done.set()
                    self._kill_proc(proc)
                    if sess.abort:
                        try:
                            sess.abort()
                        except Exception:  # noqa: BLE001
                            pass
                    return

        threading.Thread(target=pump, daemon=True).start()
        threading.Thread(target=watchdog, daemon=True).start()
        try:
            while not done.is_set():
                op, data = ws.recv()
                sess.last = time.time()
                if op == 0x2:
                    sess.bytes_in += len(data)
                    os.write(master, data)
                else:
                    try:
                        m = json.loads(data)
                    except ValueError:
                        continue
                    if m.get("t") == "resize":
                        cols, rows = max(20, min(int(m.get("cols", 80)), 500)), max(5, min(int(m.get("rows", 24)), 200))
                        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except Exception:  # noqa: BLE001  (WSClosed, OSError, ...)
            pass
        finally:
            done.set()
            self._kill_proc(proc)
            time.sleep(0.2)
            try:
                os.close(master)
            except OSError:
                pass
            self._finish_terminal(sess, castf, reason)

    @staticmethod
    def _kill_proc(proc):
        if proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, 15)
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, 9)
                except OSError:
                    pass

    def _finish_terminal(self, sess, castf, reason):
        try:
            castf.close()
        except OSError:
            pass
        with self._tlock:
            self._tsessions.pop(sess.id, None)
        now = time.time()
        self.db.x("UPDATE terminal_sessions SET ended=?, bytes_out=?, bytes_in=?, reason=? WHERE id=?", (now, sess.bytes_out, sess.bytes_in, reason, sess.id))
        self.db.audit(sess.user, "terminal.fechou", f"{sess.app['name']}/{sess.container}", f"sessão {sess.id}; {int(now - sess.started)}s; {reason}", sess.ip)

    # ------------------------------------------------------------------ gestão
    def terminal_sessions(self, actor):
        self.require(actor, "admin")
        rows = self.db.q("SELECT id,user,app_id,app_name,container,server,ip,started,ended,bytes_out,bytes_in,reason FROM terminal_sessions ORDER BY started DESC LIMIT 60")
        with self._tlock:
            live = set(self._tsessions)
        for r in rows:
            r["active"] = r["id"] in live
        return {"sessions": rows, "policy": self.terminal_policy()}

    def terminal_kill(self, actor, sid):
        self.require(actor, "admin")
        with self._tlock:
            s = self._tsessions.get(sid)
        if not s:
            raise self.Error("sessão não está ativa", 404)
        s.kill_reason = f"encerrada por {actor['username']}"
        self.db.audit(actor["username"], "terminal.encerrou", s.container, f"sessão {sid} de {s.user}")
        return {"ok": True}

    def terminal_recording(self, actor, sid):
        self.require(actor, "admin")
        r = self.db.one("SELECT rec_file, user, container FROM terminal_sessions WHERE id=?", (sid,))
        if not r or not r["rec_file"]:
            raise self.Error("gravação não encontrada", 404)
        f = Path(self.cfg.data_dir) / "terminal" / os.path.basename(r["rec_file"])
        if not f.is_file():
            raise self.Error("a gravação foi removida pela retenção", 404)
        self.db.audit(actor["username"], "terminal.viu_gravacao", r["container"], f"sessão {sid} de {r['user']}")
        out = []
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if len(ev) == 3 and ev[1] == "o":
                out.append(ev[2])
        txt = ANSI.sub("", "".join(out)).replace("\r\n", "\n").replace("\r", "\n")
        return {"text": txt[-400_000:], "truncated": len(txt) > 400_000, "file": f.name}

    def terminal_cast_file(self, actor, sid):
        self.require(actor, "admin")
        r = self.db.one("SELECT rec_file FROM terminal_sessions WHERE id=?", (sid,))
        f = Path(self.cfg.data_dir) / "terminal" / os.path.basename(r["rec_file"] if r else "x")
        if not r or not f.is_file():
            raise self.Error("gravação não encontrada", 404)
        self.db.audit(actor["username"], "terminal.baixou_gravacao", sid)
        return f.read_bytes(), f.name

    def terminal_cleanup(self):
        days = self.terminal_policy()["retention_days"]
        cutoff = time.time() - days * 86400
        tdir = Path(self.cfg.data_dir) / "terminal"
        if tdir.is_dir():
            for f in tdir.glob("*.cast"):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass
        self.db.x("UPDATE terminal_sessions SET rec_file='' WHERE started<?", (cutoff,))
        self.db.x("DELETE FROM terminal_sessions WHERE started<?", (cutoff - 400 * 86400,))

    def terminal_shutdown(self):
        with self._tlock:
            for s in self._tsessions.values():
                s.kill_reason = "painel em encerramento"
