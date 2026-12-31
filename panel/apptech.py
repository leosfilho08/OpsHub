"""O rosto de cada aplicação nas listas: a linguagem ou ferramenta com que ela foi feita e o logo.

Quem veio do Catálogo usa o logo do aplicativo. As outras são reconhecidas pelos arquivos do último código baixado, que já está no disco:
nada é executado nem buscado na internet. O que não é reconhecido fica sem logo, e a tela mostra a primeira letra do nome."""
import json
import re
from typing import Any

from .area import Area
from .catalogart import logo_url
from .compose import inside
from .stackbase import Project

NAMES = {"node": "Node.js", "bun": "Bun", "react": "React", "next": "Next.js", "nuxt": "Nuxt", "angular": "Angular", "astro": "Astro", "svelte": "Svelte", "vue": "Vue",
         "nest": "NestJS", "gatsby": "Gatsby", "python": "Python", "django": "Django", "flask": "Flask", "fastapi": "FastAPI", "streamlit": "Streamlit", "php": "PHP",
         "laravel": "Laravel", "ruby": "Ruby", "rails": "Rails", "java": "Java", "spring": "Spring Boot", "go": "Go", "rust": "Rust", "dotnet": ".NET", "cpp": "C e C++",
         "html": "Site estático", "nginx": "Nginx", "docker": "Docker"}
# do mais específico para o mais geral: um projeto Next.js também depende do React
NODE = (("next", "next"), ("nuxt", "nuxt"), ("@angular/core", "angular"), ("astro", "astro"), ("gatsby", "gatsby"), ("@nestjs/core", "nest"), ("svelte", "svelte"), ("vue", "vue"), ("react", "react"))
PYTHON = ("django", "fastapi", "flask", "streamlit")
# nome da imagem base, para quem só tem o Dockerfile
IMAGES = (("node", "node"), ("bun", "bun"), ("python", "python"), ("php", "php"), ("ruby", "ruby"), ("golang", "go"), ("rust", "rust"), ("dotnet", "dotnet"), ("maven", "java"), ("gradle", "java"),
          ("openjdk", "java"), ("temurin", "java"), ("gcc", "cpp"), ("nginx", "nginx"))


def _node(p):
    try:
        pkg = json.loads(p.read("package.json") or "{}")
        deps = {name for part in ("dependencies", "devDependencies") for name in (pkg.get(part) or {})}
    except (ValueError, TypeError, AttributeError):
        deps = set()
    return next((tech for name, tech in NODE if name in deps), "bun" if p.first("bun.lock", "bun.lockb") else "node")


def _python(p):
    text = " ".join(p.read(f) for f in ("requirements.txt", "pyproject.toml", "Pipfile")).lower()
    return next((t for t in PYTHON if re.search(rf"(?<![\w-]){t}(?![\w-])", text)), "python")


def _java(p) -> str:
    return "spring" if any("springframework.boot" in p.read(f) for f in ("pom.xml", "build.gradle", "build.gradle.kts")) else "java"


FILES = ((("package.json",), _node), (("requirements.txt", "pyproject.toml", "Pipfile"), _python), (("pom.xml", "build.gradle", "build.gradle.kts"), _java),
         (("go.mod",), lambda p: "go"), (("composer.json", "index.php", "public/index.php"), lambda p: "php"),
         (("Gemfile",), lambda p: "rails" if re.search(r"""gem\s+["']rails["']""", p.read("Gemfile")) else "ruby"), (("Cargo.toml",), lambda p: "rust"), (("CMakeLists.txt",), lambda p: "cpp"),
         (("index.html", "public/index.html"), lambda p: "html"))


def recognize(folder, dockerfile="Dockerfile"):
    """A chave de NAMES que descreve o código desta pasta, ou "" quando não dá para saber."""
    p = Project(folder, 0, "/", True)
    # Laravel e Django muitas vezes também trazem um package.json, só para montar as telas
    found = "laravel" if p.has("artisan") else "django" if p.has("manage.py") else next((tech(p) for names, tech in FILES if p.first(*names)), "")
    if found:
        return found
    if any(p.root.glob("*.csproj")) or any(p.root.glob("*.sln")):
        return "dotnet"
    for image in re.findall(r"(?im)^\s*FROM\s+(?:--\S+\s+)*(\S+)", p.read(dockerfile)):
        found = next((tech for name, tech in IMAGES if name in image.lower()), "")
        if found:
            return found
    return "docker" if p.first(dockerfile, "compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml") else ""


class AppTechMixin(Area):
    def _tech_init(self) -> None:
        self._tech = {}         # {aplicação: (publicação e pastas de quando foi lida, tecnologia)}

    def app_tech(self, a, last_id):
        """Lê a pasta uma vez por publicação; as telas pedem a lista a cada poucos segundos."""
        seen = (last_id, a["context_dir"], a["dockerfile"])
        known = self._tech.get(a["id"])
        if known and known[0] == seen:
            return known[1]
        root = self.cfg.repos_dir / a["slug"]
        folder = root / (a["context_dir"] or ".")
        try:
            tech = recognize(folder, a["dockerfile"] or "Dockerfile") if folder.is_dir() and inside(root, folder) else ""
        except OSError:
            tech = ""
        if tech:                # sem nada reconhecido, tenta de novo: a primeira publicação pode ainda estar baixando o código
            self._tech[a["id"]] = (seen, tech)
        return tech

    def store_logos(self) -> dict[str, Any]:
        """{"loja/item": (título, endereço do logo)} do que foi instalado pelo Catálogo como aplicação ou banco."""
        return {f"{r['source']}/{r['key']}": (r["title"], logo_url(r["id"], r["logo"])) for r in self.db.q(
            "SELECT i.id,i.key,i.title,i.logo,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id "
            "WHERE s.name || '/' || i.key IN (SELECT store_item FROM apps UNION SELECT store_item FROM databases)")}

    def apps_with_faces(self, actor) -> list[Any]:
        """A lista de Aplicações, cada uma com `face`: {name, logo} do aplicativo do Catálogo ou da tecnologia do código."""
        apps, store, own = self.p.orgs.visible_apps(actor), self.store_logos(), self.app_logos()
        views = self.app_views(apps, actor)
        for a, v in zip(apps, views):
            v["face"] = self._face(a, (v["last_deployment"] or {}).get("id"), store, own)
        return views

    def app_with_face(self, actor, app_id) -> dict[Any, Any]:
        a = self.get_app(app_id)
        v = self.app_view(a, actor)
        v["face"] = self._face(a, (v["last_deployment"] or {}).get("id"), self.store_logos(), self.app_logos())
        return v

    def _face(self, a, last_id, store, own=None) -> dict[str, Any]:
        """`own`: a imagem que alguém escolheu para a aplicação (applogo.py). O teste e o preview usam a da original."""
        face = self._known_face(a, last_id, store)
        mine = (own or {}).get(a.get("preview_of") or a["id"])
        return {**face, "logo": mine, "own": True} if mine else face

    def _known_face(self, a, last_id, store) -> dict[str, Any]:
        if a["store_item"] in store:
            title, logo = store[a["store_item"]]
            return {"name": title, "logo": logo}
        tech = "" if a["store_item"] else self.app_tech(a, last_id)
        return {"name": NAMES.get(tech, ""), "logo": f"/img/tech/{tech}.svg" if tech else ""}
