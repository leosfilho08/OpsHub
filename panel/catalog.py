"""Catálogo de aplicações/bancos de lojas externas (Portainer, CasaOS/ZimaOS) e instalação segura no disco escolhido.

Princípio de segurança: um arquivo de loja é conteúdo de terceiros. O painel NÃO executa o compose: ele lê um subconjunto seguro
(imagem, portas, variáveis, pastas de dados, comando) e RECUSA o que daria poder de root ao container (privileged, cap_add, devices, rede/pid do host,
docker.sock, pastas do sistema). Pastas de dados são sempre refeitas dentro do local de armazenamento escolhido.
Cada item é marcado como instalável ou "não suportado" (com o motivo), e o instalador é exclusivo de administradores.
"""
import base64
import hashlib
import json
import os
import re
import secrets as _secrets
import time
import urllib.parse
import urllib.request
from typing import Any

from . import legacy, miniyaml
from .catalogart import CatalogArtMixin, find_text, fold, logo_url, summary_of
from .errors import PanelError, whole
from .catalogspec import builtin_specs, CatalogError, fetch, MAX_JSON, MAX_ZIP, parse_casaos_zip, parse_portainer, plain, prefetch, slug, WEAK
from .db import next_id


READER = "2"         # aumente quando a conversão de um item da loja mudar (catalogspec.py, catalogstack.py)
PRIVATE_URL = re.compile(r"^https?://(192\.168|10|172\.(1[6-9]|2\d|3[01]))(\.\d{1,3}){2,3}(:\d+)?/?$", re.I)
LONG_KEY = re.compile(r"(SECRET|KEY|SALT)(_BASE)?$", re.I)      # chaves de assinatura costumam exigir 32 bytes ou mais


def strong_value(name):
    if re.search(r"(^|_)APP_KEY$", name, re.I):
        return "base64:" + base64.b64encode(_secrets.token_bytes(32)).decode()       # formato do Laravel, de onde vem esse nome
    return _secrets.token_hex(32) if LONG_KEY.search(name) else _secrets.token_urlsafe(18)


# ------------------------------------------------------------------ painel
class CatalogMixin(CatalogArtMixin):
    DEFAULT_SOURCES = [
        ("portainer-oficial", "portainer", "https://raw.githubusercontent.com/portainer/templates/v3/templates.json"),
        ("casaos-oficial", "casaos", "https://github.com/IceWhaleTech/CasaOS-AppStore/archive/refs/heads/main.zip"),
    ]
    # lojas da comunidade: entram uma vez (também em quem já usava o painel); as que o administrador remover não voltam
    COMMUNITY_SOURCES = [
        ("portainer-comunidade", "portainer", "https://raw.githubusercontent.com/Lissy93/portainer-templates/main/templates.json"),
        ("casaos-linuxserver", "casaos", "https://github.com/WisdomSky/CasaOS-LinuxServer-AppStore/archive/refs/heads/main.zip"),
        ("casaos-coolstore", "casaos", "https://github.com/WisdomSky/CasaOS-Coolstore/archive/refs/heads/main.zip"),
        ("casaos-casa-inteligente", "casaos", "https://github.com/mr-manuel/CasaOS-HomeAutomation-AppStore/archive/refs/tags/latest.zip"),
        ("zimaos-justserdar", "casaos", "https://github.com/justserdar/ZimaOS-AppStore/archive/refs/heads/main.zip"),
    ]

    def _catalog_init(self) -> None:
        if not self.db.one("SELECT 1 FROM catalog_sources WHERE builtin=1"):
            sid = self.db.x("INSERT INTO catalog_sources(name,kind,url,enabled,builtin,created_at) VALUES(?,?,?,?,?,?)", ("embutido", "builtin", "", 1, 1, time.time()))
            self._catalog_store(sid, builtin_specs())
            self._catalog_add_sources(self.DEFAULT_SOURCES)
        elif self.db.setting("catalog_builtin") != self._builtin_version():      # os itens que vêm com o painel mudam junto com ele
            self._catalog_store(self.db.one("SELECT id FROM catalog_sources WHERE builtin=1")["id"], builtin_specs())
        self.db.set_setting("catalog_builtin", self._builtin_version())
        if self.db.setting("catalog_community", "") != "1":
            known = {r["url"] for r in self.db.q("SELECT url FROM catalog_sources")}
            self._catalog_add_sources([s for s in self.COMMUNITY_SOURCES if s[2] not in known])
            self.db.set_setting("catalog_community", "1")
        self._catalog_texts_init()

    @staticmethod
    def _builtin_version() -> str:
        return hashlib.sha256(json.dumps(builtin_specs(), sort_keys=True).encode()).hexdigest()[:16]

    def _catalog_add_sources(self, sources) -> None:
        for name, kind, url in sources:
            self.db.x("INSERT OR IGNORE INTO catalog_sources(name,kind,url,enabled,builtin,created_at) VALUES(?,?,?,?,?,?)", (name, kind, url, 1, 0, time.time()))

    def _catalog_store(self, sid, items) -> None:
        self.db.x("DELETE FROM catalog_items WHERE source_id=?", (sid,))
        for key, s in items:
            summary = summary_of(s)
            self.db.x("INSERT INTO catalog_items(source_id,key,title,summary,find,description,category,logo,image,is_db,unsupported,spec) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (sid, key, s["title"][:120], summary, find_text(s, summary), s["description"], s.get("category", ""), s.get("logo", ""), s.get("image", ""), 1 if s.get("is_db") else 0, s.get("unsupported", ""), json.dumps(s)))
        self.db.x("UPDATE catalog_sources SET item_count=? WHERE id=?", (len(items), sid))

    def catalog_sources(self, actor) -> list[dict[str, Any]]:
        self.require(actor, "admin")
        return [dict(r, enabled=bool(r["enabled"]), builtin=bool(r["builtin"])) for r in self.db.q("SELECT * FROM catalog_sources ORDER BY builtin DESC, name")]

    def _allow_private_sources(self) -> bool:
        return self.db.setting("catalog_allow_private", "0") == "1"

    def catalog_settings(self, actor, d=None) -> dict[str, Any]:
        self.require(actor, "admin")
        if d is not None and "allow_private" in d:
            self.db.set_setting("catalog_allow_private", "1" if d["allow_private"] else "0")
            self.db.audit(actor["username"], "catalogo.config", "allow_private", "ligado" if d["allow_private"] else "desligado")
        return {"allow_private": self._allow_private_sources()}

    def catalog_source_add(self, actor, d) -> int:
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        kind = str(d.get("kind", ""))
        if kind not in ("portainer", "casaos"):
            raise self.Error("tipo: 'portainer' (JSON de templates) ou 'casaos' (zip de uma loja no formato CasaOS)")
        url = str(d.get("url", "")).strip()
        u = urllib.parse.urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname or len(url) > 400:
            raise self.Error("URL inválida")
        if self.db.one("SELECT 1 FROM catalog_sources WHERE name=?", (name,)):
            raise self.Error("já existe uma fonte com esse nome", 409)
        sid = self.db.x("INSERT INTO catalog_sources(name,kind,url,enabled,builtin,created_at) VALUES(?,?,?,?,?,?)", (name, kind, url, 1, 0, time.time()))
        self.db.audit(actor["username"], "catalogo.fonte_adicionada", name, url)
        return sid

    def catalog_source_remove(self, actor, sid) -> None:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM catalog_sources WHERE id=?", (sid,))
        if not r:
            raise self.Error("fonte não encontrada", 404)
        if r["builtin"]:
            raise self.Error("a fonte embutida não pode ser removida", 409)
        self.db.x("DELETE FROM catalog_items WHERE source_id=?", (sid,))
        self.db.x("DELETE FROM catalog_sources WHERE id=?", (sid,))
        self.db.audit(actor["username"], "catalogo.fonte_removida", r["name"])

    def _parse_portainer(self, data) -> list[Any]:
        templates = data.get("templates") if isinstance(data, dict) else data
        return parse_portainer(data, get=prefetch(templates if isinstance(templates, list) else [], self._allow_private_sources()))

    def catalog_refresh(self, actor, sid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM catalog_sources WHERE id=?", (sid,))
        if not r:
            raise self.Error("fonte não encontrada", 404)
        if r["builtin"]:
            return {"items": r["item_count"]}
        try:
            buf = fetch(r["url"], MAX_ZIP if r["kind"] == "casaos" else MAX_JSON, self._allow_private_sources())
            try:
                items = parse_casaos_zip(buf) if r["kind"] == "casaos" else self._parse_portainer(json.loads(buf.read().decode("utf-8", "replace")))
            finally:
                buf.close()
        except (CatalogError, json.JSONDecodeError, miniyaml.YamlError) as e:
            self.db.x("UPDATE catalog_sources SET last_error=?, last_fetch=? WHERE id=?", (str(e)[:300], time.time(), sid))
            raise self.Error(f"não consegui atualizar a fonte: {e}", 502) from None
        self._catalog_store(sid, items)
        self._logos_prune()
        self.db.x("UPDATE catalog_sources SET last_error='', last_fetch=? WHERE id=?", (time.time(), sid))
        self.db.audit(actor["username"], "catalogo.fonte_atualizada", r["name"], f"{len(items)} itens")
        ok = sum(1 for _, s in items if not s["unsupported"])
        return {"items": len(items), "installable": ok}

    def catalog_tick(self) -> None:
        """Quando o painel passa a ler as lojas de outro jeito, busca de novo as que já estavam carregadas. Uma tentativa por versão da leitura."""
        if self.db.setting("catalog_reader") == READER:
            return
        self.db.set_setting("catalog_reader", READER)
        for r in self.db.q("SELECT id FROM catalog_sources WHERE builtin=0 AND enabled=1 AND id IN (SELECT source_id FROM catalog_items)"):
            try:
                self.catalog_refresh({"username": "sistema", "role": "admin"}, r["id"])
            except PanelError:
                pass            # fica o que já estava, e o motivo aparece na tela das lojas

    def catalog_page(self, q="", source="", only_db=False, blocked=False, offset=0, limit=60) -> dict[str, Any]:
        """Uma página da vitrine: as lojas somam mais de mil itens, então quem filtra é o banco."""
        where, args = ["s.enabled=1"], []
        for word in q.split()[:6]:
            where.append("i.find LIKE ?")
            args.append(f"%{fold(word)}%")
        if source:
            where.append("s.name=?")
            args.append(source)
        if only_db:
            where.append("i.is_db=1")
        frm = "FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id WHERE " + " AND ".join(where)
        n = self.db.one(f"SELECT COUNT(*) total, COALESCE(SUM(i.unsupported<>''),0) hidden {frm}", tuple(args))      # nosec B608 (frm só tem texto fixo)
        if not blocked:
            frm += " AND i.unsupported=''"
        rows = self.db.q("SELECT i.id,i.key,i.title,i.summary description,i.category,i.logo,i.image,i.is_db,i.unsupported,i.spec LIKE '%\"stack\": {%' stack,s.name source "      # nosec B608
                         f"{frm} ORDER BY (i.unsupported<>''), (i.title LIKE ?) DESC, s.builtin DESC, i.title COLLATE NOCASE, i.id LIMIT ? OFFSET ?",
                         (*args, f"{q.strip()}%", max(1, min(int(limit), 200)), max(0, int(offset))))
        have = self.installed_from_store()
        return {"items": [dict(r, logo=logo_url(r["id"], r["logo"]), is_db=bool(r["is_db"]), stack=bool(r["stack"]), installed=have.get(f"{r['source']}/{r['key']}", [])) for r in rows], "total": n["total"] if blocked else n["total"] - n["hidden"], "hidden": n["hidden"],
                "sources": [r["name"] for r in self.db.q("SELECT name FROM catalog_sources WHERE enabled=1 AND item_count>0 ORDER BY builtin DESC, name")]}

    def catalog_search(self, q="", category="", only_db=False, limit=300) -> list[dict[str, Any]]:
        sql = ("SELECT i.id,i.key,i.title,i.summary description,i.category,i.logo,i.image,i.is_db,i.unsupported,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id "
               "WHERE s.enabled=1")
        args: list[Any] = []
        if q:
            sql += " AND i.find LIKE ?"
            args.append(f"%{fold(q)}%")
        if category:
            sql += " AND i.category LIKE ?"
            args.append(f"%{category}%")
        if only_db:
            sql += " AND i.is_db=1"
        sql += " ORDER BY (i.unsupported<>''), s.builtin DESC, i.title LIMIT ?"
        args.append(min(int(limit), 1000))
        return [dict(r, logo=logo_url(r["id"], r["logo"]), is_db=bool(r["is_db"])) for r in self.db.q(sql, tuple(args))]

    def catalog_item(self, item_id) -> dict[str, Any]:
        r = self.db.one("SELECT i.*, s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id WHERE i.id=?", (item_id,))
        if not r:
            raise self.Error("item não encontrado", 404)
        spec = json.loads(r["spec"])
        for e in spec.get("env", []):
            if e.get("secret") and e.get("default") and e["default"].lower() in WEAK:
                e["default"] = ""                # nunca sugerimos senha fraca da loja
            elif PRIVATE_URL.match(e.get("default") or ""):
                e["example"], e["default"] = e["default"], ""      # endereço da casa de quem escreveu a loja: aqui não funciona
        spec["description"] = plain(spec.get("description"))
        if spec.get("engine") and spec.get("image"):
            spec["image"] = self.p.data.image_that_runs(spec["image"])      # antes de baixar: a tela já mostra a versão que vai ser instalada
        return dict(id=r["id"], key=r["key"], source=r["source"], summary=r["summary"], logo=logo_url(r["id"], r["logo"]), **{k: spec.get(k) for k in ("title", "description", "category", "image", "env", "ports", "volumes", "command", "warnings", "unsupported", "engine", "is_db", "stack")})

    # ------------------------------------------------------------------ instalação
    def _resolve_env(self, spec, name, overrides) -> tuple[dict[Any, Any], dict[Any, Any]]:
        env, generated = {}, {}
        tz = os.environ.get("TZ") or "UTC"
        for e in spec["env"]:
            n = e["name"]
            val = overrides.get(n)
            if (val == "" or (val is None and e.get("example"))) and not e.get("required"):
                continue                     # a pessoa apagou, ou a loja só trazia um exemplo: a variável nem é criada
            if val is None:
                val = e.get("default", "")
            val = (str(val).replace("${AppID}", name).replace("$AppID", name).replace("${PUID}", "1000").replace("$PUID", "1000")
                   .replace("${PGID}", "1000").replace("$PGID", "1000").replace("${TZ}", tz).replace("$TZ", tz))
            if "$default_pwd" in val or "${default_pwd}" in val:
                val = val.replace("${default_pwd}", "$default_pwd")
                pw = _secrets.token_urlsafe(18)
                generated[n] = pw
                val = val.replace("$default_pwd", pw)
            elif e.get("secret") and (overrides.get(n) is None) and val.strip().lower() in WEAK:
                val = strong_value(n)
                generated[n] = val
            if not re.fullmatch(r"[^\x00\r\n]{0,2000}", val):
                raise self.Error(f"valor inválido em {n}")
            env[n] = val
        known = {e["name"] for e in spec["env"]}
        for n in overrides:
            if n not in known:
                raise self.Error(f"variável desconhecida: {n}")
        return env, generated

    @staticmethod
    def _overrides(item, d) -> dict[str, Any]:
        """Só o que a pessoa preencheu. Campo comum apagado conta como "não usar"; senha em branco quer dizer "gere uma"."""
        secret = {e["name"] for e in item["env"] if e.get("secret")}
        return {str(k): str(v) for k, v in (d.get("env") or {}).items() if v is not None and (str(v) != "" or k not in secret)}

    def install_check(self, item, d) -> str:
        """Tudo o que pode ser recusado antes de baixar qualquer coisa. Devolve o nome já normalizado."""
        if item["unsupported"]:
            raise self.Error(f"este item não pode ser instalado: {item['unsupported']}", 409)
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        env, _ = self._resolve_env(item, name, self._overrides(item, d))
        if item["stack"]:
            self.stack_check(item, name, env, d.get("discard") is True)
            return name
        if self.db.one("SELECT 1 FROM services WHERE name=?", (name,)) or self.db.one("SELECT 1 FROM databases WHERE name=?", (name,)):
            raise self.Error("já existe um banco/serviço com esse nome", 409)
        self.p.security.image_policy_gate(item["image"])
        if d.get("storage_id"):
            self.p.machines.storage_check_for_install(whole(d["storage_id"], "local de armazenamento", "storage_id"))
        elif item["volumes"]:
            raise self.Error("escolha o local de armazenamento (disco) onde os dados ficarão")
        return name

    def catalog_install(self, actor, item_id, d) -> dict[str, Any]:
        """Instala e só devolve no fim. A tela usa `install_start`, que faz o mesmo em segundo plano e mostra o andamento."""
        self.require(actor, "admin")
        return self.install_item(actor, self.catalog_item(item_id), d)

    def install_item(self, actor, item, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name = self.install_check(item, d)
        overrides = self._overrides(item, d)
        if item["stack"]:
            env, generated = self._resolve_env(item, name, overrides)
            return self.stack_install(actor, item, name, env, generated, discard=d.get("discard") is True)
        storage_id = d.get("storage_id") or None
        # bancos que o painel já domina (Postgres/MySQL/Redis oficiais): instala pelo caminho integrado (backup, URL, vínculo)
        if item["engine"]:
            vol = item["volumes"][0]["container"] if item["volumes"] and item["engine"] not in ("mariadb", "mongo") else None      # esses dois podem listar outras pastas antes da de dados
            sid = self.p.data.create_database(actor, name, item["engine"], storage_id, image=item["image"], mount=vol, store_item=f"{item['source']}/{item['key']}")
            self.db.audit(actor["username"], "catalogo.instalado", name, f"{item['source']}/{item['key']} (integrado)")
            return {"kind": "database", "id": sid, "generated": {}, "ports": [], "note": "Banco integrado: use 'Revelar senha' em Bancos de dados."}
        env, generated = self._resolve_env(item, name, overrides)
        missing = [e["name"] for e in item["env"] if not e.get("preset") and e["name"] not in env]
        loc = self.p.machines.storage_check_for_install(int(storage_id)) if storage_id else None
        container = f"tb-svc-{name}"
        base_rel = legacy.data_folder(loc["path"], f"svc-{name}") if loc else f"{legacy.NAME}/svc-{name}"
        mounts, rels = [], []
        for i, v in enumerate(item["volumes"]):
            rel = f"{base_rel}/{i + 1}-{slug(v['container'])[:40] or 'dados'}"
            rels.append(rel)
            mounts.append((f"{loc['path']}/{rel}", v["container"]))      # type: ignore[index]
        if loc and rels:
            ok, out = self.engine.ensure_dirs(loc["path"], rels, item["image"])
            if not ok:
                raise self.Error(f"não consegui criar as pastas de dados em {loc['path']}: {out}", 500)
        expose = bool(d.get("expose"))
        ports = []
        with self.db.lock:          # duas instalações ao mesmo tempo nunca recebem a mesma porta
            for p in item["ports"]:
                hp = self.p.apps.free_port("services")
                ports.append((hp, p["container"], p["proto"]))
                self.db.x("INSERT OR IGNORE INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,?)", (-1, hp, p["container"], p["proto"]))
            self.db.x("DELETE FROM service_ports WHERE service_id=-1")
            sid = self.db.x(f"INSERT INTO services(id,name,title,image,container,env,command,storage_id,data_base,mounts,status,source,item_key,expose,is_db,created_at) VALUES({next_id('services', 'service')},?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, item["title"], item["image"], container, self.db.seal(json.dumps(env)), json.dumps(item["command"]) if item["command"] else None, loc["id"] if loc else None,
                         f"{loc['path']}/{base_rel}" if loc and rels else "", json.dumps(mounts), "starting", item["source"], item["key"], 1 if expose else 0, 1 if item["is_db"] else 0, time.time()))
            for hp, cp, proto in ports:
                self.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,?)", (sid, hp, cp, proto))
        ok, out = self.engine.start_service(container, item["image"], env, ports, mounts, item["command"], "1g", "0.0.0.0" if expose else "127.0.0.1")
        self.db.x("UPDATE services SET status=? WHERE id=?", ("running" if ok else "error", sid))
        self.db.audit(actor["username"], "catalogo.instalado", name, f"{item['source']}/{item['key']} {item['image']}" + (f" em {loc['name']}" if loc else "") + (" EXPOSTO na rede" if expose else ""))
        if not ok:
            raise self.Error(f"serviço criado, mas falhou ao iniciar: {out}", 500)
        adopted = self.p.data.adopt_service_database(sid) if item["is_db"] else None
        if adopted:
            return {"kind": "database", "id": adopted, "generated": generated, "ports": [], "note": "Banco integrado: veja em Bancos de dados."}
        return {"kind": "service", "id": sid, "generated": generated, "missing_optional": missing, "ports": [{"host": hp, "container": cp, "proto": pr} for hp, cp, pr in ports],
                "bind": "0.0.0.0" if expose else "127.0.0.1"}
