"""Execução do Ansible pelo painel: inicia, acompanha, cancela, lê o relatório e confere desvios agendados."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import diagnose
from .ansiblespec import TAGS


PROJECT_ANSIBLE = Path(__file__).resolve().parent.parent / "ansible"
LOG_CAP = 240_000


def default_runner(argv, env, cwd, on_line, timeout, holder):
    """Roda o processo, entrega cada linha de saída e devolve o código de saída. holder['proc'] permite cancelar."""
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", stdin=subprocess.DEVNULL, start_new_session=True)
    holder["proc"] = p
    timer = threading.Timer(timeout, lambda: holder.get("kill") and holder["kill"]())
    timer.start()
    try:
        for line in p.stdout:
            on_line(line.rstrip("\n"))
        return p.wait()
    finally:
        timer.cancel()


class AnsibleJobsMixin:
    _ans_lock = threading.Lock()
    _ans_current = None
    ansible_runner = staticmethod(default_runner)

    # ------------------------------------------------------------------ execução
    def _ans_scrub(self, line, secret_values):
        for sv in secret_values:
            if sv and len(sv) >= 4:
                line = line.replace(sv, "***")
        for rx, rep in diagnose._SECRET_RX:
            line = rx.sub(rep, line)
        return line

    def ansible_start(self, actor, d):
        mode = str(d.get("mode", "check"))
        if mode not in ("syntax", "ping", "check", "apply"):
            raise self.Error("modo inválido")
        self.require(actor, "admin" if mode == "apply" else "dev")
        playbook = str(d.get("playbook", "site"))
        if playbook not in ("site", "update"):
            raise self.Error("playbook inválido")
        tags = [t for t in (d.get("tags") or []) if t in TAGS]
        if len(tags) != len(d.get("tags") or []):
            raise self.Error("tag inválida")
        inv, values, secrets = self._ans_inventory(), self._ans_values(), self._ans_secrets()
        limit = [x for x in (d.get("limit") or [])]
        if any(x not in {h["name"] for h in inv} for x in limit):
            raise self.Error("servidor desconhecido em “limitar a”")
        extra = {}
        if playbook == "update":
            ver = str(d.get("version", values.get("panel_repo_version", ""))).strip()
            if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", ver):
                raise self.Error("versão inválida (tag, branch ou commit)")
            extra["panel_repo_version"] = ver
            if d.get("restore_db"):
                extra["restore_db"] = True
        errs = [f for f in self.ansible_findings(values, inv, secrets) if f["level"] == "error"]
        if mode == "syntax":
            errs = []
        elif mode == "ping" or playbook == "update":
            errs = [f for f in errs if f["key"] == "inventory"]
        if errs:
            raise self.Error("resolva antes de continuar: " + " ".join(f["msg"] for f in errs[:3]), 400)
        if not shutil.which("ansible-playbook"):
            raise self.Error("O Ansible não está instalado no servidor do painel. Instale com: sudo apt install -y ansible (ou pipx install ansible)", 501)
        if not self._ans_lock.acquire(blocking=False):
            raise self.Error("já existe uma execução em andamento; aguarde terminar ou cancele", 409)
        try:
            jid = self.db.x("INSERT INTO ansible_jobs(status,mode,playbook,tags,limit_hosts,actor,started_at,log) VALUES('running',?,?,?,?,?,?,'')",
                            (mode, playbook, ",".join(tags), ",".join(limit), actor["username"], time.time()))
            self.db.audit(actor["username"], "ansible.executar", f"{playbook}:{mode}", f"tags={','.join(tags) or 'todas'} limite={','.join(limit) or 'todos'}")
            threading.Thread(target=self._ans_job, args=(jid, mode, playbook, tags, limit, extra, actor["username"]), daemon=True).start()
        except Exception:
            self._ans_lock.release()
            raise
        return {"id": jid}

    def _ans_job(self, jid, mode, playbook, tags, limit, extra, user):
        values, inv, secrets = self._ans_values(), self._ans_inventory(), self._ans_secrets()
        run_dir = Path(self.cfg.data_dir) / "ansible" / "runs" / str(jid)
        run_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(run_dir, 0o700)
        holder, buf, last_flush, state = {}, [], [0.0], {"cancel": False, "size": 0}
        AnsibleJobsMixin._ans_current = (jid, holder, state)
        secret_values = [v for v in secrets.values() if v] + [values.get("ssh_key_path") or ""]
        secret_values = [s for s in secret_values if s and not s.startswith("/")]

        def flush(force=False):
            if force or time.time() - last_flush[0] > 0.8:
                self.db.x("UPDATE ansible_jobs SET log=? WHERE id=?", ("\n".join(buf)[-LOG_CAP:], jid))
                last_flush[0] = time.time()

        def on_line(line):
            line = self._ans_scrub(line, secret_values)
            buf.append(line)
            state["size"] += len(line) + 1
            while state["size"] > LOG_CAP * 1.5 and len(buf) > 50:
                state["size"] -= len(buf.pop(0)) + 1
            flush()
        rc, status, started = 1, "failed", time.time()
        try:
            inv_path, vars_path, sec_path = run_dir / "inventory.yml", run_dir / "vars.json", run_dir / "secrets.json"
            inv_path.write_text(json.dumps(self._ans_inventory_doc(inv, values)))
            ev = {**self._ans_extra_vars(values), **extra}
            vars_path.write_text(json.dumps(ev))
            fd = os.open(sec_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({k: v for k, v in secrets.items() if v}, f)
            base = ["-i", str(inv_path), "-e", f"@{vars_path}", "-e", f"@{sec_path}"]
            if limit:
                base += ["--limit", ",".join(limit)]
            if mode == "ping":
                argv = ["ansible", "all", "-m", "ansible.builtin.ping", *base]
            else:
                argv = ["ansible-playbook", str(PROJECT_ANSIBLE / "playbooks" / f"{playbook}.yml"), *base]
                if mode == "syntax":
                    argv.append("--syntax-check")
                elif mode == "check":
                    argv += ["--check", "--diff"]
                if tags and playbook == "site":
                    argv += ["--tags", ",".join(tags)]
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", str(run_dir)), "LANG": "C.UTF-8", "ANSIBLE_CONFIG": str(PROJECT_ANSIBLE / "ansible.cfg"),
                   "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0", "ANSIBLE_DEPRECATION_WARNINGS": "False", "ANSIBLE_CALLBACKS_ENABLED": "terabits_report",
                   "TB_REPORT_FILE": str(run_dir / "report.json"), "ANSIBLE_LOCAL_TEMP": str(run_dir / "tmp"), "ANSIBLE_HOME": str(run_dir / "home")}
            timeout = int(values.get("run_timeout_minutes", 45)) * 60

            def kill():
                state["cancel"] = state.get("cancel") or "timeout"
                p = holder.get("proc")
                if p and p.poll() is None:
                    try:
                        os.killpg(p.pid, 15)
                    except OSError:
                        p.terminate()
            holder["kill"] = kill
            on_line(f"$ {' '.join(a if not a.startswith('@') else '@<arquivo>' for a in argv[:2])} … ({mode})")
            rc = self.ansible_runner(argv, env, str(PROJECT_ANSIBLE), on_line, timeout, holder)
            if state["cancel"]:
                status = "cancelled" if state["cancel"] is True else "timeout"
            else:
                status = "success" if rc == 0 else "failed"
            report = self._ans_read_report(run_dir / "report.json")
            if report and mode in ("check", "apply") and playbook in ("site", "update"):
                try:
                    self.ansible_report({"username": f"painel:{user}", "role": "admin"}, {**report, "check_mode": mode == "check"})
                except Exception as e:  # noqa: BLE001
                    on_line(f"(não foi possível registrar o resultado no histórico: {e})")
            summary = {k: report.get(k, 0) for k in ("ok", "changed", "failed", "unreachable", "skipped")} if report else {}
            if status == "success" and mode == "check" and summary.get("changed"):
                status = "drift"
            self.db.x("UPDATE ansible_jobs SET status=?, rc=?, finished_at=?, summary=? WHERE id=?", (status, rc, time.time(), json.dumps({**summary, "hosts": (report or {}).get("hosts", [])}), jid))
        except Exception as e:  # noqa: BLE001
            on_line(f"ERRO: {self._ans_scrub(str(e), secret_values)}")
            self.db.x("UPDATE ansible_jobs SET status='failed', rc=?, finished_at=? WHERE id=?", (rc, time.time(), jid))
        finally:
            flush(True)
            for f in ("secrets.json", "vars.json", "inventory.yml"):
                (run_dir / f).unlink(missing_ok=True)       # segredos nunca ficam em disco depois da execução
            shutil.rmtree(run_dir / "tmp", ignore_errors=True)
            shutil.rmtree(run_dir / "home", ignore_errors=True)
            AnsibleJobsMixin._ans_current = None
            self._ans_lock.release()
            # mantém só as 30 últimas pastas de execução
            runs = sorted((p for p in run_dir.parent.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
            for old in runs[:-30]:
                shutil.rmtree(old, ignore_errors=True)
            if status in ("failed",) and mode == "apply":
                self.notifier.send("ansible.failed", "Execução do Ansible falhou", f"{playbook} ({mode}) iniciada por {user}; veja o log na tela Ansible.", link="#/ansible")

    @staticmethod
    def _ans_read_report(path):
        try:
            d = json.loads(Path(path).read_text())
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    def ansible_cancel(self, actor, jid):
        self.require(actor, "dev")
        cur = AnsibleJobsMixin._ans_current
        if not cur or cur[0] != jid:
            raise self.Error("esta execução não está rodando", 404)
        cur[2]["cancel"] = True
        k = cur[1].get("kill")
        if k:
            k()
        self.db.audit(actor["username"], "ansible.cancelar", f"#{jid}")
        return {"ok": True}

    def ansible_jobs(self, actor, jid=None, offset=0):
        self.require(actor, "viewer")
        if jid:
            r = self.db.one("SELECT * FROM ansible_jobs WHERE id=?", (jid,))
            if not r:
                raise self.Error("execução não encontrada", 404)
            log = r["log"] or ""
            return {**self._ans_job_row(r), "log": log[offset:], "size": len(log)}
        return {"jobs": [self._ans_job_row(r) for r in self.db.q("SELECT * FROM ansible_jobs ORDER BY id DESC LIMIT 30")], "running": bool(AnsibleJobsMixin._ans_current)}

    @staticmethod
    def _ans_job_row(r):
        return {"id": r["id"], "status": r["status"], "mode": r["mode"], "playbook": r["playbook"], "tags": [t for t in (r["tags"] or "").split(",") if t], "limit": [t for t in (r["limit_hosts"] or "").split(",") if t],
                "actor": r["actor"], "started_at": r["started_at"], "finished_at": r["finished_at"], "rc": r["rc"], "summary": json.loads(r["summary"] or "{}")}

    # ------------------------------------------------------------------ desvio automático (--check agendado)
    def ansible_drift_tick(self):
        values = self._ans_values()
        days = int(values.get("drift_every_days") or 0)
        if days <= 0 or AnsibleJobsMixin._ans_current or not shutil.which("ansible-playbook"):
            return
        last = self.db.one("SELECT started_at FROM ansible_jobs WHERE mode='check' AND actor='agendador' ORDER BY id DESC LIMIT 1")
        if last and time.time() - last["started_at"] < days * 86400:
            return
        if any(f["level"] == "error" for f in self.ansible_findings(values, self._ans_inventory(), self._ans_secrets())):
            return
        try:
            self.ansible_start({"username": "agendador", "role": "admin"}, {"mode": "check", "playbook": "site"})
        except Exception:  # noqa: BLE001
            pass
