"""Atualização do próprio painel pela interface (instalações feitas com `git clone`).

Fluxo seguro: verificar (git fetch) → confirmar com a senha → backup do banco → avançar só em "fast-forward" → conferir que o código
compila → ensaiar a versão nova com uma cópia do banco (trial.py) → reiniciar. Se algo falhar depois de avançar, volta ao commit anterior
sozinho, e quem cuida disso depois do reinício é o vigia (bootguard.py). "Reverter" volta ao commit guardado antes da
última atualização. Nunca mexe com árvore suja (alterações locais), nunca atualiza com pipeline rodando e nunca usa shell."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import bootguard, diagnose, security, trial

ROOT = Path(__file__).resolve().parent.parent
SHA_RX = re.compile(r"^[0-9a-f]{40}$")
BRANCH_RX = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")
RESTART_CODE = 75        # != 0: o systemd (Restart=on-failure) sobe o painel de novo


def default_git(args, cwd=ROOT, timeout=90):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def default_compile():
    r = subprocess.run([sys.executable, "-m", "compileall", "-q", str(ROOT / "panel")], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, (r.stdout + r.stderr)[-400:]


class UpdaterMixin:
    git_fn = staticmethod(default_git)
    compile_fn = staticmethod(default_compile)
    rehearse_fn = staticmethod(trial.rehearse)
    update_root = ROOT

    def restart_fn(self):           # sobrescrito nos testes
        os._exit(RESTART_CODE)

    def _g(self, *args, timeout=90):
        return self.git_fn(list(args), cwd=self.update_root, timeout=timeout)

    def _update_branch(self):
        rc, out = self._g("rev-parse", "--abbrev-ref", "HEAD")
        b = out.strip()
        return b if rc == 0 and BRANCH_RX.match(b) and b != "HEAD" else ""

    def own_repository(self):
        """Endereço https de onde este painel foi baixado, sem a senha que estiver nele ("" se não for um clone)."""
        rc, url = self._g("config", "--get", "remote.origin.url")
        url = re.sub(r"^git@([^:/]+):", r"https://\1/", re.sub(r"//[^@/]+@", "//", url.strip()))
        return url if rc == 0 and url.startswith("https://") else ""

    def update_status(self, actor):
        self.require(actor, "admin")
        if not (Path(self.update_root) / ".git").exists():
            return {"supported": False, "reason": "Esta instalação não é um clone do git; atualize pelo instalador (scripts/opshub.sh update) ou baixando a nova versão."}
        rc, sha = self._g("rev-parse", "HEAD")
        branch = self._update_branch()
        rc2, dirty = self._g("status", "--porcelain")
        rc3, url = self._g("config", "--get", "remote.origin.url")
        rc4, msg = self._g("log", "-1", "--format=%s")
        g = self.db.setting
        return {"supported": rc == 0, "sha": sha.strip(), "branch": branch, "dirty": bool(dirty.strip()) if rc2 == 0 else None,
                "remote": re.sub(r"//[^@/]+@", "//", url.strip())[:200] if rc3 == 0 else "", "subject": diagnose.redact(msg.strip())[:120],
                "previous": g("update_prev_sha") or "", "checked_at": float(g("update_checked_at") or 0), "behind": int(g("update_behind") or 0),
                "last_update_at": float(g("update_last_at") or 0), "running": len(self._running), "undone": json.loads(g("update_undone") or "null")}

    def update_check(self, actor):
        self.require(actor, "admin")
        st = self.update_status(actor)
        if not st["supported"]:
            return st
        if not st["branch"]:
            raise self.Error("o repositório está em 'HEAD solto' (sem branch); volte para a branch principal antes de atualizar")
        rc, out = self._g("fetch", "--quiet", "origin", st["branch"], timeout=120)
        if rc != 0:
            raise self.Error("não foi possível consultar o repositório de origem: " + diagnose.redact(out.strip())[-200:])
        rc, n = self._g("rev-list", "--count", f"HEAD..origin/{st['branch']}")
        rc2, log = self._g("log", "--format=%h %s", "-n", "20", f"HEAD..origin/{st['branch']}")
        rc3, ahead = self._g("rev-list", "--count", f"origin/{st['branch']}..HEAD")
        behind = int(n.strip()) if rc == 0 and n.strip().isdigit() else 0
        self.db.set_setting("update_checked_at", str(time.time()))
        self.db.set_setting("update_behind", str(behind))
        st.update(behind=behind, checked_at=time.time(), ahead=int(ahead.strip()) if rc3 == 0 and ahead.strip().isdigit() else 0,
                  changes=[diagnose.redact(x)[:140] for x in log.splitlines()[:20]] if rc2 == 0 else [])
        return st

    def _update_guard(self, actor, d):
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        key = "upd:" + actor["username"]
        if self._count(self._mfa_lim, key) >= 5:
            raise self.Error("muitas tentativas; aguarde 15 minutos", 429)
        if not u or not security.verify_password(str(d.get("password", "")), u["pass_hash"]) or (u["totp_enabled"] and not self._check_2fa(u, d.get("code", ""))):
            self._mfa_lim.fail(key)
            self.db.audit(actor["username"], "painel.atualizacao_confirmacao_falhou", "", "")
            raise self.Error("senha (ou código de 2 etapas) incorreta", 403)
        if self._running:
            raise self.Error("há pipelines rodando; espere terminarem para atualizar o painel", 409)
        rc, dirty = self._g("status", "--porcelain")
        if rc != 0 or dirty.strip():
            raise self.Error("há alterações locais nos arquivos do painel; guarde-as (git stash) antes de atualizar", 409)

    def _schedule_restart(self):
        threading.Timer(1.5, self.restart_fn).start()

    def update_apply(self, actor, d):
        self._update_guard(actor, d)
        branch = self._update_branch()
        if not branch:
            raise self.Error("branch atual desconhecida")
        rc, before = self._g("rev-parse", "HEAD")
        before = before.strip()
        if rc != 0 or not SHA_RX.match(before):
            raise self.Error("não foi possível ler a versão atual")
        chk = self.update_check(actor)
        if chk["behind"] <= 0:
            return {"ok": True, "updated": False, "message": "O painel já está na versão mais recente."}
        saved = self.backup_panel(actor["username"], "update")        # copia o banco antes de mexer no código
        if saved["status"] != "ok":
            raise self.Error("a cópia do banco falhou, e por isso nada foi alterado: " + saved["note"][:200], 500)
        rc, out = self._g("merge", "--ff-only", f"origin/{branch}")
        if rc != 0:
            raise self.Error("a atualização não é um avanço simples (há commits locais ou o histórico mudou); nada foi alterado. " + diagnose.redact(out.strip())[-160:], 409)
        ok, why = self.compile_fn()
        if not ok:
            self._keep_version(actor, before, "o código novo não compilou", why)
        after = self._g("rev-parse", "HEAD")[1].strip()
        self._rehearse(actor, before)
        bootguard.announce(self.cfg.data_dir, before, after)
        self.db.set_setting("update_undone", "")
        self.notifier.settled("update")
        self.db.set_setting("update_prev_sha", before)
        self.db.set_setting("update_last_at", str(time.time()))
        self.db.set_setting("update_behind", "0")
        self.db.audit(actor["username"], "painel.atualizado", before[:7] + " → " + after[:7], f"backup {saved['id']}")
        self._schedule_restart()
        return {"ok": True, "updated": True, "from": before[:7], "to": after[:7], "restarting": True,
                "message": "Atualizado. O painel reinicia em instantes; se a versão nova não abrir, ele volta sozinho para a de antes."}

    def _keep_version(self, actor, before, what, why):
        self._g("reset", "--hard", before)
        self.db.audit(actor["username"], "painel.atualizacao_revertida", before[:7], what)
        raise self.Error(f"{what}, e a versão atual continua no ar: " + diagnose.redact(why)[-200:], 409)

    def _rehearse(self, actor, before):
        if trial.can_rehearse(self.update_root):
            ok, why = self.rehearse_fn(self.update_root, self.cfg.data_dir)
            if not ok:
                self._keep_version(actor, before, "a versão nova não abriu no ensaio", why)

    def update_undone(self):
        """Na partida: se o vigia desfez a última atualização, avisa por quê."""
        note = bootguard.take_undone(self.cfg.data_dir)
        if not note:
            return
        old, new, why = note["from"][:7], note["to"][:7], diagnose.redact(note.get("error") or "o painel fechou logo depois de abrir")[-300:]
        self.db.set_setting("update_undone", json.dumps({"from": old, "to": new, "why": why, "at": note["at"]}))
        self.db.set_setting("update_prev_sha", "")
        self.db.audit("sistema", "painel.atualizacao_revertida", f"{new} → {old}", why)
        self.notifier.send("alert.firing", "A atualização do OpsHub foi desfeita", f"A versão {new} não abriu, e o painel voltou sozinho para a {old}. Motivo: {why}", link="#/doctor", severity="critical", about="update")

    def update_rollback(self, actor, d):
        self._update_guard(actor, d)
        prev = self.db.setting("update_prev_sha") or ""
        if not SHA_RX.match(prev):
            raise self.Error("não há versão anterior guardada para voltar", 409)
        rc, cur = self._g("rev-parse", "HEAD")
        rc2, _ = self._g("cat-file", "-e", prev + "^{commit}")
        if rc2 != 0:
            raise self.Error("a versão anterior não existe mais neste clone", 409)
        rc3, out = self._g("reset", "--hard", prev)
        if rc3 != 0:
            raise self.Error("não foi possível voltar: " + diagnose.redact(out.strip())[-160:], 500)
        self._rehearse(actor, cur.strip())
        bootguard.announce(self.cfg.data_dir, cur.strip(), prev)
        self.db.set_setting("update_prev_sha", "")
        self.db.set_setting("update_last_at", str(time.time()))
        self.db.audit(actor["username"], "painel.revertido", cur.strip()[:7] + " → " + prev[:7], "")
        self._schedule_restart()
        return {"ok": True, "to": prev[:7], "restarting": True, "message": "Versão anterior restaurada. O painel reinicia em instantes."}
