"""Catálogo de aplicações/bancos de lojas externas (Portainer, CasaOS/ZimaOS) e instalação segura no disco escolhido.

Princípio de segurança: um arquivo de loja é conteúdo de terceiros. O painel NÃO executa o compose: ele lê um subconjunto seguro
(imagem, portas, variáveis, pastas de dados, comando) e RECUSA o que daria poder de root ao container (privileged, cap_add, devices, rede/pid do host,
docker.sock, pastas do sistema). Pastas de dados são sempre refeitas dentro do local de armazenamento escolhido.
Cada item é marcado como instalável ou "não suportado" (com o motivo), e o instalador é exclusivo de administradores.
"""
import ipaddress
import json
import os
import re
import secrets as _secrets
import shlex
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import miniyaml

MAX_JSON, MAX_ZIP, MAX_COMPOSE, MAX_ITEMS, MAX_ZIP_FILES = 8 << 20, 400 << 20, 2 << 20, 4000, 30000
IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,120}(:[A-Za-z0-9._-]{1,80})?(@sha256:[a-f0-9]{64})?$")
SECRET_NAME = re.compile(r"(PASS(WORD)?|PWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|AUTH_?KEY|MASTER_?KEY)", re.I)
WEAK = {"", "casaos", "password", "senha", "changeme", "change-me", "admin", "root", "postgres", "mysql", "mariadb", "secret", "123456", "12345678", "test", "user", "dbpass"}
DB_IMAGE = re.compile(r"(^|/)(postgres|postgis|mysql|mariadb|mongo|mongodb|redis|valkey|keydb|memcached|influxdb|clickhouse|cockroach|couchdb|cassandra|mssql|sql-server|elasticsearch|opensearch|"
                      r"questdb|timescaledb|neo4j|arangodb|surrealdb|dragonfly|rethinkdb|cratedb|crate|mongo-express)([:/@-]|$)", re.I)
INTEGRATED = {"postgres": "postgres", "mysql": "mysql", "redis": "redis"}      # imagens oficiais que o painel já sabe fazer backup, URL e vínculo
SYSTEM_SRC = ("/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var/run", "/var/lib/docker", "/var/lib")
IGNORED_SRC = {"/etc/localtime", "/etc/timezone", "/etc/hosts", "/etc/resolv.conf", "/etc/machine-id", "/etc/passwd", "/etc/group"}

BUILTIN = [
    dict(key="postgres", title="PostgreSQL", description="Banco relacional. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações.", image="postgres:16-alpine", engine="postgres",
         ports=[5432], volumes=["/var/lib/postgresql/data"], env=[]),
    dict(key="mysql", title="MySQL", description="Banco relacional. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações.", image="mysql:8.4", engine="mysql",
         ports=[3306], volumes=["/var/lib/mysql"], env=[]),
    dict(key="redis", title="Redis", description="Cache e filas em memória (com senha). Integrado ao painel.", image="redis:7-alpine", engine="redis", ports=[6379], volumes=["/data"], env=[]),
    dict(key="mariadb", title="MariaDB", description="Compatível com MySQL. Instala como serviço genérico (sem backup automático do painel).", image="mariadb:11", ports=[3306], volumes=["/var/lib/mysql"],
         env=[dict(name="MARIADB_ROOT_PASSWORD", label="Senha do root", secret=True), dict(name="MARIADB_DATABASE", label="Banco inicial", default="app"),
              dict(name="MARIADB_USER", label="Usuário", default="app"), dict(name="MARIADB_PASSWORD", label="Senha do usuário", secret=True)]),
    dict(key="mongo", title="MongoDB", description="Banco de documentos. Serviço genérico (sem backup automático do painel).", image="mongo:7", ports=[27017], volumes=["/data/db"],
         env=[dict(name="MONGO_INITDB_ROOT_USERNAME", label="Usuário administrador", default="root"), dict(name="MONGO_INITDB_ROOT_PASSWORD", label="Senha do administrador", secret=True)]),
    dict(key="valkey", title="Valkey", description="Cache/filas compatível com Redis, com senha. Serviço genérico.", image="valkey/valkey:8-alpine", ports=[6379], volumes=["/data"],
         env=[dict(name="VALKEY_PASSWORD", label="Senha", secret=True)], command=["sh", "-c", 'exec valkey-server --requirepass "$VALKEY_PASSWORD" --save 300 1 --appendonly no']),
    dict(key="memcached", title="Memcached", description="Cache em memória (sem persistência e sem senha: use só pela rede interna).", image="memcached:1.6-alpine", ports=[11211], volumes=[], env=[]),
]


class CatalogError(ValueError):
    pass


# ------------------------------------------------------------------ rede (com proteção contra SSRF)
def _check_host(host, allow_private):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        raise CatalogError(f"não consegui resolver {host}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            raise CatalogError(f"endereço {ip} não permitido")
        if (ip.is_private or ip.is_loopback) and not allow_private:
            raise CatalogError("endereço interno bloqueado (para listas em rede local, ligue 'permitir fontes na rede interna' nas configurações do catálogo)")


class _Guard(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_private):
        self.allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlparse(newurl)
        if u.scheme not in ("http", "https") or (u.scheme == "http" and not self.allow_private):
            raise CatalogError("redirecionamento para endereço não permitido")
        _check_host(u.hostname or "", self.allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, allow_private=False, timeout=60):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise CatalogError("URL inválida")
    if u.scheme == "http" and not allow_private:
        raise CatalogError("use https (http só é aceito para fontes na rede interna)")
    _check_host(u.hostname, allow_private)
    opener = urllib.request.build_opener(_Guard(allow_private))
    req = urllib.request.Request(url, headers={"User-Agent": "TerabitsPanel/1.0"})
    try:
        with opener.open(req, timeout=timeout) as r:
            if int(r.headers.get("Content-Length") or 0) > limit:
                raise CatalogError("arquivo maior que o limite permitido")
            buf, total = tempfile.SpooledTemporaryFile(max_size=8 << 20), 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    buf.close()
                    raise CatalogError("arquivo maior que o limite permitido")
                buf.write(chunk)
            buf.seek(0)
            return buf
    except urllib.error.HTTPError as e:
        raise CatalogError(f"a fonte respondeu HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise CatalogError(f"não consegui acessar a fonte: {e.reason}") from None


# ------------------------------------------------------------------ normalização (o coração da segurança)
def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:60] or "item"


def pick_lang(v):
    if isinstance(v, dict):
        for k in ("pt_BR", "pt_br", "en_US", "en_us"):
            if v.get(k):
                return str(v[k])
        return str(next(iter(v.values()), ""))
    return "" if v is None else str(v)


def shell_words(c):
    if c is None or c == "":
        return None
    if isinstance(c, list):
        return [str(x) for x in c]
    try:
        return shlex.split(str(c))
    except ValueError:
        raise CatalogError("comando com aspas inválidas") from None


def image_repo(image):
    r = image.split("@")[0]
    r = r.rsplit(":", 1)[0] if ":" in r.rsplit("/", 1)[-1] else r
    for pre in ("docker.io/", "index.docker.io/", "registry-1.docker.io/"):
        if r.startswith(pre):
            r = r[len(pre):]
    return r[len("library/"):] if r.startswith("library/") else r


def finish(spec):
    """Regras comuns: valida a imagem, classifica banco/engine integrada e junta avisos."""
    spec.setdefault("warnings", [])
    spec.setdefault("unsupported", "")
    spec.setdefault("env", [])
    spec.setdefault("ports", [])
    spec.setdefault("volumes", [])
    img = spec.get("image", "")
    if not spec["unsupported"]:
        if not img or not IMAGE_REF.match(img):
            spec["unsupported"] = f"imagem inválida ou ausente ({img[:60]!r})"
        elif any(x in img for x in ("${", "$")):
            spec["unsupported"] = "imagem depende de variável do compose"
    spec["engine"] = INTEGRATED.get(image_repo(img.lower())) if img and not spec["unsupported"] else None
    spec["is_db"] = bool(spec.get("is_db") or (img and DB_IMAGE.search(img.lower())))
    if img and not spec["unsupported"] and (":" not in img.split("/")[-1].split("@")[0] or img.endswith(":latest")) and "@sha256:" not in img:
        spec["warnings"].append("a imagem não tem versão fixa (:latest); uma atualização do fabricante pode quebrar o serviço.")
    if spec["volumes"] and spec["engine"] is None and not spec["unsupported"]:
        pass
    return spec


def _port_list(raw):
    out = []
    for p in raw or []:
        proto, cport = "tcp", None
        if isinstance(p, dict):
            cport, proto = p.get("target") or p.get("container"), (p.get("protocol") or "tcp")
        else:
            s = str(p).strip()
            if "/" in s:
                s, proto = s.rsplit("/", 1)
            cport = s.split(":")[-1].split("-")[0]
        try:
            cport = int(str(cport).strip())
        except (TypeError, ValueError):
            continue
        if 1 <= cport <= 65535 and proto in ("tcp", "udp") and not any(x["container"] == cport and x["proto"] == proto for x in out):
            out.append({"container": cport, "proto": proto})
    return out[:12]


def _volume_check(src, dst, spec, readonly=False):
    """Decide o que fazer com uma pasta pedida: ('keep', ...) vira pasta de dados no disco escolhido; ('skip') é ignorada; levanta se perigosa."""
    dst = str(dst)
    if not re.match(r"^/[A-Za-z0-9._/@+-]{1,200}$", dst):
        raise CatalogError(f"pasta de destino inválida no container: {dst[:60]}")
    s = "" if src is None else str(src)
    if "docker.sock" in s or "docker.sock" in dst:
        raise CatalogError("monta o docker.sock (dá controle total da máquina ao container)")
    if s in IGNORED_SRC:
        spec["warnings"].append(f"o arquivo {s} do host seria montado; foi ignorado.")
        return None
    if s.startswith("/") and s != "/DATA" and not s.startswith("/DATA/"):
        for sysd in SYSTEM_SRC:
            if s == sysd or (sysd != "/" and s.startswith(sysd + "/")):
                raise CatalogError(f"monta {s}, uma pasta do sistema do host")
        if s == "/":
            raise CatalogError("monta a raiz do host")
    if s.startswith("/DATA/") and not re.search(r"AppData|\$AppID|\$\{AppID\}", s):
        spec["warnings"].append(f"{dst}: a loja usaria a pasta compartilhada {s}; aqui ela é criada vazia dentro do disco escolhido (aponte-a depois, se quiser dados existentes).")
    return {"container": dst, "readonly": bool(readonly), "shared": bool(s.startswith("/DATA/") and not re.search(r"AppData|\$AppID|\$\{AppID\}", s))}


def normalize_portainer(t, source_label):
    title = str(t.get("title") or t.get("name") or "").strip()
    spec = dict(title=title, description=str(t.get("description") or "")[:600], category=", ".join(str(c) for c in (t.get("categories") or []))[:120], logo=str(t.get("logo") or "")[:300],
                image=str(t.get("image") or "").strip(), warnings=[], unsupported="", env=[], ports=[], volumes=[], command=None)
    typ = t.get("type")
    if typ in (2, 3):
        spec["unsupported"] = "stack com vários serviços (Compose/Swarm): previsto para a próxima fase"
    elif typ != 1:
        spec["unsupported"] = f"tipo de template {typ!r} desconhecido"
    elif t.get("platform") == "windows":
        spec["unsupported"] = "template para Windows"
    elif t.get("privileged"):
        spec["unsupported"] = "pede modo privilegiado (acesso total à máquina)"
    elif str(t.get("network") or "").lower() not in ("", "bridge", "default"):
        spec["unsupported"] = f"usa a rede '{t.get('network')}' (host ou personalizada)"
    try:
        if not spec["unsupported"]:
            for e in t.get("env") or []:
                if not isinstance(e, dict) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", str(e.get("name", ""))):
                    continue
                d = e.get("default", e.get("value"))
                spec["env"].append(dict(name=e["name"], label=str(e.get("label") or e["name"])[:80], default="" if d is None else str(d), preset=bool(e.get("preset")),
                                        secret=bool(SECRET_NAME.search(e["name"]))))
            spec["ports"] = _port_list(t.get("ports"))
            for v in t.get("volumes") or []:
                if not isinstance(v, dict) or not v.get("container"):
                    continue
                bind = str(v.get("bind") or "")
                r = _volume_check(bind, v["container"], spec, v.get("readonly"))
                if r:
                    spec["volumes"].append(r)
            spec["command"] = shell_words(t.get("command"))
            if t.get("interactive") or t.get("hostname") or t.get("labels"):
                pass
    except CatalogError as e:
        spec["unsupported"] = str(e)
    return finish(spec)


def _subst_default(s):
    return s


def normalize_compose(doc, folder=""):
    """Um docker-compose no estilo CasaOS/ZimaOS (com `x-casaos`) → especificação segura."""
    if not isinstance(doc, dict) or not isinstance(doc.get("services"), dict) or not doc["services"]:
        return None
    xc = doc.get("x-casaos") if isinstance(doc.get("x-casaos"), dict) else {}
    svcs = doc["services"]
    main = str(xc.get("main") or next(iter(svcs)))
    svc = svcs.get(main) if isinstance(svcs.get(main), dict) else next(iter(svcs.values()))
    sx = svc.get("x-casaos") if isinstance(svc.get("x-casaos"), dict) else {}
    title = pick_lang(xc.get("title")) or str(doc.get("name") or folder or main)
    desc = pick_lang(xc.get("tagline")) or pick_lang(xc.get("description"))
    spec = dict(title=title.strip(), description=desc.strip()[:600], category=str(xc.get("category") or "")[:60], logo=str(xc.get("icon") or "")[:300], image=str(svc.get("image") or "").strip(),
                warnings=[], unsupported="", env=[], ports=[], volumes=[], command=None)
    if len(svcs) > 1:
        spec["unsupported"] = f"stack com {len(svcs)} serviços: previsto para a próxima fase"
        return finish(spec)
    try:
        for key in ("privileged",):
            if svc.get(key):
                raise CatalogError("pede modo privilegiado (acesso total à máquina)")
        if svc.get("cap_add"):
            raise CatalogError("pede capacidades extras do kernel (" + ", ".join(map(str, svc["cap_add"]))[:60] + ")")
        if svc.get("devices"):
            raise CatalogError("pede acesso a dispositivos do host (devices)")
        nm = str(svc.get("network_mode") or "").lower()
        if nm and nm not in ("bridge", "default"):
            raise CatalogError(f"usa network_mode: {nm} (rede do host ou de outro container)")
        for key in ("pid", "ipc", "userns_mode", "uts", "cgroup"):
            if str(svc.get(key) or "") == "host":
                raise CatalogError(f"usa {key}: host")
        so = " ".join(str(x) for x in (svc.get("security_opt") or []))
        if "unconfined" in so:
            raise CatalogError("desliga a proteção do kernel (security_opt unconfined)")
        if svc.get("runtime") or svc.get("gpus") or ((svc.get("deploy") or {}).get("resources") or {}).get("reservations", {}).get("devices"):
            raise CatalogError("pede GPU/runtime especial")
        if svc.get("entrypoint"):
            raise CatalogError("usa entrypoint personalizado")
        if svc.get("build"):
            raise CatalogError("é construído a partir de código (build), não de uma imagem pronta")
        if svc.get("sysctls"):
            spec["warnings"].append("pede ajustes de sysctl; foram ignorados.")
        envs = svc.get("environment") or {}
        if isinstance(envs, list):
            envs = {str(x).split("=", 1)[0]: (str(x).split("=", 1)[1] if "=" in str(x) else "") for x in envs}
        desc_by = {e.get("container"): pick_lang(e.get("description")) for e in (sx.get("envs") or []) if isinstance(e, dict)}
        for k, v in envs.items():
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", str(k)):
                continue
            spec["env"].append(dict(name=str(k), label=(desc_by.get(k) or str(k))[:120], default="" if v is None else str(v), preset=False, secret=bool(SECRET_NAME.search(str(k)))))
        spec["ports"] = _port_list(svc.get("ports"))
        for v in svc.get("volumes") or []:
            if isinstance(v, str):
                parts = v.split(":")
                src, dst, ro = (parts[0], parts[1], "ro" in parts[2:]) if len(parts) >= 2 else ("", parts[0], False)
            elif isinstance(v, dict):
                if str(v.get("type") or "") == "tmpfs":
                    continue
                src, dst, ro = v.get("source", ""), v.get("target", ""), bool(v.get("read_only"))
            else:
                continue
            r = _volume_check(src, dst, spec, ro)
            if r:
                spec["volumes"].append(r)
        spec["command"] = shell_words(svc.get("command"))
    except CatalogError as e:
        spec["unsupported"] = str(e)
    return finish(spec)


def parse_portainer(data, limit=MAX_ITEMS):
    if isinstance(data, dict):
        data = data.get("templates")
    if not isinstance(data, list):
        raise CatalogError("o JSON não parece um catálogo do Portainer (falta a lista 'templates')")
    items, used = [], set()
    for t in data[:limit]:
        if not isinstance(t, dict):
            continue
        spec = normalize_portainer(t, "portainer")
        if not spec["title"]:
            continue
        key = slug(spec["title"])
        n = 2
        base = key
        while key in used:
            key, n = f"{base}-{n}", n + 1
        used.add(key)
        items.append((key, spec))
    return items


def parse_casaos_zip(fileobj, limit=MAX_ITEMS):
    try:
        z = zipfile.ZipFile(fileobj)
    except zipfile.BadZipFile:
        raise CatalogError("o arquivo não é um zip válido") from None
    names = z.namelist()
    if len(names) > MAX_ZIP_FILES:
        raise CatalogError("zip com arquivos demais")
    items, used = [], set()
    for info in z.infolist():
        parts = info.filename.split("/")
        if not (len(parts) >= 3 and parts[-1] == "docker-compose.yml" and "Apps" in parts[:-2]) or info.is_dir():
            continue
        if info.file_size > MAX_COMPOSE:
            continue
        folder = parts[-2]
        try:
            doc = miniyaml.load(z.read(info).decode("utf-8", "replace"))
            spec = normalize_compose(doc, folder)
        except (miniyaml.YamlError, UnicodeError, RecursionError) as e:
            spec = dict(title=folder, description="", category="", logo="", image="", warnings=[], unsupported=f"não consegui ler o compose: {str(e)[:100]}", env=[], ports=[], volumes=[], command=None)
            spec = finish(spec)
        if not spec:
            continue
        key = slug(folder)
        while key in used:
            key += "-2"
        used.add(key)
        items.append((key, spec))
        if len(items) >= limit:
            break
    if not items:
        raise CatalogError("nenhum app encontrado (esperado: Apps/<Nome>/docker-compose.yml, formato das lojas do CasaOS)")
    return items


def builtin_specs():
    out = []
    for b in BUILTIN:
        spec = dict(title=b["title"], description=b["description"], category="database", logo="", image=b["image"], warnings=[], unsupported="",
                    env=[dict(e, label=e.get("label", e["name"]), default=e.get("default", ""), preset=False, secret=bool(e.get("secret"))) for e in b["env"]],
                    ports=[dict(container=p, proto="tcp") for p in b["ports"]], volumes=[dict(container=v, readonly=False, shared=False) for v in b["volumes"]], command=b.get("command"), is_db=True)
        out.append((b["key"], finish(spec)))
    return out


# ------------------------------------------------------------------ painel
class CatalogMixin:
    DEFAULT_SOURCES = [
        ("portainer-oficial", "portainer", "https://raw.githubusercontent.com/portainer/templates/v3/templates.json"),
        ("casaos-oficial", "casaos", "https://github.com/IceWhaleTech/CasaOS-AppStore/archive/refs/heads/main.zip"),
    ]

    def _catalog_init(self):
        if not self.db.one("SELECT 1 FROM catalog_sources WHERE builtin=1"):
            sid = self.db.x("INSERT INTO catalog_sources(name,kind,url,enabled,builtin,created_at) VALUES(?,?,?,?,?,?)", ("embutido", "builtin", "", 1, 1, time.time()))
            self._catalog_store(sid, builtin_specs())
            for name, kind, url in self.DEFAULT_SOURCES:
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
                items = parse_casaos_zip(buf) if r["kind"] == "casaos" else parse_portainer(json.loads(buf.read().decode("utf-8", "replace")))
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
        return dict(id=r["id"], key=r["key"], source=r["source"], **{k: spec.get(k) for k in ("title", "description", "category", "logo", "image", "env", "ports", "volumes", "command", "warnings", "unsupported", "engine", "is_db")})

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
                val = _secrets.token_urlsafe(18)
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
        if self.db.one("SELECT 1 FROM services WHERE name=?", (name,)) or self.db.one("SELECT 1 FROM databases WHERE name=?", (name,)):
            raise self.Error("já existe um banco/serviço com esse nome", 409)
        self.image_policy_gate(item["image"])
        storage_id = d.get("storage_id") or None
        if item["volumes"] and not storage_id:
            raise self.Error("escolha o local de armazenamento (disco) onde os dados ficarão")
        overrides = {str(k): str(v) for k, v in (d.get("env") or {}).items() if v is not None and str(v) != ""}
        # bancos que o painel já domina (Postgres/MySQL/Redis oficiais): instala pelo caminho integrado (backup, URL, vínculo)
        if item["engine"]:
            vol = item["volumes"][0]["container"] if item["volumes"] else None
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
