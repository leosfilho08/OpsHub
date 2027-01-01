"""Segurança de contas (2FA por aplicativo autenticador, sessões) e checklist de prontidão para produção."""
import json
import os
import shutil
import time
from typing import Any
from urllib.parse import quote

from .area import Area
from . import security



def env_steps(line) -> tuple[str, str, str, str]:
    """Passo a passo do que se muda em uma variável do painel."""
    return ("No servidor do painel, abra o arquivo `~/.opsteira/panel.env`", f"Acrescente ou corrija a linha `{line}` e salve", "Reinicie o painel com `./scripts/opsteira.sh restart`", "Volte aqui e confira")


def scan_link(apps) -> str:
    """Onde ligar a varredura: na primeira aplicação sem ela ou, sem aplicações, na lista."""
    off = next((a for a in apps if not a["trivy"]), None)
    return f"#/apps/{off['id']}/flow" if off else "#/apps"

class AccountMixin(Area):
    # ------------------------------------------------------------------ política
    def security_policy(self) -> dict[str, Any]:
        g = self.db.setting
        return {"require_2fa": g("require_2fa") == "1", "idle_minutes": self.cfg.idle_minutes, "session_hours": self.cfg.session_hours,
                "backup_copy_to": g("panel_backup_copy_to"), "trusted_proxies": self.cfg.trusted_proxies, "tls": bool(self.cfg.tls_cert)}

    def security_policy_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        if "require_2fa" in d:
            if d["require_2fa"] and not self.db.one("SELECT 1 FROM users WHERE id=? AND totp_enabled=1", (actor["id"],)):
                raise self.Error("ative a verificação em duas etapas na sua própria conta antes de exigi-la dos administradores")
            self.db.set_setting("require_2fa", "1" if d["require_2fa"] else "0")
        if "backup_copy_to" in d:
            p = str(d["backup_copy_to"]).strip()
            if p:
                if not os.path.isabs(p):
                    raise self.Error("informe um caminho absoluto (ex.: /mnt/backup-externo/opsteira)")
                try:
                    os.makedirs(p, exist_ok=True)
                    probe = os.path.join(p, ".opsteira-write-test")
                    open(probe, "w").write("ok")
                    os.unlink(probe)
                except OSError as e:
                    raise self.Error(f"não consegui gravar em {p}: {e.strerror}") from e
            self.db.set_setting("panel_backup_copy_to", p)
        self.db.audit(actor["username"], "seguranca.politica", ",".join(sorted(d)))
        return self.security_policy()

    def _must_2fa(self, u) -> bool:
        return bool(self.db.setting("require_2fa") == "1" and u["role"] == "admin" and not u["totp_enabled"])

    # ------------------------------------------------------------------ 2FA
    def _check_2fa(self, u, code) -> bool:
        code = str(code or "").strip()
        c = security.totp_verify(u["totp_secret"], code, last=u["totp_last"] or 0)
        if c:
            self.db.x("UPDATE users SET totp_last=? WHERE id=?", (c, u["id"]))
            return True
        h = security.recovery_hash(code)
        rec = json.loads(u["recovery"] or "[]")
        if h in rec and len(code.replace("-", "")) >= 6 and not code.isdigit():
            rec.remove(h)
            self.db.x("UPDATE users SET recovery=? WHERE id=?", (json.dumps(rec), u["id"]))
            self.db.audit(u["username"], "2fa.codigo_de_recuperacao_usado", "", f"restam {len(rec)}")
            return True
        return False

    def twofa_status(self, actor) -> dict[str, Any]:
        u = self.db.one("SELECT totp_enabled, totp_secret, recovery FROM users WHERE id=?", (actor["id"],))
        return {"enabled": bool(u["totp_enabled"]), "pending": bool(u["totp_secret"] and not u["totp_enabled"]),
                "recovery_left": len(json.loads(u["recovery"] or "[]")), "required": self.db.setting("require_2fa") == "1" and actor["role"] == "admin"}

    def twofa_setup(self, actor, password) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        if u["totp_enabled"]:
            raise self.Error("a verificação em duas etapas já está ativa; desative antes de gerar outra chave")
        secret = security.totp_new_secret()
        self.db.x("UPDATE users SET totp_secret=?, totp_enabled=0, totp_last=0 WHERE id=?", (self.db.seal(secret), u["id"]))
        issuer = self.brand()["name"]
        uri = f"otpauth://totp/{quote(issuer)}:{quote(u['username'])}?secret={secret}&issuer={quote(issuer)}&digits=6&period=30"
        return {"secret": secret, "uri": uri, "issuer": issuer, "account": u["username"]}

    def twofa_enable(self, actor, code) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not u["totp_secret"] or u["totp_enabled"]:
            raise self.Error("gere uma chave primeiro")
        c = security.totp_verify(u["totp_secret"], code)
        if not c:
            raise self.Error("código incorreto: confira o relógio do celular e tente o próximo código")
        codes = security.new_recovery_codes()
        self.db.x("UPDATE users SET totp_enabled=1, totp_last=?, recovery=? WHERE id=?", (c, json.dumps([security.recovery_hash(x) for x in codes]), u["id"]))
        self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND token_hash<>?", (u["id"], actor.get("token_hash", "")))
        self.db.audit(u["username"], "2fa.ativado")
        return {"recovery_codes": codes}

    def twofa_disable(self, actor, password, code) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        if not u["totp_enabled"]:
            return {"ok": True}
        if self.db.setting("require_2fa") == "1" and u["role"] == "admin":
            raise self.Error("a política exige verificação em duas etapas para administradores")
        if not self._check_2fa(u, code):
            raise self.Error("código inválido", 401)
        self.db.x("UPDATE users SET totp_enabled=0, totp_secret='', recovery='[]' WHERE id=?", (u["id"],))
        self.db.audit(u["username"], "2fa.desativado")
        return {"ok": True}

    def twofa_regenerate_codes(self, actor, password, code) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]) or not u["totp_enabled"] or not self._check_2fa(u, code):
            raise self.Error("senha ou código incorretos", 401)
        codes = security.new_recovery_codes()
        self.db.x("UPDATE users SET recovery=? WHERE id=?", (json.dumps([security.recovery_hash(x) for x in codes]), u["id"]))
        self.db.audit(u["username"], "2fa.codigos_regenerados")
        return {"recovery_codes": codes}

    def twofa_reset(self, actor, username) -> None:
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u:
            raise self.Error("usuário não encontrado", 404)
        self.db.x("UPDATE users SET totp_enabled=0, totp_secret='', recovery='[]' WHERE id=?", (u["id"],))
        self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        self.db.audit(actor["username"], "2fa.redefinido", username)

    # ------------------------------------------------------------------ sessões
    def sessions(self, actor) -> list[dict[str, Any]]:
        rows = self.db.q("SELECT token_hash, kind, label, created_at, last_seen, expires_at, ip, ua FROM tokens WHERE user_id=? AND kind='session' AND expires_at>? ORDER BY COALESCE(last_seen,created_at,0) DESC", (actor["id"], time.time()))
        return [{"id": r["token_hash"][:12], "current": r["token_hash"] == actor.get("token_hash"), "kind": r["kind"], "label": r["label"] or "", "created_at": r["created_at"],
                 "last_seen": r["last_seen"], "expires_at": r["expires_at"], "ip": r["ip"] or "", "ua": r["ua"] or ""} for r in rows]

    def session_revoke(self, actor, sid) -> None:
        r = self.db.q("SELECT token_hash FROM tokens WHERE user_id=? AND token_hash LIKE ?", (actor["id"], sid[:12] + "%"))
        if len(r) != 1:
            raise self.Error("sessão não encontrada", 404)
        self.db.x("DELETE FROM tokens WHERE token_hash=?", (r[0]["token_hash"],))
        self.db.audit(actor["username"], "sessao.encerrada", sid[:12])

    def sessions_revoke_others(self, actor) -> None:
        self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND token_hash<>?", (actor["id"], actor.get("token_hash", "")))
        self.db.audit(actor["username"], "sessao.outras_encerradas")

    def sessions_revoke_user(self, actor, username) -> None:
        self.require(actor, "admin")
        u = self.db.one("SELECT id FROM users WHERE username=?", (username,))
        if not u:
            raise self.Error("usuário não encontrado", 404)
        self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        self.db.audit(actor["username"], "sessao.usuario_encerrado", username)

    # ------------------------------------------------------------------ prontidão para produção
    def readiness(self) -> dict[str, Any]:
        g = self.db.setting
        now = time.time()
        out = []

        def add(area, name, ok, hint="", level="rec", go="", steps=()) -> None:
            """go: tela onde se resolve. steps: passo a passo do que só se resolve no servidor."""
            out.append({"area": area, "name": name, "ok": bool(ok), "hint": "" if ok else hint, "level": level, "go": "" if ok else go, "steps": [] if ok else list(steps)})

        # dados e segredos
        left = len(self.db.not_aes()) if self.db.vault else 0
        add("Segredos", "Segredos cifrados em repouso (AES-256-GCM)", self.db.vault is not None and left == 0, "reinicie o painel para cifrar os valores restantes", "crit", steps=("No servidor do painel, rode `./scripts/opsteira.sh restart`", "Ao ligar, o painel cifra o que faltava. Volte aqui e confira"))
        key_env = bool(os.environ.get("PANEL_MASTER_KEY"))
        add("Segredos", "Chave mestra fora do disco do painel (PANEL_MASTER_KEY)", key_env, "hoje a chave está em data/master.key, junto do banco. Guarde uma cópia fora desta máquina (gerenciador de senhas) e, idealmente, entregue-a por variável de ambiente",
            steps=("No servidor, rode `python3 -m panel master-key` para ver a chave atual", "Guarde uma cópia em um gerenciador de senhas, fora desta máquina: sem ela, os segredos não abrem mais", *env_steps("PANEL_MASTER_KEY=a chave que apareceu"), "Confira se as aplicações continuam com as variáveis e só então apague `data/master.key`"))
        # acesso
        admins = self.db.q("SELECT username, totp_enabled FROM users WHERE role='admin' AND disabled=0")
        add("Acesso", "Verificação em duas etapas em todos os administradores", admins and all(a["totp_enabled"] for a in admins), "cada administrador ativa em Configurações, Minha conta", "crit", "#/settings/conta")
        add("Acesso", "Verificação em duas etapas exigida por política", g("require_2fa") == "1", "ative em Acesso e login", go="#/access/politica")
        add("Acesso", "Pelo menos dois administradores (continuidade)", len(admins) >= 2, "crie um segundo administrador para não depender de uma pessoa", go="#/users")
        cap = self.captcha_config()
        add("Acesso", "Captcha no login (embutido ou externo)", cap["mode"] != "off", "ative em Acesso e login", go="#/access/captcha")
        add("Acesso", "Recuperação de senha por e-mail funcionando (SMTP + URL pública)", self.reset_enabled(), "configure o e-mail em Integrações, Canais de aviso, o endereço do painel em Rede, Domínios e cadastre e-mails verificados", go="#/integrations/canais" if not g("smtp_host") else "#/network/dominios" if not g("public_url") else "#/users")
        add("Acesso", "Sessões expiram por inatividade", self.cfg.idle_minutes > 0, "defina PANEL_SESSION_IDLE_MINUTES", steps=env_steps("PANEL_SESSION_IDLE_MINUTES=60"))
        # rede
        loop = self.cfg.bind in ("127.0.0.1", "localhost", "::1")
        https = (g("public_url") or "").startswith("https://") or bool(self.cfg.tls_cert)
        add("Rede", "Acesso ao painel por HTTPS", https, "defina o endereço do painel com https:// em Rede, Domínios, ou use PANEL_TLS_CERT/PANEL_TLS_KEY", "crit", "#/network/dominios")
        add("Rede", "Painel não exposto sem HTTPS", loop or bool(self.cfg.tls_cert), "o painel escuta em " + self.cfg.bind + " sem TLS: use PANEL_BIND=127.0.0.1 atrás de um proxy HTTPS", "crit",
            steps=("Antes, deixe o endereço com HTTPS funcionando em Rede, Domínios: depois desta mudança, só ele chega ao painel de outro computador", *env_steps("PANEL_BIND=127.0.0.1")))
        behind = (g("public_url") or "").startswith("https://") and loop and not self.p.network.lan_on()
        add("Rede", "IP real dos clientes configurado atrás do proxy", (not behind) or bool(self.cfg.trusted_proxies), "defina PANEL_TRUSTED_PROXIES=127.0.0.1; senão o bloqueio de login e a auditoria enxergam todos como 127.0.0.1", steps=env_steps("PANEL_TRUSTED_PROXIES=127.0.0.1"))
        # continuidade
        interval = int(g("panel_backup_every_h") or 24)
        last = float(g("panel_last_backup") or 0)
        add("Continuidade", "Backup recente do banco do painel", last and now - last < interval * 3600 * 2, "faça um backup agora (Backups) e confira a agenda", "crit", "#/backups")
        add("Continuidade", "Cópia dos backups fora desta máquina", bool((g("offsite") or g("panel_backup_copy_to")) and not g("offsite_error")), "ligue a cópia fora do servidor em Backups, Ajustes", "crit", "#/backups/ajustes")
        dbs = self.db.q("SELECT name, backup_every_h, last_backup_at FROM databases")
        stale = [d["name"] for d in dbs if not d["last_backup_at"] or now - d["last_backup_at"] > (d["backup_every_h"] or 24) * 3600 * 2]
        add("Continuidade", "Backups dos bancos de dados em dia", not stale, "sem backup recente: " + ", ".join(stale[:4]), go="#/backups")
        du = shutil.disk_usage(self.cfg.data_dir)
        add("Continuidade", "Espaço livre em disco acima de 15%", du.free / (du.used + du.free) > 0.15, f"restam {du.free / (du.used + du.free):.0%} livres", go="#/docker")
        # operação
        ok, _ = self.engine.available()
        add("Operação", "Docker respondendo", ok, "verifique o serviço docker", "crit", steps=("No servidor, rode `sudo systemctl status docker` e leia o motivo", "Ligue de novo com `sudo systemctl restart docker`", "Volte aqui e confira"))
        add("Operação", "Canal de notificação configurado (Slack, Teams, WhatsApp, Telegram ou e-mail)", bool(g("notify_webhook") or g("tg_token") or g("smtp_host") or g("wa_phone_id") or g("notify_urls")), "configure em Integrações, Canais de aviso", go="#/integrations/canais")
        add("Operação", "Alguém de fora avisa se a Opsteira cair", (g("heartbeat_url") and not (self.p.monitoring._heartbeat or {}).get("error")) or now - float(g("readyz_seen") or 0) < 900, "ligue o aviso de queda em Configurações, Avisos", go="#/settings/avisos")
        apps = self.db.q("SELECT id,trivy FROM apps WHERE preview_of IS NULL")
        add("Operação", "Varredura de vulnerabilidades ativa em todas as aplicações", apps and all(a["trivy"] for a in apps), "ative nas configurações de cada aplicação", go=scan_link(apps))
        crit = [c for c in out if not c["ok"] and c["level"] == "crit"]
        return {"checks": out, "score": round(100 * sum(1 for c in out if c["ok"]) / len(out)), "critical_open": len(crit), "total": len(out)}

    def ready(self) -> dict[str, Any]:
        """Prontidão (para balanceador/monitor externo): banco, cofre de segredos, disco e processo não encerrando."""
        now = time.time()
        if now - float(self.db.setting("readyz_seen") or 0) > 60:
            self.db.set_setting("readyz_seen", str(now))
        r = self.ready_state()
        return {"ready": all(r.values()), "checks": r, "uptime_s": int(now - self.p.started_at)}

    def ready_state(self) -> dict[Any, Any]:
        r = {}
        try:
            r["db"] = self.db.conn.execute("SELECT 1").fetchone()[0] == 1
        except Exception:  # noqa: BLE001
            r["db"] = False
        try:
            r["vault"] = self.db.vault is None or self.db.vault.open(self.db.vault.seal("ok")) == "ok"
        except Exception:  # noqa: BLE001
            r["vault"] = False
        du = shutil.disk_usage(self.cfg.data_dir)
        r["disk"] = du.free > 200 * 1024 * 1024
        r["running"] = not self.p.stop_flag.is_set()
        return r
