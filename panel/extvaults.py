"""Cofres externos no painel: conexões, permissões e a troca de `cofre://...` pelo valor na hora de usar.

O que fica no banco do painel:
- a referência, no lugar do valor da variável;
- as credenciais da conexão, cifradas (`panel/vault.py`);
- se a conexão permitir, a última cópia de cada segredo USADO, também cifrada, para um reinício funcionar com o cofre fora do ar.
"""
import contextlib
import json
import re
import threading
import time
from collections.abc import Iterator
from typing import Any

from .area import Area
from .secretvault import PROVIDERS, SecretVaultError, is_ref, make_ref, parse_ref

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
HIDDEN_VALUE = "••••••••"
FRESH_SECONDS = 300         # tarefas agendadas reaproveitam o que foi lido há menos de 5 minutos
KINDS = {"bitwarden": "Bitwarden ou Vaultwarden", "bwsm": "Bitwarden Secrets Manager", "openbao": "OpenBao ou HashiCorp Vault", "simulado": "Cofre simulado"}


class _Session:
    """Conexão aberta com um cofre. O adaptador não aceita uso simultâneo: quem usa segura `lock`."""

    def __init__(self, provider, stamp) -> None:
        self.provider, self.stamp = provider, stamp
        self.lock, self.read_at = threading.RLock(), 0


class ExtVaultsMixin(Area):
    def _extvaults_init(self) -> None:
        self._vault_sessions, self._vault_mu = {}, threading.Lock()

    # ------------------------------------------------------------------ conexões
    def _vault(self, vid):
        r = self.db.one("SELECT * FROM secret_vaults WHERE id=?", (vid,))
        if not r:
            raise self.Error("cofre não encontrado", 404)
        return r

    @staticmethod
    def _vault_apps(v):
        return json.loads(v["app_ids"] or "[]")

    def _vault_allows_app(self, v, app) -> bool:
        """Conexão sem lista vale para todas; o preview de um PR herda a permissão da aplicação de origem."""
        ids = self._vault_apps(v)
        if not ids and app.get("client_id"):
            return False      # o cliente controla o código e o opsteira.toml: só usa o cofre que alguém liberou para esta aplicação
        return not ids or app["id"] in ids or app.get("preview_of") in ids

    def vault_list(self, actor) -> list[Any]:
        admin, out = actor["role"] == "admin", []
        for v in self.db.q("SELECT * FROM secret_vaults ORDER BY name"):
            if not admin and not (v["dev_use"] and actor["role"] == "dev"):
                continue
            row = {"id": v["id"], "name": v["name"], "kind": v["kind"], "kind_label": KINDS.get(v["kind"], v["kind"]), "can_write": PROVIDERS[v["kind"]].can_write, "app_ids": self._vault_apps(v)}
            if admin:
                p = PROVIDERS[v["kind"]]
                row.update(config=json.loads(v["config"]), filled=sorted(json.loads(v["secrets"] or "{}")), secret_fields=list(p.secret_fields), dev_use=bool(v["dev_use"]), keep_copy=bool(v["keep_copy"]),
                           last_check=v["last_check"], last_ok=bool(v["last_ok"]), last_message=v["last_message"], usage=self.vault_usage(v["name"]), hosted=self.hosted_vault_view(v))
            out.append(row)
        return out

    def _vault_input(self, d, old=None) -> tuple[Any, dict[Any, Any], dict[Any, Any], list[Any]]:
        kind = old["kind"] if old else str(d.get("kind", ""))
        if kind not in PROVIDERS or (kind == "simulado" and not self.p.simulated_vaults):
            raise self.Error("tipo de cofre desconhecido")
        p = PROVIDERS[kind]
        cfg = {k: str((d.get("config") or {}).get(k) or "").strip()[:300] for k in p.config_fields}
        kept = json.loads(old["secrets"] or "{}") if old else {}
        secrets, moved = {}, old and json.loads(old["config"]) != cfg
        for k in p.secret_fields:
            new = str((d.get("secrets") or {}).get(k) or "")
            if not new and moved and kept.get(k) and self._vault_address(cfg) != self._vault_address(json.loads(old["config"])):
                raise self.Error("ao mudar o endereço do cofre, digite as credenciais de novo")     # senão daria para mandar uma senha guardada a outro servidor
            value = new if new and new != HIDDEN_VALUE else kept.get(k, "")
            if value and not (d.get("clear") and k in d["clear"]):
                secrets[k] = value
        known = {a["id"] for a in self.db.q("SELECT id FROM apps")}
        try:
            app_ids = sorted({int(i) for i in d.get("app_ids") or []} & known)
            p.validate(cfg, secrets)
        except (TypeError, ValueError):
            raise self.Error("lista de aplicações inválida") from None
        except SecretVaultError as e:
            raise self.Error(str(e)) from None
        return kind, cfg, secrets, app_ids

    @staticmethod
    def _vault_address(cfg) -> tuple[Any, Any]:
        return cfg.get("region"), cfg.get("url")

    def vault_create(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        self._check_vault_name(name)
        kind, cfg, secrets, app_ids = self._vault_input(d)
        if kind == "simulado":
            cfg["name"] = name
        try:
            message = PROVIDERS[kind](cfg, secrets).check()
        except SecretVaultError as e:
            raise self.Error(f"o cofre não foi salvo: {e}", 502) from None
        vid = self._vault_insert(name, kind, cfg, secrets, message, dev_use=bool(d.get("dev_use", True)), keep_copy=bool(d.get("keep_copy", True)), app_ids=app_ids)
        self.db.audit(actor["username"], "cofre.conectado", name, KINDS[kind])
        return {"id": vid, "message": message}

    def _check_vault_name(self, name) -> None:
        if not NAME.match(name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if self.db.one("SELECT 1 FROM secret_vaults WHERE name=?", (name,)):
            raise self.Error("já existe um cofre com esse nome", 409)

    def _vault_insert(self, name, kind, cfg, secrets, message, dev_use=True, keep_copy=True, app_ids=(), service_id=None) -> int:
        now = time.time()
        return self.db.x("INSERT INTO secret_vaults(name,kind,config,secrets,dev_use,keep_copy,app_ids,service_id,last_check,last_ok,last_message,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (name, kind, json.dumps(cfg), self.db.seal(json.dumps(secrets)), int(dev_use), int(keep_copy), json.dumps(list(app_ids)) if app_ids else "", service_id, now, 1, message, now, now))

    def vault_update(self, actor, vid, d) -> dict[str, Any]:
        self.require(actor, "admin")
        v = self._vault(vid)
        if v["service_id"]:
            d = {**d, "config": json.loads(v["config"]), "secrets": {}}        # o cofre hospedado aqui só muda pelas próprias ações
        kind, cfg, secrets, app_ids = self._vault_input(d, v)
        if kind == "simulado":
            cfg["name"] = v["name"]
        try:
            message = PROVIDERS[kind](cfg, secrets).check()
        except SecretVaultError as e:
            raise self.Error(f"nada foi alterado: {e}", 502) from None
        keep = bool(d.get("keep_copy", True))
        self.db.x("UPDATE secret_vaults SET config=?,secrets=?,dev_use=?,keep_copy=?,app_ids=?,last_check=?,last_ok=1,last_message=?,updated_at=? WHERE id=?",
                  (json.dumps(cfg), self.db.seal(json.dumps(secrets)), int(bool(d.get("dev_use", True))), int(keep), json.dumps(app_ids) if app_ids else "", time.time(), message, time.time(), vid))
        if not keep:
            self.db.x("DELETE FROM vault_copies WHERE vault_id=?", (vid,))
        self.db.audit(actor["username"], "cofre.alterado", v["name"])
        return {"message": message}

    def vault_delete(self, actor, vid, delete_data=False) -> None:
        self.require(actor, "admin")
        v = self._vault(vid)
        used = self.vault_usage(v["name"])
        if used:
            raise self.Error("ainda há variáveis neste cofre: " + ", ".join(sorted({u["where"] for u in used})[:6]) + ". Troque essas variáveis antes de remover", 409)
        if v["service_id"]:
            self.hosted_vault_remove(actor, v, delete_data)
        self.db.x("DELETE FROM vault_copies WHERE vault_id=?", (vid,))
        self.db.x("DELETE FROM secret_vaults WHERE id=?", (vid,))
        self._vault_sessions.pop(vid, None)
        self.p.monitoring.set_alert(f"vault:{vid}", False, title=f"Cofre {v['name']} fora do ar")
        self.db.audit(actor["username"], "cofre.removido", v["name"], "a conexão e as cópias locais foram apagadas")

    def vault_check(self, actor, vid) -> dict[str, Any]:
        self.require(actor, "admin")
        v = self._vault(vid)
        try:
            with self._vault_open(v) as s:
                message, ok = s.provider.check(), True
        except SecretVaultError as e:
            message, ok = str(e), False
        self._vault_health(v, ok, message)
        return {"ok": ok, "message": message}

    def _vault_health(self, v, ok, message) -> None:
        self.db.x("UPDATE secret_vaults SET last_check=?,last_ok=?,last_message=? WHERE id=?", (time.time(), int(ok), message[:300], v["id"]))
        self.p.monitoring.set_alert(f"vault:{v['id']}", not ok, "warning", f"Cofre {v['name']} fora do ar", message[:300])

    def _vault_refs(self) -> Iterator[Any]:
        """Toda variável do painel que aponta para um cofre: (onde, link, chave, texto da referência)."""
        for r in self.db.q("SELECT a.id,a.name,e.key,e.value FROM envs e JOIN apps a ON a.id=e.app_id"):
            if is_ref(r["value"]):
                yield r["name"], f"#/apps/{r['id']}/env", r["key"], r["value"]
        for r in self.db.q("SELECT g.name,v.key,v.value FROM env_group_vars v JOIN env_groups g ON g.id=v.group_id"):
            if is_ref(r["value"]):
                yield f"grupo {r['name']}", "#/groups", r["key"], r["value"]
        for a in self.db.q("SELECT id,name,repo_env FROM apps WHERE repo_env LIKE '%cofre://%'"):
            for k, value in json.loads(a["repo_env"] or "{}").items():
                if is_ref(value):
                    yield f"{a['name']} (opsteira.toml)", f"#/apps/{a['id']}/env", k, value

    def vault_usage(self, name) -> list[Any]:
        out = []
        for where, link, key, value in self._vault_refs():
            with contextlib.suppress(SecretVaultError):
                if parse_ref(value).vault == name:
                    out.append({"where": where, "link": link, "key": key})
        return out

    # ------------------------------------------------------------------ navegar (nomes, nunca valores)
    @contextlib.contextmanager
    def _vault_open(self, v) -> Iterator[Any]:
        with self._vault_mu:
            s = self._vault_sessions.get(v["id"])
            if not s or s.stamp != v["updated_at"]:
                s = self._vault_sessions[v["id"]] = _Session(PROVIDERS[v["kind"]](json.loads(v["config"]), json.loads(v["secrets"] or "{}")), v["updated_at"])
        with s.lock:
            yield s

    def _vault_for(self, actor, vid):
        """Conexão que esta pessoa pode usar ao escrever variáveis."""
        self.require(actor, "dev")
        v = self._vault(vid)
        if actor["role"] != "admin" and not v["dev_use"]:
            raise self.Error("este cofre só pode ser usado por administradores", 403)
        return v

    def vault_items(self, actor, vid, q="") -> list[dict[str, Any]]:
        v = self._vault_for(actor, vid)
        try:
            with self._vault_open(v) as s:
                s.provider.refresh()
                s.read_at = time.time()
                items = s.provider.items()
        except SecretVaultError as e:
            raise self.Error(str(e), 502) from None
        names = [i["name"] for i in items]
        q = q.strip().lower()
        # nome repetido só pode ser citado pelo identificador
        return [{**i, "ref": i["id"] if names.count(i["name"]) > 1 else i["name"]} for i in items if q in i["name"].lower() or q in i["group"].lower()][:200]

    def vault_fields(self, actor, vid, item) -> list[dict[str, Any]]:
        v = self._vault_for(actor, vid)
        try:
            with self._vault_open(v) as s:
                return [{"name": f, "ref": make_ref(v["name"], item, f)} for f in s.provider.fields(item)]
        except SecretVaultError as e:
            raise self.Error(str(e), 404 if e.missing else 502) from None

    # ------------------------------------------------------------------ gravar referências
    def check_env_ref(self, actor, value, app=None, previous=None) -> None:
        """Chamado ao salvar uma variável. Uma referência que já estava lá pode ficar, mesmo que a pessoa não possa criar outra igual."""
        if not is_ref(value) or value == previous:
            return
        if actor.get("client_id") is not None:
            raise self.Error("só a equipe da plataforma liga uma variável ao cofre", 403)
        try:
            ref = parse_ref(value)
        except SecretVaultError as e:
            raise self.Error(str(e)) from None
        v = self.db.one("SELECT * FROM secret_vaults WHERE name=?", (ref.vault,))
        if not v:
            raise self.Error(f"não há um cofre chamado «{ref.vault}» conectado ao painel", 404)
        self._vault_for(actor, v["id"])
        if app and not self._vault_allows_app(v, app):
            raise self.Error(f"o cofre {v['name']} não está liberado para esta aplicação", 403)

    def vault_move(self, actor, app_id, vid, keys) -> dict[str, Any]:
        """Leva variáveis da aplicação para o cofre e deixa a referência no lugar. Confere a leitura antes de trocar."""
        v, a = self._vault_for(actor, vid), self.p.apps.get_app(app_id)
        if not self._vault_allows_app(v, a):
            raise self.Error(f"o cofre {v['name']} não está liberado para esta aplicação", 403)
        rows = {r["key"]: r["value"] for r in self.db.q("SELECT key,value FROM envs WHERE app_id=?", (app_id,))}
        values = {k: rows[k] for k in dict.fromkeys(map(str, keys)) if rows.get(k) and not is_ref(rows[k])}
        if not values:
            raise self.Error("escolha ao menos uma variável com valor guardado no painel")
        item = f"opsteira/{a['slug']}" if v["kind"] == "openbao" else f"Opsteira: {a['slug']}"
        try:
            with self._vault_open(v) as s:
                s.provider.write(item, values)
                if any(s.provider.read(item, k) != value for k, value in values.items()):
                    raise SecretVaultError("o cofre devolveu um valor diferente do que foi gravado; nada mudou na aplicação")
        except SecretVaultError as e:
            raise self.Error(str(e), 502) from None
        for k in values:
            self.db.x("UPDATE envs SET value=?, secret=1, updated_at=? WHERE app_id=? AND key=?", (self.db.seal(make_ref(v["name"], item, k)), time.time(), app_id, k))
        self.db.audit(actor["username"], "cofre.variaveis_movidas", a["name"], f"{', '.join(values)} para {v['name']}")
        return {"moved": sorted(values), "item": item}

    # ------------------------------------------------------------------ usar os valores
    def runtime_env(self, app_id, log=lambda m: None, fresh=True) -> dict[Any, Any]:
        """`effective_env` com as referências trocadas pelos valores. Se um segredo faltar, falha dizendo qual, antes de tocar na aplicação."""
        env = self.p.apps.effective_env(app_id)
        refs = {k: value for k, value in env.items() if is_ref(value)}
        if refs:
            env.update(self._resolve_refs(self.p.apps.get_app(app_id), refs, log, fresh))
        return env

    def check_vault_refs(self, actor, app_id) -> list[Any]:
        """Testa cada referência da aplicação, sem mostrar valores."""
        self.require(actor, "dev")
        a, out = self.p.apps.get_app(app_id), []
        for k, value in sorted(self.p.apps.effective_env(app_id).items()):
            if is_ref(value):
                try:
                    self._resolve_refs(a, {k: value}, lambda m: None, fresh=not out, copies=False)
                    out.append({"key": k, "ok": True, "message": "lida do cofre"})
                except self.Error as e:
                    out.append({"key": k, "ok": False, "message": str(e)})
        return out

    def _resolve_refs(self, app, refs, log, fresh, copies=True) -> dict[Any, Any]:
        by_vault, source = {}, self.p.apps.env_sources(app["id"])
        for key, value in refs.items():
            try:
                ref = parse_ref(value)
            except SecretVaultError as e:
                raise self.Error(f"variável {key}: {e}") from None
            by_vault.setdefault(ref.vault, []).append((key, ref))
        out = {}
        for name, wanted in by_vault.items():
            keys = ", ".join(k for k, _ in wanted)
            v = self.db.one("SELECT * FROM secret_vaults WHERE name=?", (name,))
            if not v:
                raise self.Error(f"o cofre «{name}», usado em {keys}, não está conectado ao painel", 409)
            if not self._vault_allows_app(v, app):
                raise self.Error(f"o cofre {name}, usado em {keys}, não está liberado para esta aplicação", 403)
            if not v["dev_use"] and any(source.get(k, {}).get("from") == "opsteira.toml" for k, _ in wanted):
                raise self.Error(f"o cofre {name} é só de administradores e não pode ser citado no opsteira.toml ({keys})", 403)
            out.update(self._read_vault(v, wanted, log, fresh, copies))
        return out

    def _read_vault(self, v, wanted, log, fresh, copies):
        values = {}
        try:
            with self._vault_open(v) as s:
                if fresh or time.time() - s.read_at > FRESH_SECONDS:
                    s.provider.refresh()
                    s.read_at = time.time()
                for key, ref in wanted:
                    try:
                        value = s.provider.read(ref.item, ref.field)
                    except SecretVaultError as e:
                        if e.missing:
                            raise self.Error(f"variável {key}: {e} (cofre {v['name']})", 409) from None
                        raise
                    if "\n" in value or "\r" in value or "\0" in value:
                        raise self.Error(f"variável {key}: o valor no cofre tem quebra de linha, que uma variável de ambiente não aceita; guarde-o em base64", 409)
                    values[key] = value
        except SecretVaultError as e:
            self._vault_health(v, False, str(e))
            return self._vault_copies(v, wanted, log, e) if copies else self._vault_failed(v, wanted, e)
        if not v["last_ok"]:
            self._vault_health(v, True, "voltou a responder")
        if v["keep_copy"]:
            self._save_copies(v, wanted, values)
        log(f"✔ {len(values)} {'segredo lido' if len(values) == 1 else 'segredos lidos'} do cofre {v['name']}: {', '.join(sorted(values))}")
        return values

    def _vault_failed(self, v, wanted, error):
        raise self.Error(f"não consegui ler {', '.join(k for k, _ in wanted)} no cofre {v['name']}: {error}", 502)

    def _save_copies(self, v, wanted, values) -> None:
        old = {(r["item"], r["field"]): r["value"] for r in self.db.q("SELECT item,field,value FROM vault_copies WHERE vault_id=?", (v["id"],))}
        for key, ref in wanted:
            if old.get((ref.item, ref.field)) != values[key]:
                self.db.x("INSERT OR REPLACE INTO vault_copies(vault_id,item,field,value,saved_at) VALUES(?,?,?,?,?)", (v["id"], ref.item, ref.field, self.db.seal(values[key]), time.time()))

    def _vault_copies(self, v, wanted, log, error) -> dict[Any, Any]:
        """Cofre fora do ar: usa a última cópia, se houver para TODAS as variáveis pedidas."""
        have = {(r["item"], r["field"]): r for r in self.db.q("SELECT * FROM vault_copies WHERE vault_id=?", (v["id"],))} if v["keep_copy"] else {}
        rows: dict[Any, Any] = {key: have.get((ref.item, ref.field)) for key, ref in wanted}
        if not all(rows.values()):
            self._vault_failed(v, wanted, error)
        oldest = min(r["saved_at"] for r in rows.values())
        log(f"⚠ o cofre {v['name']} não respondeu ({error}); usando a última cópia, de {time.strftime('%d/%m/%Y %H:%M', time.localtime(oldest))}")
        return {key: r["value"] for key, r in rows.items()}

    def prune_vault_copies(self) -> None:
        """Apaga a cópia local dos segredos que nenhuma variável usa mais."""
        used = set()
        for _, _, _, value in self._vault_refs():
            with contextlib.suppress(SecretVaultError):
                used.add(parse_ref(value))
        names = {v["id"]: v["name"] for v in self.db.q("SELECT id,name FROM secret_vaults")}
        for r in self.db.q("SELECT vault_id,item,field FROM vault_copies"):
            if (names.get(r["vault_id"]), r["item"], r["field"]) not in used:
                self.db.x("DELETE FROM vault_copies WHERE vault_id=? AND item=? AND field=?", (r["vault_id"], r["item"], r["field"]))
