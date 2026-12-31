"""Docker Compose como tipo de aplicação: regras e transformação, sem falar com o Docker.

O repositório traz o compose dele; quem roda é o painel. Por isso o arquivo nunca é executado como veio: o próprio
`docker compose config` o resolve (variáveis, âncoras, extends) e `build_document` monta, a partir do resultado, um
documento novo só com o que é aceito. Tudo o que daria acesso ao servidor ou a outra aplicação é recusado com o motivo.
"""
import copy
import hashlib
import re
import shutil
from pathlib import Path
from typing import Any

from . import legacy

FILENAMES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
DB_PORTS = {5432, 3306, 6379, 27017, 1433, 5672, 9200, 11211}
MAX_SERVICES = 15

# opções repassadas como vieram: só mexem no próprio container
PASS = {"command", "entrypoint", "working_dir", "user", "tmpfs", "stop_signal", "stop_grace_period", "init", "read_only", "hostname", "domainname", "shm_size", "ulimits",
        "expose", "healthcheck", "stdin_open", "tty", "cap_drop", "platform", "extra_hosts", "dns", "dns_search", "dns_opt", "mem_reservation", "group_add", "cpu_shares"}
# tratadas uma a uma em _service
HANDLED = {"image", "build", "environment", "env_file", "depends_on", "labels", "networks", "volumes", "configs", "secrets", "ports", "mem_limit", "memswap_limit", "cpus", "pids_limit", "deploy",
           "restart", "container_name", "security_opt", "cap_add", "privileged", "network_mode", "ipc", "pid", "scale"}
# sem efeito aqui: descartadas em silêncio
DROP = {"profiles", "pull_policy", "develop", "attach", "logging", "links", "annotations"}
WHY = {"devices": "dá acesso ao hardware do servidor", "sysctls": "muda o kernel do servidor", "cgroup_parent": "foge dos limites de memória e CPU", "cgroup": "foge dos limites de memória e CPU",
       "userns_mode": "desliga o isolamento de usuários", "uts": "divide o nome do servidor com o container", "volumes_from": "monta pastas de outro container", "runtime": "troca o motor de containers",
       "provider": "executa um programa no servidor", "credential_spec": "usa credenciais do servidor", "gpus": "dá acesso ao hardware do servidor"}
CAPS = {"NET_BIND_SERVICE", "CHOWN", "SETUID", "SETGID", "FOWNER", "FSETID", "DAC_OVERRIDE", "KILL", "SETPCAP", "SETFCAP", "AUDIT_WRITE", "SYS_CHROOT", "MKNOD"}     # as que o Docker já dá por padrão
BUILD_OK = {"context", "dockerfile", "args", "target"}
BUILD_DROP = {"tags", "labels", "pull", "no_cache", "shm_size", "cache_from", "cache_to", "platforms", "provenance", "sbom", "isolation"}


class ComposeError(ValueError):
    """Problemas do compose, um por item, na linguagem de quem vai corrigir o arquivo."""

    def __init__(self, problems) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


# ------------------------------------------------------------------ arquivo
def project(slug) -> str:
    return f"tb-{slug}"


def container(slug, service, main) -> str:
    """O serviço principal usa o nome de sempre (tb-<app>): proxy, terminal e métricas funcionam sem saber do compose."""
    return f"tb-{slug}" if service == main else f"tb-{slug}.{service}"


def safe_name(name) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "dados"


def inside(root, path) -> bool:
    """`path` resolvido (inclusive links) fica dentro de `root`?"""
    root, path = Path(root).resolve(), Path(path).resolve()
    return path == root or root in path.parents


def find_file(folder, configured=""):
    folder = Path(folder)
    if configured:
        f = folder / configured
        if not f.is_file():
            raise ComposeError(f"o arquivo {configured} não existe no repositório")
        return f
    for n in FILENAMES:
        if (folder / n).is_file():
            return folder / n
    raise ComposeError("não encontrei o arquivo do Compose (compose.yaml ou docker-compose.yml); confira a pasta e o nome do arquivo em Configuração")


def check_source(text) -> None:
    """Recusa, antes de chamar o Docker, o que faria o Compose ler arquivos fora deste arquivo (include e extends de outro arquivo)."""
    bad = []
    lines = text.splitlines()
    first = next((x for x in lines if x.strip() and not x.lstrip().startswith(("#", "---", "%"))), "")
    top = len(first) - len(first.lstrip())
    if re.match(r"\s*(---\s*)?\{", first) or re.search(r"(?m)^---\s*\{", text):
        raise ComposeError("o compose precisa estar em YAML de blocos (uma opção por linha), não em uma linha só")
    for i, raw in enumerate(lines, 1):
        line = raw.split(" #")[0]
        if re.match(r"\s*#", raw):
            continue
        if re.search(r"""(^|[\s{,])["']?include["']?\s*:""", line) and len(line) - len(line.lstrip()) <= top:
            bad.append(f"linha {i}: include não é aceito; junte tudo em um arquivo só")
        if re.match(r"\s*(\?|\*[\w-]+\s*:)", line) or re.search(r'"[^"]*\\[xuU][0-9a-fA-F]+[^"]*"\s*:', line):
            bad.append(f"linha {i}: chave YAML complexa não é aceita")
        m = re.match(r"""(\s*)(?:.*[\s{,])?["']?extends["']?\s*:(.*)$""", line)
        if m:
            block = [m.group(2)]
            for nxt in lines[i:]:
                if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= len(m.group(1)):
                    break
                block.append(nxt)
            if re.search(r"""["']?file["']?\s*:|<<|\*""", "\n".join(block)):
                bad.append(f"linha {i}: extends de outro arquivo não é aceito; junte tudo em um arquivo só")
    if bad:
        raise ComposeError(bad)


def missing_env_files(doc, root) -> dict[Any, Any]:
    """Confere os env_file de cada serviço. Devolve {serviço: [arquivos que não existem no repositório]} (o .env quase nunca vai para o Git)."""
    bad, out = [], {}
    for name, s in (doc.get("services") or {}).items():
        for e in s.get("env_file") or []:
            p = Path(e["path"] if isinstance(e, dict) else e)
            if not inside(root, p):
                bad.append(f"serviço {name}: env_file fora do repositório ({p.name})")
            elif not p.is_file():
                out.setdefault(name, []).append(p)
        for f in s.get("label_file") or []:
            if not inside(root, Path(f)):
                bad.append(f"serviço {name}: label_file fora do repositório ({Path(f).name})")
    if bad:
        raise ComposeError(bad)
    return out


# ------------------------------------------------------------------ serviço principal
def tcp_ports(s) -> list[int]:
    return [int(p["target"]) for p in s.get("ports") or [] if p.get("protocol", "tcp") == "tcp" and p.get("target")]


def one_shots(services) -> set[Any]:
    """Serviços que rodam uma vez e terminam (migração de banco, por exemplo): alguém espera eles concluírem, ou pedem restart "no"."""
    out = {n for n, s in services.items() if s.get("restart") == "no"}
    for s in services.values():
        for dep, cond in (s.get("depends_on") or {}).items():
            if (cond or {}).get("condition") == "service_completed_successfully":
                out.add(dep)
    return out


def pick_main(services, configured="", port=0):
    """Qual serviço recebe as visitas? O escolhido na tela, o marcado com opshub.main, o único com porta ou o que usa a porta cadastrada."""
    if configured:
        if configured not in services:
            raise ComposeError(f"o serviço principal «{configured}» não existe no compose (existem: {', '.join(services)})")
        return configured
    marked = [n for n, s in services.items() if str(legacy.label(s.get("labels") or {}, "main") or "").lower() == "true"]
    if len(marked) == 1:
        return marked[0]
    if len(services) == 1:
        return next(iter(services))
    ports = {n: tcp_ports(s) for n, s in services.items()}
    same = [n for n, p in ports.items() if port in p]
    if len(same) == 1:
        return same[0]
    web = [n for n, p in ports.items() if any(x not in DB_PORTS for x in p)]
    if len(web) == 1:
        return web[0]
    raise ComposeError(f"não sei qual serviço recebe as visitas: escolha o serviço principal em Configuração (existem: {', '.join(services)})")


# ------------------------------------------------------------------ transformação
class _Builder:
    def __init__(self, doc, **o) -> None:
        self.doc, self.o = doc, o
        self.root = Path(o["root"])
        self.files = Path(o["files_dir"])
        self.slug = o["slug"]
        self.bad, self.notes = [], []
        self.volumes, self.builds, self.pulls, self.mounted = {}, {}, {}, []
        self.secret_env, self.copies = {}, set()

    def block(self, msg) -> None:
        if msg not in self.bad:
            self.bad.append(msg)

    def note(self, msg) -> None:
        if msg not in self.notes:
            self.notes.append(msg)

    def volume(self, key, path) -> str:
        """Todo volume ganha o nome desta aplicação: um compose nunca alcança o volume de outra, e os backups do painel o enxergam."""
        name = safe_name(key)[:30].strip("-")
        self.volumes.setdefault(name, {"name": f"tb-vol-{self.slug}-{name}"})
        if not any(m["name"] == name for m in self.mounted):
            self.mounted.append({"name": name, "path": path})
        return name

    def frozen(self, src) -> str:
        """Cópia da pasta/arquivo do repositório com nome pelo conteúdo: se nada mudou entre dois deploys, o caminho é o mesmo e o serviço nem reinicia."""
        h = hashlib.sha256()
        for f in [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file() or p.is_symlink()):
            h.update(str(f.relative_to(src.parent)).encode() + b"\0")
            h.update(b"link" + str(f.readlink()).encode() if f.is_symlink() else f"{f.stat().st_mode & 0o777:o}".encode() + f.read_bytes())
        dst = self.files / h.hexdigest()[:20] / src.name
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                tmp = dst.with_name(dst.name + ".tmp")
                shutil.rmtree(tmp, ignore_errors=True)
                shutil.copytree(src, tmp, symlinks=True)
                tmp.rename(dst)
            else:
                shutil.copy2(src, dst)
        self.copies.add(dst.parent.name)
        return str(dst)

    # ---- partes de um serviço
    def mounts(self, name, s) -> list[Any]:
        out = []
        for v in s.get("volumes") or []:
            kind, src, dst = v.get("type"), v.get("source"), v.get("target")
            if kind == "tmpfs":
                out.append({"type": "tmpfs", "target": dst, **({"tmpfs": v["tmpfs"]} if v.get("tmpfs") else {})})
            elif kind == "volume":
                out.append({"type": "volume", "source": self.volume(src or f"{name}-{dst}", dst), "target": dst, **({"read_only": True} if v.get("read_only") else {})})
            elif kind == "bind":
                m = self.bind(name, s, Path(src), dst)
                if m:
                    out.append(m)
            else:
                self.block(f"serviço {name}: montagem do tipo {kind} não é aceita")
        return out

    def bind(self, name, s, src, dst) -> dict[str, Any] | None:
        if not inside(self.root, src):
            what = f"{src.name} é um atalho para fora do repositório" if self.root in src.parents else f"a pasta {src} é do servidor, não do repositório"
            self.block(f"serviço {name}: {what}; use um volume (ex.: dados:{dst})")
            return None
        ctx = (s.get("build") or {}).get("context")
        if src.is_dir() and (src.resolve() == self.root.resolve() or (ctx and inside(src, ctx))):
            self.note(f"serviço {name}: a montagem do código em {dst} foi ignorada (é para desenvolvimento; aqui vale o código que está na imagem)")
            return None
        if not src.exists() or (src.is_dir() and all(x.name in (".gitkeep", ".gitignore", ".keep") for x in src.iterdir())):
            key = src.relative_to(self.root) if self.root in src.parents else src.name
            vol = self.volume(key, dst)
            self.note(f"serviço {name}: {src.name} não vem no repositório, então virou o volume «{vol}» (os dados ficam guardados entre publicações)")
            return {"type": "volume", "source": vol, "target": dst}
        self.note(f"serviço {name}: {src.name} do repositório montado em {dst} só para leitura")
        return {"type": "bind", "source": self.frozen(src), "target": dst, "read_only": True}

    def build(self, name, b) -> None:
        extra = set(b) - BUILD_OK - BUILD_DROP
        if extra:
            self.block(f"serviço {name}: opção de build não aceita: {', '.join(sorted(extra))}")
        ctx = Path(b.get("context") or self.root)
        df = ctx / (b.get("dockerfile") or "Dockerfile")
        if not inside(self.root, ctx) or not inside(self.root, df):
            self.block(f"serviço {name}: o build usa uma pasta fora do repositório")
            return
        self.builds[name] = {"context": str(ctx), "dockerfile": str(df), "args": {k: "" if v is None else str(v).replace("$$", "$") for k, v in (b.get("args") or {}).items()}, "target": b.get("target") or ""}

    def limits(self, name, s, main) -> dict[str, Any]:
        lim = ((s.get("deploy") or {}).get("resources") or {}).get("limits") or {}
        out = {"pids_limit": min(int(s.get("pids_limit") or lim.get("pids") or 512), 4096)}
        if main:
            return {**out, "mem_limit": self.o["memory"], "cpus": float(self.o["cpus"])}
        mem, cpus = s.get("mem_limit") or lim.get("memory"), s.get("cpus") or lim.get("cpus")
        if int(mem or 1) <= 0 or float(cpus or 1) <= 0:
            self.block(f"serviço {name}: limite de memória ou CPU inválido")
            return out
        return {**out, "mem_limit": str(mem or self.o["side_memory"]), "cpus": float(cpus or 1)}

    def checks(self, name, s) -> None:
        if s.get("privileged"):
            self.block(f"serviço {name}: privileged não é aceito (dá controle total do servidor)")
        nm = s.get("network_mode")
        if nm and nm != "none" and not str(nm).startswith("service:"):
            self.block(f"serviço {name}: network_mode {nm} não é aceito (sai da rede isolada da aplicação)")
        for k in ("ipc", "pid"):
            if s.get(k) and s[k] not in ("private", "shareable") and not str(s[k]).startswith("service:"):
                self.block(f"serviço {name}: {k}: {s[k]} não é aceito (enxerga processos fora da aplicação)")
        caps = {str(c).upper().removeprefix("CAP_") for c in s.get("cap_add") or []} - CAPS
        if caps:
            self.block(f"serviço {name}: cap_add {', '.join(sorted(caps))} não é aceito (permissão sobre o servidor)")
        sec = [x for x in s.get("security_opt") or [] if not re.match(r"^no-new-privileges([:=]true)?$", str(x))]
        if sec:
            self.block(f"serviço {name}: security_opt {', '.join(map(str, sec))} não é aceito")
        for k in sorted(set(s) - PASS - HANDLED - DROP):
            if s[k] in (None, "", [], {}, False) or k.startswith("x-"):
                continue
            self.block(f"serviço {name}: {k} não é aceito" + (f" ({WHY[k]})" if k in WHY else ""))
        if int(s.get("scale") or (s.get("deploy") or {}).get("replicas") or 1) > 1:
            self.note(f"serviço {name}: roda com 1 réplica (Compose no painel ainda não replica serviços)")

    def service(self, name, s, main, once) -> dict[Any, Any]:
        self.checks(name, s)
        out = {k: copy.deepcopy(s[k]) for k in s if k in PASS and s[k] not in (None, "", [], {})}
        # comando vazio de propósito (entrypoint: []) precisa continuar vazio
        out.update({k: [] for k in ("command", "entrypoint") if s.get(k) == []})
        out["container_name"] = container(self.slug, name, self.o["main"])
        out["labels"] = {**{k: v for k, v in (s.get("labels") or {}).items() if not k.startswith(("com.docker.", f"{legacy.NAME}.", f"{legacy.OLD}."))}, "opshub.app": self.slug, "opshub.service": name}
        env = {k: "" if v is None else str(v) for k, v in (s.get("environment") or {}).items()}
        esc = {k: str(v).replace("$", "$$") for k, v in self.o["env"].items()}
        if name in self.o["env_missing"]:      # pediu um .env que não está no repositório: recebe as variáveis cadastradas no painel
            env = {**esc, **env}
        if main:
            env = {**env, **{k: v for k, v in esc.items() if k != "PORT" or "PORT" not in env}}
        if env:
            out["environment"] = env
        if s.get("depends_on"):
            out["depends_on"] = copy.deepcopy(s["depends_on"])
        nm = s.get("network_mode")
        if nm:
            out["network_mode"] = nm
        elif s.get("networks"):
            out["networks"] = copy.deepcopy(s["networks"])
        for k in ("ipc", "pid"):
            if s.get(k):
                out[k] = s[k]
        if s.get("cap_add"):
            out["cap_add"] = list(s["cap_add"])
        out["security_opt"] = ["no-new-privileges:true"]
        out.update(self.limits(name, s, main))
        vols = self.mounts(name, s)
        if vols:
            out["volumes"] = vols
        for k in ("configs", "secrets"):
            if s.get(k):
                out[k] = copy.deepcopy(s[k])
        out["restart"] = "no" if name in once else (s.get("restart") if str(s.get("restart") or "no") != "no" else "unless-stopped")
        if main:
            out["ports"] = [{"host_ip": "127.0.0.1", "target": self.o["port"], "published": str(self.o["host_port"]), "protocol": "tcp"}]
        elif mine := [d for d in self.o["doors"] if d["service"] == name]:       # a tela deste aplicativo o chama direto do navegador
            out["ports"] = [{"host_ip": "127.0.0.1", "target": d["port"], "published": str(d["host_port"]), "protocol": "tcp"} for d in mine]
        elif s.get("ports"):
            self.note(f"serviço {name}: as portas ficam só na rede interna (os outros serviços o acessam pelo nome {name})")
        if s.get("build"):
            self.build(name, s["build"])
            out["image"] = self.o["image"] if main else self.side_image(name)
        elif s.get("image") and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$", str(s["image"])):
            self.block(f"serviço {name}: nome de imagem inválido")
        elif s.get("image"):
            self.pulls[name] = s["image"]
            out["image"] = self.o["image"] if main else s["image"]
        else:
            self.block(f"serviço {name}: falta image ou build")
        return out

    def side_image(self, name) -> str:
        repo, _, tag = self.o["image"].rpartition(":")
        return f"{repo}.{safe_name(name)}:{tag}"

    def files_of(self, kind) -> dict[Any, Any]:
        """configs/secrets do topo: só arquivos do repositório (copiados), variáveis ou conteúdo escrito no próprio compose."""
        out = {}
        for key, c in (self.doc.get(kind) or {}).items():
            if c.get("external") or c.get("driver") or c.get("template_driver"):
                self.block(f"{kind}.{key}: externo não é aceito; coloque o arquivo no repositório ou use uma variável")
            elif c.get("file"):
                f = Path(c["file"])
                if not inside(self.root, f):
                    self.block(f"{kind}.{key}: o arquivo fica fora do repositório")
                elif not f.is_file():
                    self.block(f"{kind}.{key}: o arquivo {f.name} não existe no repositório; troque por environment e cadastre a variável no painel")
                else:
                    out[key] = {"file": self.frozen(f)}
            elif "content" in c:
                out[key] = {"content": c["content"]}
            elif c.get("environment"):
                var = c["environment"]
                if var not in self.o["env"]:
                    self.block(f"{kind}.{key}: cadastre a variável {var} em Variáveis")
                elif kind == "configs":
                    out[key] = {"content": str(self.o["env"][var]).replace("$", "$$")}
                else:
                    alias = f"TB_SECRET_{len(self.secret_env)}"      # nome neutro: uma variável chamada DOCKER_HOST não pode mudar o alvo do comando
                    self.secret_env[alias] = str(self.o["env"][var])
                    out[key] = {"environment": alias}
        return out

    def networks(self) -> dict[Any, Any]:
        out = {}
        for key, n in (self.doc.get("networks") or {}).items():
            n = n or {}
            if n.get("external"):
                self.block(f"rede {key}: rede externa não é aceita (os serviços do compose já conversam entre si pelo nome)")
            elif n.get("driver") not in (None, "", "bridge", "default") or n.get("driver_opts"):
                self.block(f"rede {key}: só o driver bridge padrão é aceito")
            else:
                out[key] = {k: n[k] for k in ("internal", "ipam", "enable_ipv6") if n.get(k)}
        return out

    def run(self) -> tuple[dict[str, Any], set[Any]]:
        services = self.doc.get("services") or {}
        for key, v in (self.doc.get("volumes") or {}).items():
            if (v or {}).get("external") or (v or {}).get("driver_opts") or (v or {}).get("driver") not in (None, "", "local"):
                self.block(f"volume {key}: volume externo ou com driver próprio não é aceito")
        once = one_shots(services)
        main = self.o["main"]
        if main in once:
            self.block(f"serviço {main}: o serviço principal precisa continuar rodando, mas está marcado para terminar")
        out = {"name": project(self.slug), "services": {n: self.service(n, s, n == main, once) for n, s in services.items()}}
        nets, cfgs, secs = self.networks(), self.files_of("configs"), self.files_of("secrets")
        for key, val in (("networks", nets), ("volumes", self.volumes), ("configs", cfgs), ("secrets", secs)):
            if val:
                out[key] = val
        if self.bad:
            raise ComposeError(self.bad)
        return out, once


def build_document(doc, *, slug, main, image, port, host_port, env, root, files_dir, memory="512m", cpus="1", side_memory="512m", env_missing=(), doors=()) -> dict[str, Any]:
    """Do compose resolvido (`docker compose config`) para o documento que o painel aplica.

    Devolve dict: doc, builds {serviço: context/dockerfile/args/target}, pulls {serviço: imagem}, volumes [{name,path}],
    services [{name, container, once, main}], notes [str]. Levanta ComposeError com tudo o que precisa ser corrigido."""
    services = doc.get("services") or {}
    if not services:
        raise ComposeError("o compose não tem nenhum serviço ativo")
    if len(services) > MAX_SERVICES:
        raise ComposeError(f"o compose tem {len(services)} serviços; o máximo é {MAX_SERVICES}")
    b = _Builder(doc, slug=slug, main=main, image=image, port=port, host_port=host_port, env=env, root=root, files_dir=files_dir, memory=memory, cpus=cpus, side_memory=side_memory, env_missing=set(env_missing), doors=doors)
    out, once = b.run()
    return {"doc": out, "builds": b.builds, "pulls": b.pulls, "volumes": b.mounted, "notes": b.notes, "secret_env": b.secret_env, "copies": sorted(b.copies),
            "services": [{"name": n, "container": container(slug, n, main), "once": n in once, "main": n == main} for n in services]}


# ------------------------------------------------------------------ situação
def progress(services, rows) -> tuple[list[Any], list[Any], list[Any]]:
    """Compara o que deveria rodar com o `docker compose ps`. → (prontos, esperando, com falha), cada um lista de textos."""
    by = {r["service"]: r for r in rows}
    ok, wait, bad = [], [], []
    for s in services:
        r = by.get(s["name"])
        if not r:
            wait.append(f"{s['name']} (não criado)")
        elif s["once"]:
            if r["state"] == "exited":
                (ok if r["exit_code"] == 0 else bad).append(s["name"] + (" (concluído)" if r["exit_code"] == 0 else f" (terminou com código {r['exit_code']})"))
            else:
                wait.append(f"{s['name']} (executando)")
        elif r["state"] == "running" and r["health"] in ("", "healthy"):
            ok.append(s["name"])
        elif r["state"] in ("exited", "dead"):
            bad.append(f"{s['name']} (terminou com código {r['exit_code']})")
        elif r["health"] == "unhealthy":
            bad.append(f"{s['name']} (reprovado no healthcheck dele)")
        else:
            wait.append(f"{s['name']} ({'aguardando healthcheck' if r['state'] == 'running' else r['state']})")
    return ok, wait, bad
