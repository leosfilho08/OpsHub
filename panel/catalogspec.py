"""Lojas de aplicações: baixa a lista com proteção contra SSRF e normaliza os formatos do Portainer e do CasaOS, recusando o que não é seguro."""
import ipaddress
import re
import shlex
import socket
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from . import miniyaml

MAX_JSON, MAX_ZIP, MAX_COMPOSE, MAX_ITEMS, MAX_ZIP_FILES = 8 << 20, 400 << 20, 2 << 20, 4000, 30000
IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,120}(:[A-Za-z0-9._-]{1,80})?(@sha256:[a-f0-9]{64})?$")
SECRET_NAME = re.compile(r"(PASS(WORD)?|PWD|SECRET|TOKEN|API_?KEY|APP_?KEY|ENCRYPTION_?KEY|SALT|PRIVATE_?KEY|ACCESS_?KEY|AUTH_?KEY|MASTER_?KEY)", re.I)
DB_IMAGE = re.compile(r"(^|/)(postgres|postgis|mysql|mariadb|mongo|mongodb|redis|valkey|keydb|memcached|influxdb|clickhouse|cockroach|couchdb|cassandra|mssql|sql-server|elasticsearch|opensearch|"
                      r"questdb|timescaledb|neo4j|arangodb|surrealdb|dragonfly|rethinkdb|cratedb|crate|mongo-express)([:/@-]|$)", re.I)
INTEGRATED = {k: k for k in ("postgres", "mysql", "mariadb", "mongo", "redis")}      # imagens oficiais que o painel já sabe fazer backup, URL e vínculo
SYSTEM_SRC = ("/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var/run", "/var/lib/docker", "/var/lib")
IGNORED_SRC = {"/etc/localtime", "/etc/timezone", "/etc/hosts", "/etc/resolv.conf", "/etc/machine-id", "/etc/passwd", "/etc/group"}
DOCKER_CAPS = {"NET_BIND_SERVICE", "CHOWN", "SETUID", "SETGID", "FOWNER", "FSETID", "DAC_OVERRIDE", "KILL", "SETPCAP", "SETFCAP", "AUDIT_WRITE", "SYS_CHROOT", "MKNOD"}     # as que o Docker já dá por padrão
WEAK = {"", "casaos", "password", "senha", "changeme", "change-me", "admin", "root", "postgres", "mysql", "mariadb", "secret", "123456", "12345678", "test", "user", "dbpass"}
BUILTIN: list[dict[str, Any]] = [
    dict(key="postgres", logo="/img/catalog/postgresql.svg", title="PostgreSQL", description="Banco relacional. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações.", image="postgres:16-alpine", engine="postgres",
         ports=[5432], volumes=["/var/lib/postgresql/data"], env=[]),
    dict(key="mysql", logo="/img/catalog/mysql.svg", title="MySQL", description="Banco relacional. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações.", image="mysql:8.4", engine="mysql",
         ports=[3306], volumes=["/var/lib/mysql"], env=[]),
    dict(key="redis", logo="/img/catalog/redis.svg", title="Redis", description="Cache e filas em memória (com senha). Integrado ao painel.", image="redis:7-alpine", engine="redis", ports=[6379], volumes=["/data"], env=[]),
    dict(key="mariadb", logo="/img/catalog/mariadb.svg", title="MariaDB", description="Compatível com MySQL. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações.", image="mariadb:11", engine="mariadb",
         ports=[3306], volumes=["/var/lib/mysql"], env=[]),
    dict(key="mongo", logo="/img/catalog/mongodb.svg", title="MongoDB", description="Banco de documentos. Integrado ao painel: backup agendado, URL de conexão e vínculo com aplicações. Em um processador sem AVX, o painel instala a versão 4.4.", image="mongo:7", engine="mongo",
         ports=[27017], volumes=["/data/db"], env=[]),
    dict(key="valkey", logo="/img/catalog/valkey.svg", title="Valkey", description="Cache/filas compatível com Redis, com senha. Serviço genérico.", image="valkey/valkey:8-alpine", ports=[6379], volumes=["/data"],
         env=[dict(name="VALKEY_PASSWORD", label="Senha", secret=True)], command=["sh", "-c", 'exec valkey-server --requirepass "$VALKEY_PASSWORD" --save 300 1 --appendonly no']),
    dict(key="memcached", logo="/img/catalog/memcached.svg", title="Memcached", description="Cache em memória (sem persistência e sem senha: use só pela rede interna).", image="memcached:1.6-alpine", ports=[11211], volumes=[], env=[]),
    dict(key="semaphore", logo="/img/catalog/semaphore.svg", title="Semaphore UI", category="automation", is_db=False, image="semaphoreui/semaphore:v2.18.27",
         description="Interface web para Ansible, Terraform e scripts, com usuários e segredos próprios. Opcional: o Ansible da Opsteira já tem repositórios, modelos, agenda e sequências.",
         ports=[3000], volumes=["/var/lib/semaphore", "/etc/semaphore"],
         env=[dict(name="SEMAPHORE_ADMIN", label="Usuário administrador", default="admin"), dict(name="SEMAPHORE_ADMIN_PASSWORD", label="Senha do administrador", secret=True),
              dict(name="SEMAPHORE_ADMIN_NAME", label="Nome do administrador", default="Administrador"), dict(name="SEMAPHORE_ADMIN_EMAIL", label="E-mail do administrador", default="admin@localhost"),
              dict(name="SEMAPHORE_DB_DIALECT", label="Banco de dados", default="sqlite")]),
]


class CatalogError(ValueError):
    pass


# ------------------------------------------------------------------ rede (com proteção contra SSRF)
def _check_host(host, allow_private) -> None:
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
    def __init__(self, allow_private) -> None:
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
    req = urllib.request.Request(url, headers={"User-Agent": "Opsteira/1.0"})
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
def slug(s) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:60] or "item"


def plain(s) -> str:
    """Texto da loja sem Markdown nem HTML: o painel mostra tudo como texto puro."""
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", str(s or ""))
    s = re.sub(r"</?[a-zA-Z][^>]*>", "", s)
    s = re.sub(r"(\*\*|__|`)(.+?)\1", r"\2", s)
    return re.sub(r"\s+", " ", re.sub(r"^\s*(#+|[-*>])\s+", "", s, flags=re.M)).strip()


def pick_lang(v) -> str:
    if isinstance(v, dict):
        for k in ("pt_BR", "pt_br", "pt_PT", "pt_pt", "en_US", "en_us", "en_GB", "en_gb"):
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


def _port_list(raw) -> list[Any]:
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


def split_volume(v):
    """'origem:destino:opções' → (origem, destino, só leitura)."""
    parts = str(v).split(":")
    return (parts[0], parts[1], "ro" in ",".join(parts[2:]).split(",")) if len(parts) >= 2 else ("", parts[0], False)


def service_risks(svc, prefix="") -> None:
    """Levanta CatalogError se um serviço de compose pede poder sobre o servidor."""
    def no(msg):
        raise CatalogError(prefix + msg)
    if svc.get("privileged"):
        no("pede modo privilegiado (acesso total à máquina)")
    caps = [str(c) for c in svc.get("cap_add") or [] if str(c).upper().removeprefix("CAP_") not in DOCKER_CAPS]
    if caps:
        no("pede capacidades extras do kernel (" + ", ".join(caps)[:60] + ")")
    if svc.get("devices"):
        no("pede acesso a dispositivos do host (devices)")
    nm = str(svc.get("network_mode") or "").lower()
    if nm and nm not in ("bridge", "default") and not (prefix and nm.startswith("service:")):
        no(f"usa network_mode: {nm} (rede do host ou de outro container)")
    for key in ("pid", "ipc", "userns_mode", "uts", "cgroup"):
        if str(svc.get(key) or "") == "host":
            no(f"usa {key}: host")
    if "unconfined" in " ".join(str(x) for x in (svc.get("security_opt") or [])):
        no("desliga a proteção do kernel (security_opt unconfined)")
    if svc.get("runtime") or svc.get("gpus") or ((svc.get("deploy") or {}).get("resources") or {}).get("reservations", {}).get("devices"):
        no("pede GPU/runtime especial")
    if svc.get("build"):
        no("é construído a partir de código (build), não de uma imagem pronta")


def volume_check(src, dst, spec, readonly=False) -> dict[str, Any] | None:
    """Decide o que fazer com uma pasta pedida: ('keep', ...) vira pasta de dados no disco escolhido; ('skip') é ignorada; levanta se perigosa."""
    dst, _, opts = str(dst).partition(":")
    readonly = readonly or "ro" in opts.split(",")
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
        spec["warnings"].append(f"{dst}: a loja usaria a pasta compartilhada {s}; aqui ela começa vazia, só deste aplicativo.")
    return {"container": dst, "readonly": bool(readonly), "shared": bool(s.startswith("/DATA/") and not re.search(r"AppData|\$AppID|\$\{AppID\}", s))}


def portainer_stack(t, spec, get):
    """O item aponta para um compose em um repositório do GitHub: `get(url)` devolve o texto (ou None)."""
    from .catalogstack import convert
    repo = t.get("repository") if isinstance(t.get("repository"), dict) else {}
    m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(\.git)?/?$", str(repo.get("url") or ""))
    path = str(repo.get("stackfile") or "").lstrip("/")
    if not m or not re.match(r"^[\w. @+/-]{1,300}$", path) or ".." in path.split("/"):
        spec["unsupported"] = "o compose não está em um repositório público do GitHub"
        return finish(spec)
    base = f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/HEAD/"
    body = get(base + urllib.parse.quote(path)) if get else None
    if body is None:
        spec["unsupported"] = "o compose deste item não existe mais no repositório de origem"
        return finish(spec)
    values = {}
    for e in t.get("env") or []:
        if isinstance(e, dict) and e.get("name"):
            d = e.get("default", e.get("value"))
            values[str(e["name"])] = "" if d is None else str(d)
    try:
        doc = miniyaml.load(body)
    except (miniyaml.YamlError, RecursionError) as e:
        spec["unsupported"] = f"não consegui ler o compose: {str(e)[:100]}"
        return finish(spec)
    if not isinstance(doc, dict):
        doc = {}
    folder = path.rpartition("/")[0]
    convert(doc, spec, values=values, fetch_file=lambda rel: get(base + urllib.parse.quote(f"{folder}/{rel}".lstrip("/"))))
    labels = {str(e.get("name")): str(e.get("label") or "") for e in t.get("env") or [] if isinstance(e, dict)}
    for var in spec["env"]:
        var["label"] = (labels.get(var["name"]) or var["label"])[:120]
    return finish(spec)


def normalize_portainer(t, get=None):
    title = str(t.get("title") or t.get("name") or "").strip()
    spec: dict[str, Any] = dict(title=title, description=str(t.get("description") or "")[:600], category=", ".join(str(c) for c in (t.get("categories") or []))[:120], logo=str(t.get("logo") or "")[:300],
                image=str(t.get("image") or "").strip(), warnings=[], unsupported="", env=[], ports=[], volumes=[], command=None)
    typ = t.get("type")
    if typ in (2, 3) and t.get("platform") != "windows":
        return portainer_stack(t, spec, get)
    if typ != 1:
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
                r = volume_check(bind, v["container"], spec, v.get("readonly"))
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
    xc: dict[str, Any] = doc["x-casaos"] if isinstance(doc.get("x-casaos"), dict) else {}
    svcs = doc["services"]
    main = str(xc.get("main") or next(iter(svcs)))
    svc = svcs.get(main) if isinstance(svcs.get(main), dict) else next(iter(svcs.values()))
    sx = svc.get("x-casaos") if isinstance(svc.get("x-casaos"), dict) else {}
    title = pick_lang(xc.get("title")) or str(doc.get("name") or folder or main)
    desc = pick_lang(xc.get("tagline")) or pick_lang(xc.get("description"))
    spec: dict[str, Any] = dict(title=title.strip(), description=desc.strip()[:600], category=str(xc.get("category") or "")[:60], logo=str(xc.get("icon") or "")[:300], image=str(svc.get("image") or "").strip(),
                warnings=[], unsupported="", env=[], ports=[], volumes=[], command=None)
    if len(svcs) > 1 or svc.get("entrypoint"):
        from .catalogstack import convert
        return finish(convert(doc, spec, main=str(xc.get("main") or ""), port=xc.get("port_map")))
    try:
        service_risks(svc)
        if svc.get("sysctls"):
            spec["warnings"].append("pede ajustes de sysctl; foram ignorados.")
        envs = svc.get("environment") or {}
        if isinstance(envs, list):
            envs = {str(x).split("=", 1)[0]: (str(x).split("=", 1)[1] if "=" in str(x) else "") for x in envs}
        desc_by = {e.get("container"): pick_lang(e.get("description")) for e in (sx.get("envs") or []) if isinstance(e, dict)}
        for k, v in envs.items():
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", str(k)):
                continue
            spec["env"].append(dict(name=str(k), label=(desc_by.get(k) or str(k))[:120], default="" if v is None else str(v).lower() if isinstance(v, bool) else str(v), preset=False, secret=bool(SECRET_NAME.search(str(k)))))
        spec["ports"] = _port_list(svc.get("ports"))
        for v in svc.get("volumes") or []:
            if isinstance(v, str):
                src, dst, ro = split_volume(v)
            elif isinstance(v, dict):
                if str(v.get("type") or "") == "tmpfs":
                    continue
                src, dst, ro = v.get("source", ""), v.get("target", ""), bool(v.get("read_only"))
            else:
                continue
            r = volume_check(src, dst, spec, ro)
            if r:
                spec["volumes"].append(r)
        spec["command"] = shell_words(svc.get("command"))
    except CatalogError as e:
        spec["unsupported"] = str(e)
    return finish(spec)


def prefetch(templates, allow_private=False):
    """Baixa em paralelo os composes dos itens com vários serviços. Devolve get(url) → texto ou None, com memória."""
    cache = {}

    def get(url):
        if url not in cache:
            try:
                with fetch(url, 256 << 10, allow_private, timeout=20) as f:
                    cache[url] = f.read().decode("utf-8")
            except (CatalogError, UnicodeError, OSError):
                cache[url] = None
        return cache[url]
    urls = set()
    for t in templates:
        if isinstance(t, dict) and t.get("type") in (2, 3):
            portainer_stack(t, dict(warnings=[], title="", env=[]), lambda u: urls.add(u))
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(get, urls))
    return get


def parse_portainer(data, limit=MAX_ITEMS, get=None) -> list[Any]:
    if isinstance(data, dict):
        data = data.get("templates")
    if not isinstance(data, list):
        raise CatalogError("o JSON não parece um catálogo do Portainer (falta a lista 'templates')")
    items, used = [], set()
    for t in data[:limit]:
        if not isinstance(t, dict):
            continue
        spec = normalize_portainer(t, get)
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


def parse_casaos_zip(fileobj, limit=MAX_ITEMS) -> list[Any]:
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


def builtin_specs() -> list[Any]:
    out = []
    for b in BUILTIN:
        spec = dict(title=b["title"], description=b["description"], category=b.get("category", "database"), logo=b["logo"], image=b["image"], warnings=[], unsupported="",
                    env=[dict(e, label=e.get("label", e["name"]), default=e.get("default", ""), preset=False, secret=bool(e.get("secret"))) for e in b["env"]],
                    ports=[dict(container=p, proto="tcp") for p in b["ports"]], volumes=[dict(container=v, readonly=False, shared=False) for v in b["volumes"]], command=b.get("command"), is_db=b.get("is_db", True))
        out.append((b["key"], finish(spec)))
    return out
