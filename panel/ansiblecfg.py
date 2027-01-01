"""Configuração gráfica do Ansible: o cliente edita variáveis, servidores e segredos na tela e o painel monta o inventário e os
arquivos de variáveis, valida, simula (--check), aplica e guarda o histórico.

Regras de segurança:
- segredos ficam cifrados no banco (vault do painel), nunca no histórico de versões, nunca na linha de comando e nunca no log;
- o painel NÃO guarda chaves SSH: só o caminho da chave que o próprio servidor do painel já tem;
- tudo que o cliente digita é validado por tipo/expressão antes de virar variável (sem {{ }}, aspas ou quebras de linha);
- aplicar exige admin; simular/validar/testar conexão exige dev; só uma execução por vez;
- o arquivo de segredos da execução é 0600 e é apagado ao terminar.
"""
import json
import re
import secrets as pysecrets
import shutil
import string
import time
from pathlib import Path
from typing import Any

from .ansiblejobs import AnsibleJobsMixin
from .ansiblefiles import AnsibleFilesMixin
from .ansiblerepos import AnsibleReposMixin
from .ansiblespec import clean_host, clean_secret, clean_value, FIELDS, GROUPS, PANEL_ONLY, PRESETS, SECRET_KEYS, SECRETS, SECTIONS, TAGS, to_yaml
from .ansibletasks import AnsibleTasksMixin
from .words import count

VERSIONS_KEEP = 60


class AnsibleCfgMixin(AnsibleTasksMixin, AnsibleFilesMixin, AnsibleReposMixin, AnsibleJobsMixin):
    # ------------------------------------------------------------------ leitura/gravação da configuração
    def _ans_values(self) -> dict[Any, Any]:
        try:
            saved = json.loads(self.db.setting("ansible_values") or "{}")
        except ValueError:
            saved = {}
        out = {k: f["default"] for k, f in FIELDS.items()}
        for k, v in saved.items():
            if k in FIELDS:
                out[k] = v
        return out

    def _ans_inventory(self):
        try:
            return json.loads(self.db.setting("ansible_inventory") or "[]")
        except ValueError:
            return []

    def _ans_secrets(self):
        raw = self.db.setting("ansible_secrets")
        try:
            return json.loads(raw) if raw else {}
        except ValueError:
            return {}

    def _ans_visible(self, values) -> dict[Any, Any]:
        """Campos que contam: os que dependem de um interruptor desligado são ignorados."""
        return {k: v for k, v in values.items() if not FIELDS[k].get("requires") or values.get(FIELDS[k]["requires"][0]) == FIELDS[k]["requires"][1]}

    def ansible_config(self, actor) -> dict[str, Any]:
        self.require(actor, "viewer")
        values, secrets = self._ans_values(), self._ans_secrets()
        saved = json.loads(self.db.setting("ansible_values") or "{}") if self.db.setting("ansible_values") else {}
        return {"sections": SECTIONS, "values": values, "customized": sorted(saved), "inventory": self._ans_inventory(), "groups": GROUPS, "presets": {k: {"label": p["label"], "desc": p["desc"], "values": p["values"]} for k, p in PRESETS.items()},
                "secrets": [{**s, "set": bool(secrets.get(s["key"])), "required": bool(s["required"]) and (s["required"] is True or bool(values.get(s["required"])))} for s in SECRETS],
                "findings": self.ansible_findings(values, self._ans_inventory(), secrets), "tags": TAGS, "binary": bool(shutil.which("ansible-playbook")), "can_edit": actor["role"] == "admin"}

    def ansible_save_config(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        incoming = d.get("values")
        if not isinstance(incoming, dict):
            raise self.Error("valores inválidos")
        errors, new = {}, dict(self._ans_values())
        for k, v in incoming.items():
            if k not in FIELDS:
                raise self.Error(f"variável desconhecida: {k}")
            try:
                new[k] = clean_value(FIELDS[k], v)
            except ValueError as e:
                errors[k] = str(e)
        if errors:
            raise self.Error("corrija os campos: " + "; ".join(f"{FIELDS[k]['label']}: {m}" for k, m in errors.items()), 400)
        inv = self._ans_inventory()
        if "inventory" in d:
            inv = self._ans_clean_inventory(d["inventory"])
        changes = [k for k in new if new[k] != self._ans_values()[k]]
        before_inv = self._ans_inventory()
        self._ans_snapshot(actor, d.get("note", ""), new, inv)
        diff = {k: f"{FIELDS[k]['label']}" for k in changes}
        self.db.set_setting("ansible_values", json.dumps({k: v for k, v in new.items() if v != FIELDS[k]["default"]}))
        self.db.set_setting("ansible_inventory", json.dumps(inv))
        self.db.audit(actor["username"], "ansible.config", "variáveis", ", ".join(sorted(diff)) or ("inventário" if inv != before_inv else "sem mudanças"))
        return {"ok": True, "changed": sorted(changes), "findings": self.ansible_findings(new, inv, self._ans_secrets())}

    def _ans_clean_inventory(self, items) -> list[Any]:
        if not isinstance(items, list) or len(items) > 200:
            raise self.Error("lista de servidores inválida")
        out, names = [], set()
        for h in items:
            try:
                c = clean_host(h)
            except ValueError as e:
                raise self.Error(str(e), 400) from None
            if c["name"] in names:
                raise self.Error(f"nome repetido: {c['name']}", 400)
            names.add(c["name"])
            out.append(c)
        return out

    def ansible_apply_preset(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        p = PRESETS.get(str(d.get("preset", "")))
        if not p:
            raise self.Error("perfil desconhecido", 404)
        return {"values": p["values"]}

    # ------------------------------------------------------------------ segredos (somente escrita)
    def ansible_set_secrets(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        secrets, changed = self._ans_secrets(), []
        spec = {s["key"]: s for s in SECRETS}
        for k, v in (d.get("set") or {}).items():
            if k not in spec:
                raise self.Error(f"segredo desconhecido: {k}")
            if v == "":
                continue
            try:
                secrets[k] = clean_secret(spec[k], v)
            except ValueError as e:
                raise self.Error(f"{spec[k]['label']}: {e}", 400) from None
            changed.append(k)
        for k in d.get("clear") or []:
            if k in spec and secrets.pop(k, None) is not None:
                changed.append(k)
        self.db.set_setting("ansible_secrets", json.dumps(secrets))
        self.db.audit(actor["username"], "ansible.segredos", "cofre", ", ".join(sorted(set(changed))) or "sem mudanças")      # só os nomes, nunca os valores
        return {"ok": True, "set": sorted(k for k, v in secrets.items() if v)}

    def ansible_generate_secret(self, actor, d) -> dict[str, Any]:
        """Gera um valor forte, guarda cifrado e devolve UMA vez (para o admin anotar, p. ex. a senha do backup)."""
        self.require(actor, "admin")
        spec = next((s for s in SECRETS if s["key"] == d.get("key")), None)
        if not spec or spec["key"] in ("panel_api_token", "backup_s3_access_key", "backup_s3_secret_key"):
            raise self.Error("este segredo não pode ser gerado aqui")
        n = max(spec["min"] + 8, 24)
        alpha = string.ascii_letters + string.digits
        while True:
            v = "".join(pysecrets.choice(alpha) for _ in range(n))
            if re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v):
                break
        secrets = self._ans_secrets()
        secrets[spec["key"]] = v
        self.db.set_setting("ansible_secrets", json.dumps(secrets))
        self.db.audit(actor["username"], "ansible.segredo.gerado", spec["key"])
        return {"key": spec["key"], "value": v}

    def ansible_reveal_secret(self, actor, key) -> dict[str, Any]:
        self.require(actor, "admin")
        if key not in SECRET_KEYS:
            raise self.Error("segredo desconhecido", 404)
        v = self._ans_secrets().get(key, "")
        if not v:
            raise self.Error("este segredo não está definido", 404)
        self.db.audit(actor["username"], "ansible.segredo.revelado", key)
        return {"key": key, "value": v}

    # ------------------------------------------------------------------ avisos (o que falta e o que é arriscado)
    def ansible_findings(self, values, inv, secrets) -> list[Any]:
        out = []

        def add(level, msg, key="") -> None:
            out.append({"level": level, "msg": msg, "key": key})
        v = self._ans_visible(values)
        control = [h for h in inv if h["group"] == "control"]
        if len(control) != 1:
            add("error", "Cadastre exatamente 1 servidor de controle.", "inventory")
        if not inv or not [h for h in inv if h["group"] == "workers"]:
            add("info", "Nenhum worker cadastrado: só o servidor de controle será configurado.", "inventory")
        cidr = values.get("admin_cidr", "")
        if not cidr:
            add("error", "Defina o IP/rede do administrador (admin_cidr): o firewall só aceita SSH de lá.", "admin_cidr")
        elif cidr in ("0.0.0.0/0", "::/0") and not values.get("allow_open_ssh"):
            add("error", "SSH aberto ao mundo (0.0.0.0/0). Informe o seu IP/32 ou ligue “SSH aberto” só em laboratório.", "admin_cidr")
        elif values.get("allow_open_ssh"):
            add("warn", "SSH aberto ao mundo permitido. Em produção restrinja ao seu IP.", "allow_open_ssh")
        for s in SECRETS:
            need = s["required"] is True or (isinstance(s["required"], str) and values.get(s["required"]))
            if need and not secrets.get(s["key"]):
                add("error", f"Falta o segredo: {s['label']}.", s["key"])
        if v.get("caddy_enabled") and not v.get("caddy_domain"):
            add("error", "HTTPS ligado sem domínio.", "caddy_domain")
        if v.get("backup_enabled") and not v.get("backup_repository"):
            add("error", "Backup externo ligado sem destino.", "backup_repository")
        if v.get("k3s_enabled") and not [h for h in inv if h["group"] == "k3s_server"]:
            add("error", "k3s ligado, mas não há servidor no grupo “Kubernetes: servidor”.", "inventory")
        allow = values.get("ssh_allow_users") or []
        if allow:
            for h in inv:
                if h["user"] not in allow:
                    add("error", f"“{h['user']}” (usado no servidor {h['name']}) não está em “Usuários permitidos no SSH”: você perderia o acesso.", "ssh_allow_users")
        if values.get("panel_repo_version") in ("main", "develop"):
            add("warn", f"O painel acompanha a branch “{values['panel_repo_version']}”: fixe uma tag ou commit para a publicação ser previsível.", "panel_repo_version")
        if values.get("panel_bind") == "0.0.0.0":
            add("warn", "O painel escuta em todas as interfaces. Prefira 127.0.0.1 com HTTPS (Caddy) ou túnel SSH.", "panel_bind")
        if values.get("docker_restart_on_change"):
            add("warn", "Mudanças no Docker vão reiniciá-lo e derrubar containers sem live-restore.", "docker_restart_on_change")
        if values.get("common_unattended_reboot"):
            add("warn", "Reinício automático ligado: os servidores reiniciam sozinhos após atualizações.", "common_unattended_reboot")
        if not values.get("backup_enabled"):
            add("warn", "Sem backup externo: se o servidor de controle morrer, o histórico e as configurações se perdem.", "backup_enabled")
        if values.get("workers_serial", 1) > 3:
            add("info", "Vários workers por vez: uma falha pode afetar muitos servidores ao mesmo tempo.", "workers_serial")
        if values.get("docker_data_root"):
            add("info", "A pasta de dados do Docker só é aplicada em servidor novo.", "docker_data_root")
        order = {"error": 0, "warn": 1, "info": 2}
        return sorted(out, key=lambda x: order[x["level"]])

    def ansible_validate(self, actor, d) -> dict[str, Any]:
        self.require(actor, "viewer")
        values = self._ans_values()
        for k, v in (d.get("values") or {}).items():
            if k in FIELDS:
                try:
                    values[k] = clean_value(FIELDS[k], v)
                except ValueError as e:
                    return {"findings": [{"level": "error", "msg": f"{FIELDS[k]['label']}: {e}", "key": k}]}
        inv = self._ans_clean_inventory(d["inventory"]) if "inventory" in d else self._ans_inventory()
        return {"findings": self.ansible_findings(values, inv, self._ans_secrets())}

    # ------------------------------------------------------------------ arquivos gerados
    def _ans_extra_vars(self, values) -> dict[Any, Any]:
        v = self._ans_visible(values)
        ev = {k: val for k, val in v.items() if k not in PANEL_ONLY}
        ev["monitoring_enabled"] = bool(values.get("monitoring_enabled"))
        ev["panel_repo_url"] = ev.get("panel_repo_url") or self.p.system.own_repository()
        if not ev["panel_repo_url"]:        # o painel não veio de um clone: quem decide é o papel do Ansible
            del ev["panel_repo_url"]
        return ev

    def _ans_inventory_doc(self, inv, values) -> dict[str, Any]:
        key = values.get("ssh_key_path") or str(Path.home() / ".ssh" / "id_ed25519")
        children = {}
        for g, _ in GROUPS:
            hosts = {h["name"]: {"ansible_host": h["host"], "ansible_user": h["user"], "ansible_port": h["port"]} for h in inv if h["group"] == g}
            if hosts:
                children[g] = {"hosts": hosts}
        return {"all": {"children": children, "vars": {"ansible_ssh_private_key_file": key,
                "ansible_ssh_common_args": f"-o StrictHostKeyChecking={values.get('ssh_host_key_policy', 'accept-new')} -o BatchMode=yes"}}}

    def ansible_preview(self, actor) -> dict[str, Any]:
        self.require(actor, "viewer")
        values, inv = self._ans_values(), self._ans_inventory()
        secrets = self._ans_secrets()
        vars_yaml = "---\n# Gerado pela Opsteira (sem segredos)\n" + to_yaml(self._ans_extra_vars(values))
        ini = ["# Gerado pela Opsteira"]
        for g, _ in GROUPS:
            rows = [h for h in inv if h["group"] == g]
            if rows:
                ini += [f"[{g}]"] + [f"{h['name']} ansible_host={h['host']} ansible_user={h['user']}" + (f" ansible_port={h['port']}" if h["port"] != 22 else "") for h in rows] + [""]
        names = [k for k in sorted(SECRET_KEYS) if secrets.get(k)]
        vault = "---\n# ansible-vault create group_vars/all/vault.yml   (cole e cifre)\n" + "".join(f"vault_{k}: \"<valor>\"\n" for k in names)
        cmd = "ansible-playbook playbooks/site.yml -i hosts.ini -e @vars.yml --ask-vault-pass --check --diff"
        return {"vars_yaml": vars_yaml, "inventory": "\n".join(ini), "vault_example": vault, "command": cmd, "secrets_defined": names}

    # ------------------------------------------------------------------ versões da configuração
    def _ans_snapshot(self, actor, note, values, inv) -> None:
        saved = {k: v for k, v in values.items() if v != FIELDS[k]["default"]}
        last = self.db.one("SELECT values_json, inventory FROM ansible_cfg_versions ORDER BY id DESC LIMIT 1")
        if last and json.loads(last["values_json"]) == saved and json.loads(last["inventory"]) == inv:
            return
        self.db.x("INSERT INTO ansible_cfg_versions(ts,user,note,values_json,inventory) VALUES(?,?,?,?,?)",
                  (time.time(), actor["username"], str(note or "")[:200], json.dumps(saved), json.dumps(inv)))
        self.db.x("DELETE FROM ansible_cfg_versions WHERE id NOT IN (SELECT id FROM ansible_cfg_versions ORDER BY id DESC LIMIT ?)", (VERSIONS_KEEP,))

    def ansible_versions(self, actor) -> list[Any]:
        self.require(actor, "viewer")
        rows = self.db.q("SELECT * FROM ansible_cfg_versions ORDER BY id DESC LIMIT 40")
        out = []
        for i, r in enumerate(rows):
            vals, inv = json.loads(r["values_json"]), json.loads(r["inventory"])
            prev = rows[i + 1] if i + 1 < len(rows) else None
            pv, pi = (json.loads(prev["values_json"]), json.loads(prev["inventory"])) if prev else ({}, [])
            keys = sorted(k for k in set(vals) | set(pv) if vals.get(k, FIELDS[k]["default"]) != pv.get(k, FIELDS[k]["default"])) if all(k in FIELDS for k in set(vals) | set(pv)) else []
            out.append({"id": r["id"], "ts": r["ts"], "user": r["user"], "note": r["note"], "servers": len(inv),
                        "changes": [{"key": k, "label": FIELDS[k]["label"], "from": pv.get(k, FIELDS[k]["default"]), "to": vals.get(k, FIELDS[k]["default"])} for k in keys] + ([{"key": "inventory", "label": "Servidores", "from": count(len(pi), "servidor", "servidores"), "to": count(len(inv), "servidor", "servidores")}] if pi != inv else [])})
        return out

    def ansible_restore_version(self, actor, vid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM ansible_cfg_versions WHERE id=?", (vid,))
        if not r:
            raise self.Error("versão não encontrada", 404)
        vals, inv = json.loads(r["values_json"]), json.loads(r["inventory"])
        full = {k: f["default"] for k, f in FIELDS.items()}
        full.update({k: v for k, v in vals.items() if k in FIELDS})
        self._ans_snapshot(actor, f"restaurou a versão #{vid}", full, inv)
        self.db.set_setting("ansible_values", json.dumps(vals))
        self.db.set_setting("ansible_inventory", json.dumps(inv))
        self.db.audit(actor["username"], "ansible.config.restaurada", f"#{vid}")
        return {"ok": True}

    def ansible_import_servers(self, actor) -> dict[str, Any]:
        """Servidores já cadastrados no painel (aba Servidores) viram workers do inventário."""
        self.require(actor, "admin")
        have = {h["host"] for h in self._ans_inventory()}
        new = []
        for s in self.db.q("SELECT name, host, ssh_user, ssh_port FROM servers"):
            if s["host"] in have:
                continue
            nm = re.sub(r"[^a-z0-9-]", "-", s["name"].lower()).strip("-")[:30] or "worker"
            if not nm[0].isalpha():
                nm = "w-" + nm
            new.append({"name": nm, "host": s["host"], "group": "workers", "user": s["ssh_user"] or "deploy", "port": int(s["ssh_port"] or 22)})
        return {"servers": new}
