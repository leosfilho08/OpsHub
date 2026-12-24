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

from . import miniyaml
from .catalogspec import builtin_specs, CatalogError, fetch, MAX_JSON, MAX_ZIP, parse_casaos_zip, parse_portainer, prefetch, slug, WEAK



LONG_KEY = re.compile(r"(SECRET|KEY|SALT)(_BASE)?$", re.I)      # chaves de assinatura costumam exigir 32 bytes ou mais


def strong_value(name):
    if re.search(r"(^|_)APP_KEY$", name, re.I):
        return "base64:" + base64.b64encode(_secrets.token_bytes(32)).decode()       # formato do Laravel, de onde vem esse nome
    return _secrets.token_hex(32) if LONG_KEY.search(name) else _secrets.token_urlsafe(18)


# ------------------------------------------------------------------ painel
class CatalogMixin:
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

    def _catalog_init(self):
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

    @staticmethod
    def _builtin_version():
        return hashlib.sha256(json.dumps(builtin_specs(), sort_keys=True).encode()).hexdigest()[:16]

    def _catalog_add_sources(self, sources):
        for name, kind, url in sources:
            self.db.x("INSERT OR IGNORE INTO catalog_sources(name,kind,url,enabled,builtin,created_at) VALUES(?,?,?,?,?,?)", (name, kind, url, 1, 0, time.time()))

    def _catalog_store(self, sid, items):
        self.db.x("DELETE FROM catalog_items WHERE source_id=?", (sid,))
        for key, s in items:
            self.db.x("INSERT INTO catalog_items(source_id,key,title,description,category,logo,image,is_db,unsupported,spec) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (sid, key, s["title"][:120], s["description"], s.get("category", ""), s.get("logo", ""), s.get("image", ""), 1 if s.get("is_db") else 0, s.get("unsupported", ""), json.dumps(s)))
        self.db.x("UPDATE catalog_sources SET item_count=? WHERE id=?", (len(items), sid))

    def catalog_sources(self, actor):
        self.require(actor, "admin")
        return [dict(r, enabled=bool(r["enabled"]), builtin=bool(r["builtin"])) for r in self.db.q("SELECT * FROM catalog_sources ORDER BY builtin DESC, name")]

    def _allow_private_sources(self):
        return self.db.setting("catalog_allow_private", "0") == "1"

    def catalog_settings(self, actor, d=None):
        self.require(actor, "admin")
        if d is not None and "allow_private" in d:
            self.db.set_setting("catalog_allow_private", "1" if d["allow_private"] else "0")
            self.db.audit(actor["username"], "catalogo.config", "allow_private", "ligado" if d["allow_private"] else "desligado")
        return {"allow_private": self._allow_private_sources()}

    def catalog_source_add(self, actor, d):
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

    def catalog_source_remove(self, actor, sid):
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM catalog_sources WHERE id=?", (sid,))
        if not r:
            raise self.Error("fonte não encontrada", 404)
        if r["builtin"]:
            raise self.Error("a fonte embutida não pode ser removida", 409)
        self.db.x("DELETE FROM catalog_items WHERE source_id=?", (sid,))
        self.db.x("DELETE FROM catalog_sources WHERE id=?", (sid,))
        self.db.audit(actor["username"], "catalogo.fonte_removida", r["name"])

    def _parse_portainer(self, data):
        templates = data.get("templates") if isinstance(data, dict) else data
        return parse_portainer(data, get=prefetch(templates if isinstance(templates, list) else [], self._allow_private_sources()))

    def catalog_refresh(self, actor, sid):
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
        self.db.x("UPDATE catalog_sources SET last_error='', last_fetch=? WHERE id=?", (time.time(), sid))
        self.db.audit(actor["username"], "catalogo.fonte_atualizada", r["name"], f"{len(items)} itens")
        ok = sum(1 for _, s in items if not s["unsupported"])
        return {"items": len(items), "installable": ok}

    def catalog_page(self, q="", source="", only_db=False, blocked=False, offset=0, limit=60):
        """Uma página da vitrine: as lojas somam mais de mil itens, então quem filtra é o banco."""
        where, args = ["s.enabled=1"], []
        for word in q.split()[:6]:
            where.append("(i.title LIKE ? OR i.description LIKE ? OR i.image LIKE ? OR i.category LIKE ?)")
            args += [f"%{word}%"] * 4
        if source:
            where.append("s.name=?")
            args.append(source)
        if only_db:
            where.append("i.is_db=1")
        frm = "FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id WHERE " + " AND ".join(where)
        n = self.db.one(f"SELECT COUNT(*) total, COALESCE(SUM(i.unsupported<>''),0) hidden {frm}", tuple(args))      # nosec B608 (frm só tem texto fixo)
        if not blocked:
            frm += " AND i.unsupported=''"
        rows = self.db.q("SELECT i.id,i.key,i.title,i.description,i.category,i.image,i.is_db,i.unsupported,i.spec LIKE '%\"stack\": {%' stack,s.name source "      # nosec B608
                         f"{frm} ORDER BY (i.unsupported<>''), (i.title LIKE ?) DESC, s.builtin DESC, i.title COLLATE NOCASE, i.id LIMIT ? OFFSET ?",
                         (*args, f"{q.strip()}%", max(1, min(int(limit), 200)), max(0, int(offset))))
        return {"items": [dict(r, is_db=bool(r["is_db"]), stack=bool(r["stack"])) for r in rows], "total": n["total"] if blocked else n["total"] - n["hidden"], "hidden": n["hidden"],
                "sources": [r["name"] for r in self.db.q("SELECT name FROM catalog_sources WHERE enabled=1 AND item_count>0 ORDER BY builtin DESC, name")]}

    def catalog_search(self, q="", category="", only_db=False, limit=300):
        sql = ("SELECT i.id,i.key,i.title,i.description,i.category,i.logo,i.image,i.is_db,i.unsupported,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id "
               "WHERE s.enabled=1")
        args = []
        if q:
            sql += " AND (i.title LIKE ? OR i.description LIKE ? OR i.image LIKE ?)"
            args += [f"%{q}%"] * 3
        if category:
            sql += " AND i.category LIKE ?"
            args.append(f"%{category}%")
        if only_db:
            sql += " AND i.is_db=1"
        sql += " ORDER BY (i.unsupported<>''), s.builtin DESC, i.title LIMIT ?"
        args.append(min(int(limit), 1000))
        return [dict(r, is_db=bool(r["is_db"])) for r in self.db.q(sql, tuple(args))]

    def catalog_item(self, item_id):
        r = self.db.one("SELECT i.*, s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id WHERE i.id=?", (item_id,))
        if not r:
            raise self.Error("item não encontrado", 404)
        spec = json.loads(r["spec"])
        for e in spec.get("env", []):
            if e.get("secret") and e.get("default") and e["default"].lower() in WEAK:
                e["default"] = ""                # nunca sugerimos senha fraca da loja
        return dict(id=r["id"], key=r["key"], source=r["source"], **{k: spec.get(k) for k in ("title", "description", "category", "logo", "image", "env", "ports", "volumes", "command", "warnings", "unsupported", "engine", "is_db", "stack")})

    # ------------------------------------------------------------------ instalação
    def _resolve_env(self, spec, name, overrides):
        env, generated = {}, {}
        tz = os.environ.get("TZ") or "UTC"
        for e in spec["env"]:
            n = e["name"]
            val = overrides.get(n)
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
        for n in overrides:
            if n not in env:
                raise self.Error(f"variável desconhecida: {n}")
        return env, generated

    def catalog_install(self, actor, item_id, d):
        self.require(actor, "admin")
        item = self.catalog_item(item_id)
        if item["unsupported"]:
            raise self.Error(f"este item não pode ser instalado: {item['unsupported']}", 409)
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if item["stack"]:
            overrides = {str(k): str(v) for k, v in (d.get("env") or {}).items() if v is not None and str(v) != ""}
            env, generated = self._resolve_env(item, name, overrides)
            return self.stack_install(actor, item, name, env, generated, discard=d.get("discard") is True)
        if self.db.one("SELECT 1 FROM services WHERE name=?", (name,)) or self.db.one("SELECT 1 FROM databases WHERE name=?", (name,)):
            raise self.Error("já existe um banco/serviço com esse nome", 409)
        self.image_policy_gate(item["image"])
        storage_id = d.get("storage_id") or None
        if item["volumes"] and not storage_id:
            raise self.Error("escolha o local de armazenamento (disco) onde os dados ficarão")
        overrides = {str(k): str(v) for k, v in (d.get("env") or {}).items() if v is not None and str(v) != ""}
        # bancos que o painel já domina (Postgres/MySQL/Redis oficiais): instala pelo caminho integrado (backup, URL, vínculo)
        if item["engine"]:
            vol = item["volumes"][0]["container"] if item["volumes"] and item["engine"] not in ("mariadb", "mongo") else None      # esses dois podem listar outras pastas antes da de dados
            sid = self.create_database(actor, name, item["engine"], storage_id, image=item["image"], mount=vol)
            self.db.audit(actor["username"], "catalogo.instalado", name, f"{item['source']}/{item['key']} (integrado)")
            return {"kind": "database", "id": sid, "generated": {}, "ports": [], "note": "Banco integrado: use 'Revelar senha' em Bancos de dados."}
        env, generated = self._resolve_env(item, name, overrides)
        missing = [e["name"] for e in item["env"] if not e.get("preset") and e["name"] not in env]
        loc = self.storage_check_for_install(int(storage_id)) if storage_id else None
        container = f"tb-svc-{name}"
        base_rel = f"terabits/svc-{name}"
        mounts, rels = [], []
        for i, v in enumerate(item["volumes"]):
            rel = f"{base_rel}/{i + 1}-{slug(v['container'])[:40] or 'dados'}"
            rels.append(rel)
            mounts.append((f"{loc['path']}/{rel}", v["container"]))
        if loc and rels:
            ok, out = self.engine.ensure_dirs(loc["path"], rels, item["image"])
            if not ok:
                raise self.Error(f"não consegui criar as pastas de dados em {loc['path']}: {out}", 500)
        expose = bool(d.get("expose"))
        ports = []
        for p in item["ports"]:
            hp = self.free_port(16000)
            ports.append((hp, p["container"], p["proto"]))
            self.db.x("INSERT OR IGNORE INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,?)", (-1, hp, p["container"], p["proto"]))     # reserva a porta durante a instalação
        self.db.x("DELETE FROM service_ports WHERE service_id=-1")
        sid = self.db.x("INSERT INTO services(name,title,image,container,env,command,storage_id,data_base,mounts,status,source,item_key,expose,is_db,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, item["title"], item["image"], container, self.db.seal(json.dumps(env)), json.dumps(item["command"]) if item["command"] else None, loc["id"] if loc else None,
                         f"{loc['path']}/{base_rel}" if loc and rels else "", json.dumps(mounts), "starting", item["source"], item["key"], 1 if expose else 0, 1 if item["is_db"] else 0, time.time()))
        for hp, cp, proto in ports:
            self.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,?)", (sid, hp, cp, proto))
        ok, out = self.engine.start_service(container, item["image"], env, ports, mounts, item["command"], "1g", "0.0.0.0" if expose else "127.0.0.1")
        self.db.x("UPDATE services SET status=? WHERE id=?", ("running" if ok else "error", sid))
        self.db.audit(actor["username"], "catalogo.instalado", name, f"{item['source']}/{item['key']} {item['image']}" + (f" em {loc['name']}" if loc else "") + (" EXPOSTO na rede" if expose else ""))
        if not ok:
            raise self.Error(f"serviço criado, mas falhou ao iniciar: {out}", 500)
        adopted = self.adopt_service_database(sid) if item["is_db"] else None
        if adopted:
            return {"kind": "database", "id": adopted, "generated": generated, "ports": [], "note": "Banco integrado: veja em Bancos de dados."}
        return {"kind": "service", "id": sid, "generated": generated, "missing_optional": missing, "ports": [{"host": hp, "container": cp, "proto": pr} for hp, cp, pr in ports],
                "bind": "0.0.0.0" if expose else "127.0.0.1"}

    # ------------------------------------------------------------------ serviços instalados
    def _svc(self, sid):
        r = self.db.one("SELECT * FROM services WHERE id=?", (sid,))
        if not r:
            raise self.Error("serviço não encontrado", 404)
        return r

    def services_list(self):
        out = []
        for r in self.db.q("SELECT * FROM services ORDER BY name"):
            ports = self.db.q("SELECT host_port,container_port,proto FROM service_ports WHERE service_id=? ORDER BY container_port", (r["id"],))
            st = self.engine.status(r["container"]) if r["status"] != "error" else "error"
            out.append({"id": r["id"], "name": r["name"], "title": r["title"], "image": r["image"], "container": r["container"], "status": st, "is_db": bool(r["is_db"]),
                        "source": r["source"], "expose": bool(r["expose"]), "ports": ports, "storage": self._storage_label(r["storage_id"]), "data_base": r["data_base"], "created_at": r["created_at"],
                        "env_keys": sorted(json.loads(r["env"] or "{}").keys())})
        return out

    def service_action(self, actor, sid, action):
        self.require(actor, "admin")
        r = self._svc(sid)
        if action not in ("start", "stop", "restart"):
            raise self.Error("ação inválida")
        if action in ("start", "restart") and self.engine.status(r["container"]) == "absent":
            ports = [(p["host_port"], p["container_port"], p["proto"]) for p in self.db.q("SELECT * FROM service_ports WHERE service_id=?", (sid,))]
            ok, out = self.engine.start_service(r["container"], r["image"], json.loads(r["env"] or "{}"), ports, [tuple(m) for m in json.loads(r["mounts"] or "[]")],
                                                json.loads(r["command"]) if r["command"] else None, "1g", "0.0.0.0" if r["expose"] else "127.0.0.1")
        else:
            ok, out = self.engine.container_action(r["container"], action)
        self.db.audit(actor["username"], f"servico.{action}", r["name"], "" if ok else out)
        if not ok:
            raise self.Error(f"falhou: {out}", 500)
        self.db.x("UPDATE services SET status=? WHERE id=?", ("stopped" if action == "stop" else "running", sid))
        return {"ok": True}

    def service_logs(self, actor, sid):
        self.require(actor, "admin")
        return {"logs": self.engine.logs(self._svc(sid)["container"], 300)}

    def service_reveal(self, actor, sid):
        self.require(actor, "admin")
        r = self._svc(sid)
        self.db.audit(actor["username"], "servico.variaveis_reveladas", r["name"])
        return {"env": json.loads(r["env"] or "{}")}

    def service_remove(self, actor, sid, delete_data=False):
        self.require(actor, "admin")
        r = self._svc(sid)
        if self.db.one("SELECT 1 FROM secret_vaults WHERE service_id=?", (sid,)):
            raise self.Error("este serviço é o cofre de segredos do painel; remova-o na página Cofres de segredos", 409)
        self.engine.stop(r["container"])
        note = "dados preservados"
        if delete_data and r["data_base"] and r["storage_id"]:
            loc = self.db.one("SELECT * FROM storage_locations WHERE id=?", (r["storage_id"],))
            if loc and r["data_base"] == f"{loc['path']}/terabits/svc-{r['name']}":
                ok, out = self.engine.remove_dirs(loc["path"], f"terabits/svc-{r['name']}", r["image"])
                if not ok:
                    raise self.Error(f"o serviço foi parado, mas não consegui apagar os dados: {out}", 500)
                note = "dados APAGADOS do disco"
        self.db.x("DELETE FROM service_ports WHERE service_id=?", (sid,))
        self.db.x("DELETE FROM services WHERE id=?", (sid,))
        self.db.audit(actor["username"], "servico.removido", r["name"], note + (f" ({r['data_base']})" if r["data_base"] else ""))
