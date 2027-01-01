"""Atualização do próprio painel pela interface (instalações feitas com `git clone`).

Segue as versões numeradas (releases.py) ou, se o administrador quiser, cada mudança que entra na branch.

Fluxo seguro: verificar (git fetch) → confirmar com a senha → backup do banco → avançar só em "fast-forward" → conferir que o código
compila → ensaiar a versão nova com uma cópia do banco (trial.py) → reiniciar. Se algo falhar depois de avançar, volta ao commit anterior
sozinho, e quem cuida disso depois do reinício é o vigia (bootguard.py). "Reverter" volta ao commit guardado antes da
última atualização. Nunca mexe com árvore suja (alterações locais), nunca interrompe um pipeline e nunca usa shell."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .area import Area
from . import __version__, bootguard, diagnose, releases, security, trial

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


def default_compile() -> tuple[bool, Any]:
    r = subprocess.run([sys.executable, "-m", "compileall", "-q", str(ROOT / "panel")], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, (r.stdout + r.stderr)[-400:]


class UpdaterMixin(Area):
    git_fn = staticmethod(default_git)
    compile_fn = staticmethod(default_compile)
    rehearse_fn = staticmethod(trial.rehearse)
    update_root = ROOT

    def restart_fn(self) -> None:           # sobrescrito nos testes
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

    def update_channel(self):
        return self.db.setting("update_channel") or releases.VERSIONS

    def update_channel_set(self, actor, d):
        self.require(actor, "admin")
        channel = d.get("channel")
        if channel not in (releases.VERSIONS, releases.EVERY):
            raise self.Error("escolha versões numeradas ou cada mudança")
        self.db.set_setting("update_channel", channel)
        self.db.audit(actor["username"], "painel.atualizacao_canal", channel, "")
        return self.update_status(actor)

    def update_status(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        if not (Path(self.update_root) / ".git").exists():
            return {"supported": False, "reason": "Esta instalação não é um clone do git; atualize pelo instalador (scripts/opsteira.sh update) ou baixando a nova versão."}
        rc, sha = self._g("rev-parse", "HEAD")
        sha, branch, channel = sha.strip(), self._update_branch(), self.update_channel()
        rc2, dirty = self._g("status", "--porcelain")
        rc3, msg = self._g("log", "-1", "--format=%s")
        g = self.db.setting
        prev = g("update_prev_sha") or ""
        return {"supported": rc == 0, "version": __version__, "exact": releases.name(self._g, sha) == __version__, "sha": sha, "branch": branch,
                "subject": diagnose.redact(msg.strip())[:120], "dirty": bool(dirty.strip()) if rc2 == 0 else None, "remote": self._remote(),
                "channel": channel, "history": releases.installed(self.update_root)[:12], **self._news(branch, channel),
                "previous": prev, "previous_name": releases.name(self._g, prev) if prev else "", "checked_at": float(g("update_checked_at") or 0),
                "last_update_at": float(g("update_last_at") or 0), "running": 0 if self.restart_keeps_work() else len(self.p._running), "undone": json.loads(g("update_undone") or "null")}

    def _remote(self) -> str:
        rc, url = self._g("config", "--get", "remote.origin.url")
        return re.sub(r"//[^@/]+@", "//", url.strip())[:200] if rc == 0 else ""

    def _news(self, branch, channel) -> dict[str, Any]:
        """O que já foi baixado do repositório e ainda não está instalado. Não usa a rede: quem baixa é o Verificar."""
        to = releases.target(self._g, branch, channel)
        found = {"ref": to["ref"], "latest": to["version"], "behind": to["behind"], "news": [], "changes": [], "unnumbered": 0}
        if channel == releases.VERSIONS and not to["behind"]:
            found["unnumbered"] = releases.behind(self._g, f"origin/{branch}")
        if to["behind"]:
            found["news"] = releases.news(self._g, to["ref"], self.update_root)
        if to["behind"] and channel == releases.EVERY:
            rc, log = self._g("log", "--format=%h %s", "-n", "20", f"HEAD..{to['ref']}")
            found["changes"] = [diagnose.redact(x)[:140] for x in log.splitlines()] if rc == 0 else []
        return found

    def update_check(self, actor):
        self.require(actor, "admin")
        if not (Path(self.update_root) / ".git").exists():
            return self.update_status(actor)
        branch = self._update_branch()
        if not branch:
            raise self.Error("o repositório está em 'HEAD solto' (sem branch); volte para a branch principal antes de atualizar")
        rc, out = self._g("fetch", "--quiet", "--force", "--tags", "origin", branch, timeout=120)
        if rc != 0:
            raise self.Error("não foi possível consultar o repositório de origem: " + diagnose.redact(out.strip())[-200:])
        self.db.set_setting("update_checked_at", str(time.time()))
        return self.update_status(actor)

    def _update_guard(self, actor, d) -> None:
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        key = "upd:" + actor["username"]
        if self.p.access._count(self.p.access._mfa_lim, key) >= 5:
            raise self.Error("muitas tentativas; aguarde 15 minutos", 429)
        if not u or not security.verify_password(str(d.get("password", "")), u["pass_hash"]) or (u["totp_enabled"] and not self.p.access._check_2fa(u, d.get("code", ""))):
            self.p.access._mfa_lim.fail(key)
            self.db.audit(actor["username"], "painel.atualizacao_confirmacao_falhou", "", "")
            raise self.Error("senha (ou código de 2 etapas) incorreta", 403)
        if self.p._running and not self.restart_keeps_work():
            raise self.Error("há pipelines rodando; espere terminarem para atualizar o painel", 409)
        rc, dirty = self._g("status", "--porcelain")
        if rc != 0 or dirty.strip():
            raise self.Error("há alterações locais nos arquivos do painel; guarde-as (git stash) antes de atualizar", 409)

    def restart_keeps_work(self) -> bool:
        """Com as rotinas em outro processo (routines.py), reiniciar não interrompe as publicações."""
        return False

    def _schedule_restart(self) -> None:
        threading.Timer(1.5, self.restart_fn).start()

    def update_apply(self, actor, d) -> dict[str, Any]:
        self._update_guard(actor, d)
        rc, before = self._g("rev-parse", "HEAD")
        before = before.strip()
        if rc != 0 or not SHA_RX.match(before):
            raise self.Error("não foi possível ler a versão atual")
        chk = self.update_check(actor)
        if not chk.get("behind"):
            return {"ok": True, "updated": False, "message": "Não há versão nova para instalar."}
        saved = self.p.copies.backup_panel(actor["username"], "update")        # copia o banco antes de mexer no código
        if saved["status"] != "ok":
            raise self.Error("a cópia do banco falhou, e por isso nada foi alterado: " + saved["note"][:200], 500)
        rc, out = self._g("merge", "--ff-only", chk["ref"])
        if rc != 0:
            raise self.Error("a atualização não é um avanço simples (há commits locais ou o histórico mudou); nada foi alterado. " + diagnose.redact(out.strip())[-160:], 409)
        ok, why = self.compile_fn()
        if not ok:
            self._keep_version(actor, before, "o código novo não compilou", why)
        after = self._g("rev-parse", "HEAD")[1].strip()
        self._rehearse(actor, before)
        bootguard.announce(self.cfg.data_dir, before, after)
        self.db.set_setting("update_undone", "")
        self.p.notifier.settled("update")
        self.db.set_setting("update_prev_sha", before)
        self.db.set_setting("update_last_at", str(time.time()))
        old, new = releases.name(self._g, before), releases.name(self._g, after)
        self.db.audit(actor["username"], "painel.atualizado", f"{old} → {new}", f"backup {saved['id']}")
        self._schedule_restart()
        return {"ok": True, "updated": True, "from": old, "to": new, "restarting": True,
                "message": "Atualizado. O painel reinicia em instantes; se a versão nova não abrir, ele volta sozinho para a de antes."}

    def _keep_version(self, actor, before, what, why) -> None:
        self._g("reset", "--hard", before)
        self.db.audit(actor["username"], "painel.atualizacao_revertida", before[:7], what)
        raise self.Error(f"{what}, e a versão atual continua no ar: " + diagnose.redact(why)[-200:], 409)

    def _rehearse(self, actor, before) -> None:
        if trial.can_rehearse(self.update_root):
            ok, why = self.rehearse_fn(self.update_root, self.cfg.data_dir)
            if not ok:
                self._keep_version(actor, before, "a versão nova não abriu no ensaio", why)

    def update_undone(self) -> None:
        """Na partida: se o vigia desfez a última atualização, avisa por quê."""
        note = bootguard.take_undone(self.cfg.data_dir)
        if not note:
            return
        old, new = releases.name(self._g, note["from"]), releases.name(self._g, note["to"])
        why = diagnose.redact(note.get("error") or "o painel fechou logo depois de abrir")[-300:]
        self.db.set_setting("update_undone", json.dumps({"from": old, "to": new, "why": why, "at": note["at"]}))
        self.db.set_setting("update_prev_sha", "")
        self.db.audit("sistema", "painel.atualizacao_revertida", f"{new} → {old}", why)
        self.p.notifier.send("alert.firing", "A atualização da Opsteira foi desfeita", f"A versão {new} não abriu, e o painel voltou sozinho para a {old}. Motivo: {why}", link="#/doctor", severity="critical", about="update")

    def update_rollback(self, actor, d) -> dict[str, Any]:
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
        to = releases.name(self._g, prev)
        self.db.audit(actor["username"], "painel.revertido", f"{releases.name(self._g, cur.strip())} → {to}", "")
        self._schedule_restart()
        return {"ok": True, "to": to, "restarting": True, "message": "Versão anterior restaurada. O painel reinicia em instantes."}
