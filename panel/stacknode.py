"""Projetos em JavaScript e TypeScript, com Node.js ou Bun.

Em muitas ferramentas de site, `npm start` é o servidor de desenvolvimento: só atende dentro do container e refaz tudo a cada subida. Por isso cada
uma tem aqui a sua receita (`TOOLS`): ou o build gera arquivos prontos, servidos pelo Nginx, ou gera um servidor, chamado pelo comando certo."""
import json
import re
from dataclasses import dataclass, field

from . import langversions
from .stackbase import nginx, Project, Stack

NODE_MAINS = ("server.js", "index.js", "app.js", "src/server.js", "src/index.js", "src/app.js")
BUN_MAINS = ("index.ts", "server.ts", "app.ts", "src/index.ts", "src/server.ts", "src/app.ts", *NODE_MAINS)
# quem atende pedidos pela rede; sem nenhum deles nem `.listen(`, o programa roda em segundo plano
SERVES = {"express", "fastify", "koa", "@hapi/hapi", "next", "nuxt", "@nestjs/core", "hono", "restify", "polka", "h3", "micro", "serve", "http-server", "vite", "@sveltejs/kit", "astro", "@remix-run/node", "socket.io", "ws",
          "json-server", "strapi", "@strapi/strapi", "elysia"}
LISTENS = re.compile(r"\.listen\(|createServer\(|\bserve\(")
DEV_SERVER = re.compile(r"(?:^|&&|\s)(?:vite(?:\s+(?:dev|serve|preview))?(?=\s+-|\s*$)|vue-cli-service\s+serve|react-scripts\s+start|parcel\s+(?!build)|webpack(?:-dev-server|\s+serve|\s+-w)|eleventy\b.*--serve)")
SITES = {"react-scripts": "build", "vite": "dist", "@vue/cli-service": "dist", "parcel": "dist", "vitepress": "", "@11ty/eleventy": "_site"}
SVELTE_NODE = {"1": "1", "2": "5", "3": "6"}      # versão do adaptador que acompanha cada versão do SvelteKit


@dataclass
class Plan:
    """O que sai do build: uma pasta de arquivos (`site`) ou um servidor (`cmd`)."""
    name: str
    build: str                      # comando do build quando o package.json não tem o script
    site: str = ""
    cmd: list = field(default_factory=list)
    pages: bool = False             # várias páginas prontas: endereço que não existe é erro 404, e não a página inicial
    before: str = ""                # etapa depois de instalar e antes do build
    after: str = ""
    env: str = "HOST=0.0.0.0"       # do servidor pronto
    keep: str = "."                 # o que o servidor precisa ter na imagem final


class Package:
    def __init__(self, p, pkg) -> None:
        self.p = p
        self.scripts = {k: v for k, v in pkg["scripts"].items() if isinstance(v, str)} if isinstance(pkg.get("scripts"), dict) else {}
        self.deps = {k: str(v) for part in ("dependencies", "devDependencies") if isinstance(pkg.get(part), dict) for k, v in pkg[part].items()}
        asked = json.dumps([pkg.get(x) for x in ("dependencies", "devDependencies", "optionalDependencies", "overrides", "resolutions")])
        # pastas vizinhas e remendos: instalar pede mais do que o package.json
        self.linked = bool(pkg.get("workspaces") or pkg.get("pnpm") or re.search(r': "(?:(?:file|link|portal|patch|workspace):|[.~/])', asked))
        self.main = next((pkg[k] for k in ("main", "module") if isinstance(pkg.get(k), str) and p.has(pkg[k])), None)

    def config(self, *names) -> str:
        """O texto da configuração da ferramenta, com a extensão que o projeto usa."""
        return "".join(self.p.read(f"{n}.{ext}") for n in names for ext in ("js", "mjs", "cjs", "ts", "mts"))


def _folder(text, key, default):
    m = re.search(rf"\b{key}\s*:\s*['\"](?:\./)?([\w@.-]+(?:/[\w@.-]+)*)/?['\"]", text)
    return m[1] if m and ".." not in m[1] else default


def _angular(k: Package) -> Plan | None:
    if "@angular/core" not in k.deps or not k.p.has("angular.json"):
        return None
    try:
        conf = json.loads(k.p.read("angular.json"))
        apps = {n: v for n, v in conf["projects"].items() if v.get("projectType", "application") == "application"}
        name = conf.get("defaultProject") if conf.get("defaultProject") in apps else next(iter(apps))
        target = (apps[name].get("architect") or apps[name].get("targets"))["build"]
        options, builder = target.get("options") or {}, target.get("builder", "")
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return None
    out = options.get("outputPath") or f"dist/{name}"
    base, browser = (out.get("base", f"dist/{name}"), out.get("browser", "browser")) if isinstance(out, dict) else (out, "browser")
    base = str(base).strip("/").removeprefix("./")
    if not re.fullmatch(r"[\w@./-]+", base) or ".." in base:
        return None
    quiet = "ENV NG_CLI_ANALYTICS=false\n"          # sem isto o build pode parar em uma pergunta
    if options.get("ssr") and options.get("outputMode") != "static":
        return Plan("Angular", "ng build", before=quiet, cmd=["node", f"{base}/server/server.mjs"],
                    env="NG_ALLOWED_HOSTS=*")          # quem confere o endereço do pedido é o proxy do painel; sem isto o Angular recusa todos
    return Plan("Angular", "ng build", before=quiet, site=base if builder.endswith((":browser", ":browser-esbuild")) or not browser else f"{base}/{browser}")


def _svelte(k: Package) -> Plan | None:
    if "@sveltejs/kit" not in k.deps:
        return None
    conf = k.config("svelte.config", "vite.config")
    if "@sveltejs/adapter-static" in conf:
        out, spare = _folder(conf, "pages", "build"), re.search(r"fallback\s*:\s*['\"]([\w.-]+\.html)['\"]", conf)
        return Plan("SvelteKit", "vite build", site=out, pages=not spare, after=f"RUN [ -f {out}/index.html ] || cp {out}/{spare[1]} {out}/index.html\n" if spare else "")
    if "@sveltejs/adapter-node" in conf:
        return Plan("SvelteKit", "vite build", cmd=["node", _folder(conf, "out", "build")])
    # o adaptador automático, que vem no projeto novo, só conhece serviços de hospedagem: aqui entra o do Node no lugar
    major = re.search(r"\d+", k.deps["@sveltejs/kit"])
    adapter = f"@sveltejs/adapter-node@{SVELTE_NODE.get(major[0] if major else '', 'latest')}"
    files = " ".join(f for n in ("svelte.config", "vite.config") for f in (f"{n}.{e}" for e in ("js", "mjs", "ts", "mts")) if "@sveltejs/adapter-" in k.p.read(f))
    if not files:
        return None
    return Plan("SvelteKit", "vite build", cmd=["node", "build"], before=f"RUN {_manager(k)[2]} {adapter} && sed -i -E 's#@sveltejs/adapter-[a-z-]+#@sveltejs/adapter-node#' {files}\n")


def _nuxt(k: Package) -> Plan | None:
    if not {"nuxt", "nuxt3", "nuxt-nightly"} & set(k.deps) or re.match(r"[~^]?2\.", k.deps.get("nuxt", "")):
        return None
    if "nuxt generate" in k.scripts.get("build", "") or "nuxi generate" in k.scripts.get("build", ""):
        return Plan("Nuxt", "nuxt generate", site=".output/public", pages=True)
    return Plan("Nuxt", "nuxt build", cmd=["node", ".output/server/index.mjs"], keep=".output")


def _astro(k: Package) -> Plan | None:
    if "astro" not in k.deps:
        return None
    conf = k.config("astro.config")
    out = _folder(conf, "outDir", "dist")
    if "@astrojs/node" in conf:
        return Plan("Astro", "astro build", cmd=["node", f"{out}/server/entry.mjs"])
    return Plan("Astro", "astro build", site=out, pages=True)


def _documents(k: Package) -> Plan | None:
    if "@docusaurus/core" in k.deps:
        return Plan("Docusaurus", "docusaurus build", site="build", pages=True)
    if "gatsby" in k.deps:
        return Plan("Gatsby", "gatsby build", site="public", pages=True)
    return None


def _site(k: Package) -> Plan | None:
    """As ferramentas que só geram arquivos. Quem tem um `start` que não é o servidor de desenvolvimento sabe se servir sozinho."""
    tool = next((d for d in SITES if d in k.deps), None)
    if not tool or "build" not in k.scripts or ("start" in k.scripts and tool != "react-scripts" and not DEV_SERVER.search(k.scripts["start"])):
        return None
    out = SITES[tool]
    if tool == "vite":
        out = _folder(k.config("vite.config"), "outDir", out)
    elif tool == "vitepress":
        root = re.search(r"vitepress\s+build\s+([\w./-]+)", k.scripts["build"])
        out = (root[1].strip("./") + "/" if root and root[1].strip("./") else "") + ".vitepress/dist"
    return Plan("Site em JavaScript", "", site=out, pages=tool in ("vitepress", "@11ty/eleventy"))


TOOLS = (_angular, _svelte, _nuxt, _astro, _documents, _site)


def _manager(k: Package):
    """(instalar, rodar um script, acrescentar um pacote, rodar um programa do projeto, imagem) conforme o arquivo de versões travadas."""
    p, node = k.p, f"node:{langversions.node(k.p)}-alpine"
    if p.has("pnpm-lock.yaml"):
        return "npm install -g pnpm@9 && pnpm install --frozen-lockfile", "pnpm run", "pnpm add -D", "pnpm exec", node
    if p.has("yarn.lock"):
        return "yarn install --frozen-lockfile", "yarn run", "yarn add -D", "yarn run", node
    if p.has("package-lock.json"):
        return "npm ci", "npm run", "npm install --no-save", "npx", node
    locked = p.first("bun.lock", "bun.lockb")
    if locked or any(re.match(r"bunx?\s", v) for v in k.scripts.values()):
        return "bun install" + (" --frozen-lockfile" if locked else ""), "bun run", "bun add -d", "bunx", langversions.BUN
    return "npm install", "npm run", "npm install --no-save", "npx", node


LOCKS = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")
SETTINGS = (".npmrc", ".yarnrc", "bunfig.toml", ".pnpmfile.cjs")
ON_INSTALL = {"preinstall", "install", "postinstall", "prepare", "preprepare", "postprepare", "prepublish"}
READS_PROJECT = {"prisma", "@prisma/client", "puppeteer", "patch-package"}      # ao instalar, procuram arquivos do projeto
IGNORES_LOCK = re.compile(r"\s*(?:/|\*\*/)?(?:\*+\s*$|\*\.|\.\*|package|yarn|pnpm|bun|\.npm|\.yarn|\.pnpm)")


def _locked(k: Package) -> str:
    """Os arquivos que bastam para instalar as dependências, ou vazio se a instalação pode precisar do resto do código. Copiados antes, a etapa só
    se repete quando uma dependência muda."""
    p = k.p
    if not p.first(*LOCKS) or k.linked or ON_INSTALL & set(k.scripts) or READS_PROJECT & set(k.deps) or p.first("pnpm-workspace.yaml", ".yarnrc.yml"):
        return ""
    if p.has(".dockerignore"):
        rules = p.read(".dockerignore").splitlines()
        # a pasta que o teste deixou no código não pode ir por cima da que acabou de ser instalada, e os arquivos copiados antes precisam chegar ao build
        if not any(re.fullmatch(r"(?:\*\*/|/)?node_modules/?\s*", x) for x in rules) or any(IGNORES_LOCK.match(x) for x in rules):
            return ""
    return " ".join(["package.json", *(f for f in (*LOCKS, *SETTINGS) if p.has(f))])


def _server(k: Package, bun):
    """(comando, arquivo de entrada) de quem não usa uma das ferramentas acima."""
    entry = k.main or k.p.first(*(BUN_MAINS if bun else NODE_MAINS))
    if "start:prod" in k.scripts and "@nestjs/core" in k.deps:       # no NestJS, `start` recompila com as ferramentas de desenvolvimento a cada subida
        return ["bun" if bun else "npm", "run", "start:prod"], entry
    if "start" in k.scripts:
        return ["bun", "run", "start"] if bun else ["npm", "start"], entry
    return ["bun" if bun else "node", entry] if entry else None, entry


def detect_node(p: Project):
    if not p.has("package.json"):
        return None
    try:
        pkg = json.loads(p.read("package.json"))
    except ValueError:
        return None
    k = Package(p, pkg if isinstance(pkg, dict) else {})
    install, run, _, execute, image = _manager(k)
    bun = image == langversions.BUN
    plan = next((x for x in (t(k) for t in TOOLS) if x), None)
    build = f"RUN {run} build\n" if "build" in k.scripts else f"RUN {execute} {plan.build}\n" if plan else ""
    public = "".join(f"ARG {v}\nENV {v}=${v}\n" for v in p.public) if build else ""        # depois do install: trocar um valor não refaz os downloads
    before, after = (plan.before, plan.after) if plan else ("", "")
    first = _locked(k)
    copy = f"COPY {first} ./\nRUN {install}\nCOPY . .\n" if first else f"COPY . .\nRUN {install}\n"
    base = f"FROM {image} AS build\nWORKDIR /app\n{copy}{before}{public}{build}{after}"
    if plan and plan.site:
        name = f"{plan.name} (build com {'Bun' if bun else 'Node'}, servido por Nginx)"
        return Stack("node-site", name, "package.json", f"{base}\n" + nginx(p, f"COPY --from=build /app/{plan.site} /usr/share/nginx/html", plan.pages))
    if plan:
        cmd, serves, name, keep = plan.cmd, True, plan.name, plan.keep
        cmd = ["bun", *cmd[1:]] if bun else cmd
    else:
        cmd, entry = _server(k, bun)
        if not cmd:
            return None
        known = BUN_MAINS if bun else NODE_MAINS
        serves = bool(SERVES & set(k.deps)) or not entry or any(LISTENS.search(p.read(f)) for f in {entry, *(f for f in known if p.has(f))})
        name = "Next.js" if "next" in k.deps else "NestJS" if "@nestjs/core" in k.deps else "Bun" if bun else "Node.js"
        keep = "."
    env = f"\nENV {plan.env}" if plan else ""
    user = "bun" if bun else "node"
    return Stack("node", name, "package.json", f"{base}\nFROM {image}\nWORKDIR /app\nENV NODE_ENV=production{env}\nCOPY --from=build --chown={user}:{user} /app/{'' if keep == '.' else keep} ./{'' if keep == '.' else keep}\n"
                 + p.footer(user, p.wget, cmd), web=serves)
