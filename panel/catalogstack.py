"""Aplicativos de loja com mais de um serviço (ex.: site + banco + cache).

O compose da loja nunca é executado: daqui sai um compose novo, só com o que é seguro, e quem o sobe é o mesmo caminho das aplicações
Docker Compose do painel (rede isolada, versões, rollback e as regras de compose.py conferidas outra vez). Senhas escritas no arquivo da
loja viram variáveis; pastas do servidor viram volumes; arquivos de configuração só entram quando vêm do mesmo repositório.
"""
import json
import posixpath
import re
import time
from typing import Any

from . import compose, gitops
from .area import Area
from .catalogspec import CatalogError, IMAGE_REF, SECRET_NAME, service_risks, slug, split_volume, volume_check, WEAK

COMMON = {"admin", "root", "postgres", "mysql", "mariadb", "redis", "test", "user"}      # palavras que também são nomes de usuário, banco ou programa
KNOWN = {"AppID": "$AppID", "PUID": "$PUID", "PGID": "$PGID", "TZ": "$TZ"}               # o instalador preenche
VAR = re.compile(r"\$(?:(\$)|\{([A-Za-z_]\w*)(?:(:?[-?+])((?:[^{}]|\$\{[^{}]*\})*))?\}|([A-Za-z_]\w*))")
FILE = re.compile(r"\.(conf|cnf|ya?ml|json|toml|ini|env|sh|sql|js|py|xml|cfg|txt|crt|pem|key|htpasswd|php|lua|template|tmpl|properties|rules|config)$|/(Caddyfile|Corefile|Dockerfile)$", re.I)
FLAG = re.compile(r"^(|yes|no|true|false|on|off|none|null|\d{1,5}|/.*)$", re.I)
COPY = ("command", "entrypoint", "working_dir", "user", "stop_signal", "stop_grace_period", "init", "read_only", "shm_size", "ulimits", "healthcheck", "stdin_open", "tty", "cap_drop",
        "platform", "extra_hosts", "tmpfs", "mem_limit", "cpus", "pids_limit", "restart")
LOCAL = re.compile(r"(?<![\w.@-])(?:localhost|127\.0\.0\.1|0\.0\.0\.0):(\d{2,5})(?!\d)")      # endereço que só vale no computador de quem abriu a página
INSIDE = re.compile(r"INTERNAL|LISTEN|BIND|HEALTH|PROBE", re.I)                             # variáveis em que "localhost" é o próprio container mesmo
SCREEN, BEHIND = re.compile(r"web|client|front|ui$|dashboard", re.I), re.compile(r"api|server|back|worker", re.I)
PASSWORD = re.compile(r"(PASS|PASSWD|PASSWORD|PWD)(_\d+)?$", re.I)


# ------------------------------------------------------------------ texto e variáveis
def text(v) -> str:
    return "" if v is None else str(v).lower() if isinstance(v, bool) else str(v)


def walk(v, fn):
    """Aplica `fn` a todos os textos de uma estrutura."""
    if isinstance(v, dict):
        return {k: walk(x, fn) for k, x in v.items()}
    if isinstance(v, list):
        return [walk(x, fn) for x in v]
    return fn(v) if isinstance(v, str) else v


def expand(s, values):
    """Troca as variáveis pelos valores conhecidos (o que ficar sem valor vira vazio)."""
    def one(m):
        if m.group(1):
            return "$$"
        name, op, arg = m.group(2) or m.group(5), m.group(3) or "", m.group(4) or ""
        val = values.get(name, "")
        if op.endswith("-") and not val:
            return expand(arg, values)
        return val
    return VAR.sub(one, text(s))


def variables(tree) -> dict[Any, Any]:
    """{nome: (padrão, obrigatória)} de tudo o que o compose pede de fora."""
    found = {}

    def scan(s):
        for m in VAR.finditer(s):
            name, op, arg = m.group(2) or m.group(5), m.group(3) or "", m.group(4) or ""
            if not name:
                continue
            default = arg if op.endswith("-") else ""
            old = found.get(name, ("", False))
            found[name] = (old[0] or default, old[1] or op.endswith("?"))
            scan(arg)
        return s
    walk(tree, scan)
    return found


def as_map(v) -> dict[Any, Any]:
    if isinstance(v, list):
        return {text(x).split("=", 1)[0]: (text(x).split("=", 1)[1] if "=" in text(x) else "${" + text(x) + "}") for x in v}
    return {str(k): text(x) for k, x in (v or {}).items()}


def dump(v, pad=""):
    """YAML de blocos com valores entre aspas do JSON: é o formato que o painel aceita e não tem como ser lido de outro jeito."""
    out = []
    for k, x in v.items() if isinstance(v, dict) else ((None, x) for x in v):
        head = "- " if k is None else (k if re.match(r"^[A-Za-z_][\w.-]*$", k) else json.dumps(k)) + ":"
        if isinstance(x, (dict, list)) and x:
            out += [pad + head.rstrip()] + dump(x, pad + "  ")
        else:
            out.append(f"{pad}{head}{'' if k is None else ' '}{json.dumps(x, ensure_ascii=False)}")
    return out


# ------------------------------------------------------------------ conversão
class _Stack:
    def __init__(self, doc, spec, *, main="", port=None, values=None, fetch_file=None) -> None:
        self.doc, self.spec, self.main, self.port = doc, spec, main, port
        self.values = dict(values or {})
        self.fetch_file = fetch_file
        self.volumes, self.files = {}, {}

    def var(self, s):
        return expand(s, {**{k: "1000" if k in ("PUID", "PGID") else k for k in KNOWN}, **self.defaults})

    def volume(self, src, svc, dst):
        """Mesma origem, mesmo volume: é assim que dois serviços dividem uma pasta."""
        key = src or f"{svc}:{dst}"
        if key not in self.volumes:
            base = re.sub(r"^(/DATA/AppData/[^/]*/|/DATA/|\.{1,2}/|~/|/)", "", src) or f"{svc}-{dst}"
            name = slug(base)[-28:].strip("-") or "dados"
            n = 2
            while name in self.volumes.values():
                name, n = f"{name[:25].rstrip('-')}-{n}", n + 1
            self.volumes[key] = name
        return self.volumes[key]

    def config_file(self, svc, src, dst) -> str:
        """Arquivo que a loja monta no container: só serve se vier do mesmo repositório."""
        rel = posixpath.normpath(src)
        if self.fetch_file and not rel.startswith(("/", "..", "~")):
            body = self.fetch_file(rel)
            if body is not None:
                self.files[f"files/{rel}"] = body
                return f"./files/{rel}:{dst}:ro"
        raise CatalogError(f"o serviço {svc} precisa do arquivo {src.rsplit('/', 1)[-1]}, que a loja não entrega")

    def mounts(self, name, svc) -> list[Any]:
        out = []
        for v in svc.get("volumes") or []:
            if isinstance(v, dict):
                if v.get("type") == "tmpfs":
                    continue
                src, dst, ro = self.var(v.get("source")), self.var(v.get("target")), bool(v.get("read_only"))
            else:
                src, dst, ro = split_volume(self.var(v))
            r = volume_check(src, dst, self.spec, ro)
            if not r:
                continue
            if src.startswith(("/", ".", "~")) and (FILE.search(src) or FILE.search(r["container"])):
                out.append(self.config_file(name, src, r["container"]))
            else:
                out.append(f"{self.volume(src, name, r['container'])}:{r['container']}" + (":ro" if r["readonly"] else ""))
        return out

    def ports(self, svc) -> list[Any]:
        """[(porta publicada, porta do container, protocolo)]"""
        out = []
        for p in svc.get("ports") or []:
            if isinstance(p, dict):
                pub, target, proto = self.var(p.get("published")), self.var(p.get("target")), str(p.get("protocol") or "tcp")
            else:
                s, _, proto = self.var(p).partition("/")
                parts = s.split(":")
                pub, target, proto = parts[-2] if len(parts) > 1 else "", parts[-1], proto or "tcp"
            target = target.split("-")[0].strip()
            if target.isdigit() and 0 < int(target) < 65536:
                out.append((pub.strip(), int(target), proto))
        return out

    def service(self, name, s, names) -> dict[str, Any]:
        service_risks(s, prefix=f"o serviço {name} ")
        image = self.var(s.get("image"))
        if not IMAGE_REF.match(image):
            raise CatalogError(f"o serviço {name} tem imagem inválida ou ausente ({image[:60]!r})")
        out: dict[str, Any] = {"image": text(s["image"])}
        out.update({k: s[k] for k in COPY if s.get(k) not in (None, "", {})})
        caps = [str(c) for c in s.get("cap_add") or []]      # só as que o Docker já dá: devolvem o que um cap_drop: ALL tirou
        if caps:
            out["cap_add"] = caps
        # número de usuário da máquina do autor da loja (ex.: 1026 de um NAS): num volume novo ele não consegue nem criar os arquivos
        if s.get("volumes") and re.match(r"^\d{4,}(:\d+)?$", self.var(s.get("user"))):
            out.pop("user", None)
        env = as_map(s.get("environment"))
        if env:
            out["environment"] = env
        deps = s.get("depends_on")
        if isinstance(deps, dict):
            deps = {k: {"condition": (v or {}).get("condition") or "service_started"} for k, v in deps.items() if k in names}
        elif deps:
            deps = [str(d) for d in deps if str(d) in names]
        if deps:
            out["depends_on"] = deps
        vols = self.mounts(name, s)
        if vols:
            out["volumes"] = vols
        ports = self.ports(s)
        tcp = sorted({p for _, p, proto in ports if proto == "tcp"} | {int(x) for x in map(str, s.get("expose") or []) if x.isdigit()})
        if tcp:
            out["ports"] = [str(p) for p in tcp]
        nm = str(s.get("network_mode") or "")
        if nm.startswith("service:"):
            if nm[8:] not in names:
                raise CatalogError(f"o serviço {name} usa a rede de um serviço que não existe")
            out["network_mode"] = nm
        else:
            # muitas lojas chamam o outro serviço pelo nome do container ou pelo hostname
            alias = sorted({self.var(s.get(k)).lower() for k in ("container_name", "hostname")} - {"", name})
            alias = [a for a in alias if re.match(r"^[a-z0-9][a-z0-9._-]{0,62}$", a) and a not in names]
            if alias:
                out["networks"] = {"default": {"aliases": alias}}
        return out

    def pick(self, services, raw):
        """O serviço que recebe as visitas e a porta dele."""
        web = {n: [p for _, p, proto in self.ports(raw[n]) if proto == "tcp" and p not in compose.DB_PORTS] for n in services}
        main = self.main if self.main in services else ""
        if self.port:
            hit = [(n, p) for n in ([main] if main else services) for pub, p, _ in self.ports(raw[n]) if pub == str(self.port)]
            if hit:
                return hit[0]
        if main and not web[main]:
            exposed = [int(p) for p in services[main].get("ports", []) if int(p) not in compose.DB_PORTS]
            if exposed:
                return main, exposed[0]
            main = ""
        cands = [main] if main else [n for n in services if web[n]]
        if not cands:
            raise CatalogError("nenhum serviço abre uma porta para visitas; o painel não teria o que mostrar")
        # sem indicação da loja: o serviço de que ninguém depende costuma ser a tela
        needed = {d for s in services.values() for d in s.get("depends_on") or []}
        free = [n for n in cands if n not in needed] or cands
        first = next((n for n in free if SCREEN.search(n) and not BEHIND.search(n)), free[0]) if BEHIND.search(free[0]) else free[0]
        prefer = [p for p in web[first] if p in (80, 8080, 3000, 8000, 5000)]
        return first, (prefer or web[first])[0]

    def secrets(self, services) -> dict[Any, Any]:
        """Senhas escritas no arquivo da loja são públicas: viram variáveis (as fracas são trocadas por uma forte na instalação)."""
        blob = json.dumps([[s.get(k) for k in ("command", "entrypoint", "healthcheck")] for s in services.values()], ensure_ascii=False)
        plain = COMMON | {v for s in services.values() for k, v in (s.get("environment") or {}).items() if not SECRET_NAME.search(k)}     # também é nome de usuário, banco ou programa
        made, kept = {}, set()
        for name, s in services.items():
            for k, v in list((s.get("environment") or {}).items()):
                if not SECRET_NAME.search(k) or "$" in v or FLAG.match(v):
                    continue
                if v in plain and re.search(rf"(?<![\w-]){re.escape(v)}(?![\w-])", blob):
                    kept.add(k)
                    continue
                if v not in made:
                    n, base, i = re.sub(r"\W", "_", k).upper(), "", 2
                    base = n
                    while n in self.defaults or n in [x for x in made.values()] or n in KNOWN:
                        n, i = f"{base}_{i}", i + 1
                    made[v] = n
                s["environment"][k] = "${" + made[v] + "}"
        for value, var in made.items():
            word = re.compile(rf"(?<![\w-]){re.escape(value)}(?![\w-])")
            for s in services.values():
                if s.get("environment"):
                    s["environment"] = {k: re.sub(rf"(://[^:/@\s]*:){re.escape(value)}@", lambda m, var=var: m.group(1) + "${" + var + "}@", v) for k, v in s["environment"].items()}      # type: ignore[misc]
                if value not in plain and len(value) > 5:
                    if s.get("environment"):
                        s["environment"] = {k: word.sub(lambda m, var=var: "${" + var + "}", v) for k, v in s["environment"].items()}      # type: ignore[misc]
                    for k in ("command", "entrypoint", "healthcheck"):
                        if s.get(k):
                            s[k] = walk(s[k], lambda x, word=word, var=var: word.sub(lambda m: "${" + var + "}", x))
        if kept:
            self.spec["warnings"].append("a senha padrão da loja foi mantida em " + ", ".join(sorted(kept)) + "; troque-a depois de instalar.")
        return {var: value for value, var in made.items()}

    def addresses(self, services, raw, main, port) -> tuple[dict[Any, Any], dict[Any, Any]]:
        """Endereços "localhost:porta" escritos no arquivo da loja. Eles são abertos pelo navegador de quem usa, então precisam da porta de verdade.

        Devolve ({porta da loja: [serviço, porta do container]} das que alguém chama, [variáveis criadas]). A instalação troca uma porta pela outra."""
        public = {pub: [n, p] for n, s in raw.items() for pub, p, proto in self.ports(s) if pub.isdigit() and proto == "tcp" and p not in compose.DB_PORTS}
        doors, made = {}, {}
        for s in services.values():
            for k, v in list((s.get("environment") or {}).items()):
                if INSIDE.search(k):
                    continue
                shown = self.var(v)
                hit = [p for p in LOCAL.findall(shown) if p in public]
                doors.update({p: public[p] for p in hit})
                if not hit or "$" in v:
                    continue
                name, n = re.sub(r"\W", "_", k), 2           # escrito no arquivo: vira variável, para a pessoa também poder trocar por um domínio
                while name in self.defaults and self.defaults[name] != v or name in KNOWN or made.get(name, v) != v:
                    name, n = f"{re.sub(chr(92) + 'W', '_', k)}_{n}", n + 1
                made[name] = v
                s["environment"][k] = "${" + name + "}"
        return {p: d for p, d in doors.items() if services[d[0]].get("network_mode") is None}, made

    def run(self) -> tuple[dict[str, Any], list[Any]]:
        raw = {str(k): v for k, v in (self.doc.get("services") or {}).items() if isinstance(v, dict)}
        if not raw:
            raise CatalogError("o compose não tem nenhum serviço")
        if len(raw) > compose.MAX_SERVICES:
            raise CatalogError(f"tem {len(raw)} serviços; o máximo é {compose.MAX_SERVICES}")
        if any(not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$", n) for n in raw):
            raise CatalogError("tem um serviço com nome inválido")
        asked = variables(raw)
        self.defaults = {k: self.values.get(k) or expand(d, self.values) for k, (d, _) in asked.items() if k not in KNOWN}
        services = {n: self.service(n, s, raw) for n, s in raw.items()}
        main, port = self.pick(services, raw)
        if services[main].get("network_mode"):
            raise CatalogError(f"o serviço principal ({main}) usa a rede de outro serviço")
        found = self.secrets(services)
        doors, made = self.addresses(services, raw, main, port)
        extra = sum(1 for n, s in raw.items() for _, p, proto in self.ports(s) if (n, p) != (main, port) and [n, p] not in doors.values() and (proto == "udp" or n == main))
        if extra:
            self.spec["warnings"].append("só a porta da tela fica acessível de fora; as outras portas deste aplicativo valem apenas entre os serviços dele.")
        doc = {"services": services}
        if self.volumes:
            doc["volumes"] = {n: {} for n in sorted(self.volumes.values())}
        used = variables(services)
        env: list[dict[str, Any]] = [dict(name=k, label=k, default=KNOWN[k], preset=True, secret=False) for k in KNOWN if k in used]
        for k, (_, need) in used.items():
            if k in made:
                env.append(dict(name=k, label=k, default=made[k], preset=True, secret=False))
            elif k not in KNOWN:
                val = found.get(k, self.defaults.get(k, ""))
                secret = bool(SECRET_NAME.search(k)) and not (val and FLAG.match(val))
                fresh = secret and (val.lower() in WEAK or k in found and (PASSWORD.search(k) or len(val) < 16))      # senha publicada pela loja: cada instalação ganha a sua
                env.append(dict(name=k, label=k, default="" if fresh else val, preset=False, secret=secret, required=need))
        public = sorted(e["name"] for e in env if e["secret"] and e["default"])
        if public:
            self.spec["warnings"].append("a loja publica um valor padrão para " + ", ".join(public) + "; troque antes de instalar se for uso de verdade.")
        return {"compose": "\n".join(dump(doc)) + "\n", "files": self.files, "main": main, "port": port, "doors": doors,
                "services": [{"name": n, "image": self.var(s["image"])} for n, s in services.items()], "volumes": sorted(self.volumes.values())}, env


def convert(doc, spec, **hints):
    """Preenche `spec` (o item do catálogo) com a versão segura do compose, ou com o motivo da recusa."""
    try:
        spec["stack"], spec["env"] = _Stack(doc, spec, **hints).run()
        main = next(s for s in spec["stack"]["services"] if s["name"] == spec["stack"]["main"])
        spec["image"], spec["ports"] = main["image"], [{"container": spec["stack"]["port"], "proto": "tcp"}]
        spec["volumes"], spec["command"] = [], None
        compose.check_source(spec["stack"]["compose"])
    except (CatalogError, compose.ComposeError) as e:
        spec.pop("stack", None)
        spec["unsupported"] = str(e)
    except (AttributeError, TypeError, ValueError) as e:
        spec.pop("stack", None)
        spec["unsupported"] = f"compose fora do padrão ({type(e).__name__})"
    return spec


# ------------------------------------------------------------------ instalação
class CatalogStackMixin(Area):
    def stack_check(self, item, name, env, discard):
        """O que impede a instalação e dá para saber antes de baixar as imagens. Devolve os volumes de uma instalação anterior."""
        for svc in item["stack"]["services"]:
            self.p.security.image_policy_gate(svc["image"])
        lacking = [e["name"] for e in item["env"] if e.get("required") and not env.get(e["name"])]
        if lacking:
            raise self.Error("preencha: " + ", ".join(lacking))
        if self.db.one("SELECT 1 FROM apps WHERE slug=?", (name,)):
            raise self.Error("já existe uma aplicação com esse nome", 409)
        old = self.engine.volumes_with(f"tb-vol-{name}-")
        if old and not discard:
            raise self.Error("já existem dados guardados de uma instalação anterior com esse nome, e as senhas novas não abririam o banco antigo; use outro nome ou marque a opção de apagar os dados antigos", 409)
        return old

    def stack_addresses(self, aid, stack, env) -> dict[Any, Any]:
        """O endereço que a loja sugere vira o de verdade. A tela que chama outro serviço do aplicativo ganha uma porta para ele."""
        host, extra, real = self.p.apps.get_app(aid)["host_port"], [], {}
        for pub, (service, port) in (stack.get("doors") or {}).items():
            if (service, port) == (stack["main"], stack["port"]):
                real[pub] = host
                continue
            old = next((d for d in extra if (d["service"], d["port"]) == (service, port)), None)
            if not old:
                with self.p._mu:
                    old = {"service": service, "port": port, "host_port": self.p.apps.free_port("apps")}
                    extra.append(old)
                    self.db.x("UPDATE apps SET doors=? WHERE id=?", (json.dumps(extra), aid))
            real[pub] = old["host_port"]

        def one(name, v):
            if not INSIDE.search(name):
                v, n = LOCAL.subn(lambda m: f"localhost:{real[m[1]]}" if m[1] in real else m[0], v)
                if not n or not any(str(p) in v for p in real.values()):
                    v = re.sub(r"^(https?://)(localhost|127\.0\.0\.1)(:\d+)?(?=/|$)", rf"\g<1>localhost:{host}", v)
            return v
        return {k: one(k, v) for k, v in env.items()}

    def stack_install(self, actor, item, name, env, generated, discard=False) -> dict[str, Any]:
        """Cria uma aplicação Docker Compose com o compose convertido e já publica."""
        stack, old = item["stack"], self.stack_check(item, name, env, discard)
        for v in old:
            self.engine.remove_volume(v)
        repo = self.cfg.data_dir / "managed-repos" / name
        if repo.exists():       # sobrou de uma aplicação já removida: fica guardado, com outro nome
            repo.rename(repo.with_name(f"{name}.{int(time.time())}"))
        gitops.create_repo(repo, {"compose.yaml": stack["compose"], **stack["files"]}, f"{item['title']} ({item['source']})")
        aid = self.p.apps._create_app_managed(actor, {"name": name, "repo_url": str(repo), "kind": "compose", "compose_file": "compose.yaml", "compose_service": stack["main"],
                                               "container_port": stack["port"], "health_path": "/", "memory": "1g", "pipeline_follow": False})
        self.db.x("UPDATE apps SET store_item=? WHERE id=?", (f"{item['source']}/{item['key']}", aid))
        env = self.stack_addresses(aid, stack, env)
        secret = {e["name"] for e in item["env"] if e.get("secret")}
        self.p.apps.set_env(actor, aid, [{"key": k, "value": v, "secret": k in secret} for k, v in env.items() if v != ""])
        self.db.audit(actor["username"], "catalogo.instalado", name, f"{item['source']}/{item['key']} ({len(stack['services'])} serviços)")
        did = self.p.deploys.start_deploy(actor["username"], aid, "manual")
        return {"kind": "app", "id": aid, "deployment": did, "generated": generated, "ports": [], "note": "Acompanhe a instalação na página da aplicação."}
