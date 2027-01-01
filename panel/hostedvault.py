"""Vaultwarden hospedado pelo próprio painel: instala, cria a conta, conecta, fecha os cadastros e faz backup diário.

Vaultwarden é um servidor livre compatível com os aplicativos do Bitwarden (não é um produto da Bitwarden). Escolhemos ele porque o
servidor oficial pede bem mais memória e vários containers.
"""
import contextlib
import json
import secrets as _secrets
import time
from typing import Any

from . import legacy, proxy as proxymod
from .area import Area
from .db import next_id
from .secretvault import SecretVaultError
from .secretvault.bitwarden import BitwardenProvider, register_account
from .secretvault.bwcrypto import require_library
from .secretvault.net import call

IMAGE = "vaultwarden/server:1.38.0"
ITEM_KEY = legacy.HOSTED_VAULT
ACCOUNT = "painel@opsteira.local"
PORT, MEMORY = 80, "256m"
BACKUP_EVERY, BACKUP_KEEP = 24 * 3600, 7
START_TIMEOUT = 60


class HostedVaultMixin(Area):
    # Trocados nos testes e na demonstração, onde não existe um servidor de verdade
    vault_register = staticmethod(register_account)
    vault_client: Any = BitwardenProvider

    def _hosted(self, vid) -> tuple[Any, Any]:
        v = self._vault(vid)
        s = self.db.one("SELECT * FROM services WHERE id=?", (v["service_id"],)) if v["service_id"] else None
        if not s:
            raise self.Error("este cofre não é hospedado pelo painel", 409)
        return v, s

    def _hosted_port(self, s):
        return self.db.one("SELECT host_port FROM service_ports WHERE service_id=?", (s["id"],))["host_port"]

    def hosted_vault_view(self, v) -> dict[str, Any] | None:
        s = self.db.one("SELECT * FROM services WHERE id=?", (v["service_id"],)) if v["service_id"] else None
        if not s:
            return None
        env, port = json.loads(s["env"] or "{}"), self._hosted_port(s)
        last = self.db.one("SELECT created_at FROM backups WHERE kind='service' AND ref_id=? AND status='ok' ORDER BY id DESC LIMIT 1", (s["id"],))
        return {"service_id": s["id"], "status": self.engine.status(s["container"]), "port": port, "domain": s["domain"], "url": f"https://{s['domain']}" if s["domain"] else f"http://localhost:{port}",
                "signups": env.get("SIGNUPS_ALLOWED") == "true", "last_backup": last["created_at"] if last else None, "update": s["image"] != IMAGE}

    # ------------------------------------------------------------------ instalar
    def _check_service_domain(self, domain, sid=0):
        domain = str(domain or "").strip().lower()
        if domain:
            if not proxymod.valid_domain(domain):
                raise self.Error("domínio inválido (ex.: cofre.exemplo.com.br)")
            if self.p.network.domain_owner(domain, service_id=sid):
                raise self.Error("este domínio já está em uso", 409)
        return domain

    def hosted_vault_install(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name = str(d.get("name") or "cofre").strip().lower()
        self._check_vault_name(name)
        if self.db.one("SELECT 1 FROM services WHERE name=?", (name,)) or self.db.one("SELECT 1 FROM databases WHERE name=?", (name,)):
            raise self.Error("já existe um banco ou serviço com esse nome", 409)
        domain = self._check_service_domain(d.get("domain"))
        try:
            require_library()
        except SecretVaultError as e:
            raise self.Error(str(e), 409) from None
        self.p.security.image_policy_gate(IMAGE)
        container, port = f"tb-svc-{name}", self.p.apps.free_port("services")
        # o cadastro abre só enquanto o painel cria a própria conta; nesse momento o cofre escuta apenas neste computador
        env = {"SIGNUPS_ALLOWED": "true", "SHOW_PASSWORD_HINT": "false", "IP_HEADER": "X-Forwarded-For", **({"DOMAIN": f"https://{domain}"} if domain else {})}
        sid = self.db.x(f"INSERT INTO services(id,name,title,image,container,env,storage_id,data_base,mounts,status,source,item_key,expose,is_db,domain,created_at) VALUES({next_id('services', 'service')},?,?,?,?,?,NULL,'',?,?,?,?,0,0,'',?)",
                        (name, "Cofre de segredos (Vaultwarden)", IMAGE, container, self.db.seal(json.dumps(env)), json.dumps([[f"{container}-dados", "/data"]]), "starting", "embutido", ITEM_KEY, time.time()))
        self.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,'tcp')", (sid, port, PORT))
        password = _secrets.token_urlsafe(24)
        config = {"region": "self", "url": f"http://127.0.0.1:{port}", "email": ACCOUNT, "client_id": "", "name": name}
        try:
            self.engine.ensure_network()
            self._hosted_start(sid)
            self.vault_register(config["url"], ACCOUNT, password)
            self._hosted_env(sid, SIGNUPS_ALLOWED="false")
            self._hosted_start(sid)
            message = self.vault_client(config, {"password": password}).check()
        except (SecretVaultError, self.Error) as e:
            self._hosted_erase(self.db.one("SELECT * FROM services WHERE id=?", (sid,)), delete_data=True)
            raise self.Error(f"não consegui instalar o cofre; nada ficou para trás. Motivo: {e}", 502) from None
        vid = self._vault_insert(name, self.vault_client.kind, config, {"password": password}, message, service_id=sid)
        note = ""
        if domain:
            self.db.x("UPDATE services SET domain=? WHERE id=?", (domain, sid))
            ok, out = self.p.machines.sync_proxy()
            note = "" if ok and self.db.setting("proxy_enabled") == "1" else ("o proxy com HTTPS está desligado; ligue-o em Servidores para o endereço funcionar" if ok else f"o proxy não aceitou o domínio: {out[:200]}")
        self.db.audit(actor["username"], "cofre.instalado", name, f"{IMAGE}" + (f" em {domain}" if domain else ""))
        return {"id": vid, "email": ACCOUNT, "password": password, "note": note}

    def _hosted_env(self, sid, **changes) -> None:
        env = json.loads(self.db.one("SELECT env FROM services WHERE id=?", (sid,))["env"])
        env.update(changes)
        self.db.x("UPDATE services SET env=? WHERE id=?", (self.db.seal(json.dumps({k: v for k, v in env.items() if v})), sid))

    def _hosted_start(self, sid) -> None:
        """(Re)cria o container com a configuração guardada e espera ele responder."""
        s = self.db.one("SELECT * FROM services WHERE id=?", (sid,))
        port = self._hosted_port(s)
        ok, out = self.engine.start_service(s["container"], s["image"], json.loads(s["env"]), [(port, PORT, "tcp")], [tuple(m) for m in json.loads(s["mounts"])], None, MEMORY)
        if ok:
            self.p.network.join_extra_networks("service", sid, s["container"])
            ok, out = self._hosted_wait(port), "o cofre não respondeu a tempo"
        self.db.x("UPDATE services SET status=? WHERE id=?", ("running" if ok else "error", sid))
        if not ok:
            raise self.Error(out[-400:] or "o container não iniciou", 502)

    def _hosted_wait(self, port) -> bool:
        limit = time.time() + START_TIMEOUT
        while time.time() < limit:
            with contextlib.suppress(SecretVaultError):
                call("GET", f"http://127.0.0.1:{port}/alive", timeout=3)
                return True
            time.sleep(0.5)
        return False

    # ------------------------------------------------------------------ ações
    def hosted_vault_action(self, actor, vid, action, d) -> dict[str, Any]:
        self.require(actor, "admin")
        v, s = self._hosted(vid)
        if action == "signups":
            opened = bool(d.get("open"))
            self._hosted_env(s["id"], SIGNUPS_ALLOWED="true" if opened else "false")
            self._hosted_start(s["id"])
            self.db.audit(actor["username"], "cofre.cadastros", v["name"], "abertos" if opened else "fechados")
        elif action == "domain":
            domain = self._check_service_domain(d.get("domain"), s["id"])
            self._hosted_env(s["id"], DOMAIN=f"https://{domain}" if domain else "")
            self.db.x("UPDATE services SET domain=? WHERE id=?", (domain, s["id"]))
            self._hosted_start(s["id"])
            ok, out = self.p.machines.sync_proxy()
            self.db.audit(actor["username"], "cofre.dominio", v["name"], domain or "sem domínio")
            if not ok:
                raise self.Error(f"o domínio foi salvo, mas o proxy respondeu: {out[:200]}", 502)
        elif action == "reveal":
            self.db.audit(actor["username"], "cofre.senha_revelada", v["name"])
            return {"email": json.loads(v["config"])["email"], "password": json.loads(v["secrets"])["password"]}
        elif action == "backup":
            row = self.backup_vault(s, "manual", actor["username"])
            if row["status"] != "ok":
                raise self.Error(f"backup falhou: {row['note']}", 500)
        elif action == "update":
            self._hosted_update(actor, v, s)
        else:
            raise self.Error("ação inválida")
        return {"ok": True}

    def _hosted_update(self, actor, v, s) -> None:
        """Troca a imagem pela versão que este painel conhece. Antes, faz backup; se a nova não responder, volta para a anterior com os dados de antes."""
        self.p.security.image_policy_gate(IMAGE)
        safety = self.backup_vault(s, "manual", actor["username"])
        if safety["status"] != "ok":
            raise self.Error(f"não atualizei: o backup de segurança falhou ({safety['note']})", 500)
        self.db.x("UPDATE services SET image=? WHERE id=?", (IMAGE, s["id"]))
        try:
            self._hosted_start(s["id"])
        except self.Error as e:
            self.engine.stop(s["container"])
            self.engine.restore_volume(json.loads(s["mounts"])[0][0], str(self.cfg.backups_dir), safety["file"])
            self.db.x("UPDATE services SET image=? WHERE id=?", (s["image"], s["id"]))
            self._hosted_start(s["id"])
            raise self.Error(f"a versão nova não iniciou e o cofre voltou para a anterior: {e}", 502) from None
        self.db.audit(actor["username"], "cofre.atualizado", v["name"], f"{s['image']} para {IMAGE}")

    def hosted_vault_remove(self, actor, v, delete_data) -> None:
        s = self.db.one("SELECT * FROM services WHERE id=?", (v["service_id"],))
        if s:
            self._hosted_erase(s, delete_data)
            if s["domain"]:
                self.p.machines.sync_proxy()
            self.db.audit(actor["username"], "cofre.desinstalado", s["name"], "dados APAGADOS" if delete_data else f"dados preservados no volume {s['container']}-dados")

    def _hosted_erase(self, s, delete_data) -> None:
        self.engine.stop(s["container"])
        if delete_data:
            self.engine.remove_volume(f"{s['container']}-dados")
        self.db.x("DELETE FROM service_ports WHERE service_id=?", (s["id"],))
        self.db.x("DELETE FROM services WHERE id=?", (s["id"],))

    # ------------------------------------------------------------------ backup
    def vault_backup_row(self) -> dict[str, Any] | None:
        """O cofre na lista da tela Backups; None quando não há um hospedado aqui."""
        s = self.db.one("SELECT * FROM services WHERE item_key=?", (ITEM_KEY,))
        last = self.p.copies._last_backup("service", s["id"]) if s else None
        return {"id": s["id"], "name": s["name"], "every_h": BACKUP_EVERY // 3600, "keep": BACKUP_KEEP, "last": last["created_at"] if last else None} if s else None

    def backup_vault(self, s, trigger, user):
        """Pede ao Vaultwarden uma cópia consistente do banco dele e guarda o volume inteiro. O conteúdo continua cifrado com a senha mestra."""
        bid, path = self.p.copies._slot("service", s["id"], s["name"], trigger, user, "tar.gz")
        self.engine.exec(s["container"], ["sh", "-c", "rm -f /data/db_*.sqlite3; /vaultwarden backup"], timeout=120)
        ok, out = self.engine.backup_volume(json.loads(s["mounts"])[0][0], str(self.cfg.backups_dir), path.name)
        row = self.p.copies._close(bid, path, ok, "" if ok else out)
        self.p.copies.prune_backups("service", s["id"], BACKUP_KEEP)
        return row

    def restore_vault(self, r, s, user) -> dict[str, Any]:
        """Volta os dados do cofre para um backup. Antes, guarda o estado atual."""
        safety = self.backup_vault(s, "pre-restore", user)
        if safety["status"] != "ok":
            raise self.Error(f"não foi possível criar o backup de segurança antes de restaurar: {safety['note']}", 500)
        self.engine.stop(s["container"])
        ok, out = self.engine.restore_volume(json.loads(s["mounts"])[0][0], str(self.cfg.backups_dir), r["file"])
        self._hosted_start(s["id"])
        self._vault_sessions.clear()
        self.db.audit(user, "backup.restaurado", s["name"], f"{r['file']} ok={ok}")
        if not ok:
            raise self.Error(f"restauração falhou: {out}. O estado anterior está no backup #{safety['id']}.", 500)
        return {"ok": True, "safety_backup": safety["id"]}

    def vaults_tick(self) -> None:
        for s in self.db.q("SELECT * FROM services WHERE item_key=? AND status='running'", (ITEM_KEY,)):
            last = self.db.one("SELECT created_at FROM backups WHERE kind='service' AND ref_id=? AND trigger='schedule' ORDER BY id DESC LIMIT 1", (s["id"],))
            if not last or time.time() - last["created_at"] >= BACKUP_EVERY:
                self.backup_vault(s, "schedule", "sistema")
        self.prune_vault_copies()
