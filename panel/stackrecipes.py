"""Receitas: a linguagem que o painel ainda não conhece, cadastrada pela tela por um administrador.

Uma receita diz por quais arquivos o projeto é reconhecido e qual Dockerfile montar. Vale na hora, para todas as aplicações sem Dockerfile
próprio, e tem prioridade sobre o reconhecimento de fábrica (serve também para trocar o Dockerfile que o painel geraria).
Conferir receitas é só comparar nomes de arquivos da raiz: não pesa na publicação, e nada disso roda em quem já tem Dockerfile."""
import fnmatch
import json
import re
import secrets
from typing import Any

from .area import Area
from .stackbase import Project, Stack

SETTING = "stack_recipes"
MAX_RECIPES, MAX_PATTERNS, MAX_DOCKERFILE = 40, 10, 20_000
PATTERN = re.compile(r"^[A-Za-z0-9*?._+-]+(/[A-Za-z0-9*?._+-]+)?$")
FIELDS = re.compile(r"\{\{\s*(PORT|HEALTH)\s*\}\}")
_PROBE = "HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD "

# Pontos de partida: a pessoa escolhe um, ajusta e salva. Nenhum deles vale sem ser cadastrado.
EXAMPLES = (
    {"name": "Deno", "files": ["deno.json", "deno.jsonc"], "dockerfile": f"""FROM denoland/deno:2.1.4
WORKDIR /app
COPY . .
RUN deno cache main.ts
ENV PORT={{{{PORT}}}}
USER deno
EXPOSE {{{{PORT}}}}
{_PROBE}deno eval "const r = await fetch('http://127.0.0.1:{{{{PORT}}}}{{{{HEALTH}}}}'); Deno.exit(r.ok ? 0 : 1)"
CMD ["deno", "run", "--allow-net", "--allow-env", "--allow-read", "main.ts"]
"""},
    {"name": "Perl (Mojolicious)", "files": ["cpanfile", "app.pl"], "dockerfile": f"""FROM perl:5.40-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev make && rm -rf /var/lib/apt/lists/*
RUN cpanm --notest Mojolicious
COPY . .
RUN if [ -f cpanfile ]; then cpanm --notest --installdeps .; fi && useradd --uid 10001 app
ENV PORT={{{{PORT}}}}
USER 10001
EXPOSE {{{{PORT}}}}
{_PROBE}perl -MMojo::UserAgent -e 'exit(Mojo::UserAgent->new->get("http://127.0.0.1:{{{{PORT}}}}{{{{HEALTH}}}}")->res->is_success ? 0 : 1)'
CMD ["perl", "app.pl", "daemon", "-l", "http://0.0.0.0:{{{{PORT}}}}"]
"""},
    {"name": "Dart", "files": ["pubspec.yaml"], "dockerfile": f"""FROM dart:3.6 AS build
WORKDIR /src
COPY pubspec.* ./
RUN dart pub get
COPY . .
RUN dart compile exe bin/server.dart -o /server

FROM debian:bookworm-slim
RUN useradd --uid 10001 app
COPY --from=build /server /usr/local/bin/server
ENV PORT={{{{PORT}}}}
USER 10001
EXPOSE {{{{PORT}}}}
{_PROBE}bash -c 'exec 3<>/dev/tcp/127.0.0.1/{{{{PORT}}}}' || exit 1
CMD ["/usr/local/bin/server"]
"""},
    {"name": "Outra linguagem", "files": ["arquivo-que-identifica.ext"], "dockerfile": f"""# 1. Onde compilar: a imagem oficial da linguagem, com a versão
FROM imagem-da-linguagem:versao
WORKDIR /app
# 2. Só a lista de dependências, para o painel reaproveitar esta etapa nos próximos commits
# COPY dependencias.lock ./
# RUN comando-que-instala
# 3. O código e a compilação
COPY . .
# RUN comando-que-compila
RUN useradd --uid 10001 app
ENV PORT={{{{PORT}}}}
USER 10001
EXPOSE {{{{PORT}}}}
{_PROBE}bash -c 'exec 3<>/dev/tcp/127.0.0.1/{{{{PORT}}}}' || exit 1
# 4. O comando que liga o programa. Ele precisa escutar em 0.0.0.0, na porta da variável PORT
CMD ["comando"]
"""},
)


def matches(project: Project, recipe):
    """O arquivo (da raiz, ou de uma pasta dela) que levou à receita, ou ""."""
    names = None
    for pattern in recipe["files"]:
        folder, _, name = pattern.rpartition("/")
        if not re.search(r"[*?]", pattern):
            if project.has(pattern):
                return pattern
            continue
        if folder:
            base = [f"{d.name}/{f.name}" for d in project.root.iterdir() if d.is_dir() and not d.is_symlink() and fnmatch.fnmatch(d.name, folder) for f in d.iterdir() if f.is_file()]
        else:
            names = names if names is not None else [f.name for f in project.root.iterdir() if f.is_file() and not f.is_symlink()]
            base = names
        hit = next(iter(sorted(fnmatch.filter(base, pattern))), "")
        if hit:
            return hit
    return ""


def detect(project: Project, recipes):
    for r in recipes:
        hit = matches(project, r)
        if hit:
            values = {"PORT": str(project.port), "HEALTH": project.health}
            return Stack("recipe:" + r["id"], r["name"], hit, FIELDS.sub(lambda m: values[m[1]], r["dockerfile"]).rstrip() + "\n")
    return None


class StackRecipesMixin(Area):
    def recipes(self):
        return json.loads(self.db.setting(SETTING) or "[]")

    def languages(self, actor) -> dict[str, Any]:
        """O que o painel reconhece hoje: de fábrica e pelas receitas."""
        from . import stackdetect
        self.require(actor, "dev")
        return {"builtin": stackdetect.KNOWN, "recipes": self.recipes(), "examples": EXAMPLES if actor["role"] == "admin" else []}

    def recipe_save(self, actor, d, recipe_id=None) -> dict[str, Any]:
        self.require(actor, "admin")
        rows = self.recipes()
        old = next((r for r in rows if r["id"] == recipe_id), None)
        if recipe_id and not old:
            raise self.Error("linguagem não encontrada", 404)
        name = str(d.get("name") or "").strip()
        if not 1 <= len(name) <= 40 or not name.isprintable():
            raise self.Error("dê um nome à linguagem, com até 40 letras")
        if any(r["name"].lower() == name.lower() and r["id"] != recipe_id for r in rows):
            raise self.Error("já existe uma linguagem cadastrada com esse nome", 409)
        files = d.get("files")
        files = [f.strip() for f in re.split(r"[,\n]", files) if f.strip()] if isinstance(files, str) else files
        if not isinstance(files, list) or not 1 <= len(files) <= MAX_PATTERNS or not all(isinstance(f, str) and len(f) <= 80 and PATTERN.match(f) and ".." not in f and f.strip("*?./") for f in files):
            raise self.Error("arquivos que identificam: de 1 a 10 nomes, como mix.exs, *.nim ou src/main.zig")
        text = str(d.get("dockerfile") or "").replace("\r\n", "\n").strip()
        if len(text) > MAX_DOCKERFILE:
            raise self.Error("o Dockerfile passou de 20 mil letras")
        if not re.search(r"(?mi)^\s*FROM\s+\S", text) or not re.search(r"(?mi)^\s*(CMD|ENTRYPOINT)\s", text):
            raise self.Error("o Dockerfile precisa de uma linha FROM e de uma linha CMD ou ENTRYPOINT")
        if not old and len(rows) >= MAX_RECIPES:
            raise self.Error(f"o painel guarda até {MAX_RECIPES} linguagens cadastradas", 409)
        row = {"id": recipe_id or secrets.token_hex(4), "name": name, "files": files, "dockerfile": text}
        self.db.set_setting(SETTING, json.dumps([row if r["id"] == recipe_id else r for r in rows] + ([] if old else [row]), ensure_ascii=False))
        self.db.audit(actor["username"], "linguagem.alterada" if old else "linguagem.cadastrada", name, ", ".join(files))
        return {**row, "warnings": self._recipe_warnings(text)}

    @staticmethod
    def _recipe_warnings(text) -> list[Any]:
        out = []
        if not re.search(r"(?mi)^\s*USER\s", text):
            out.append("Sem a linha USER, o programa roda como root dentro do container.")
        if not FIELDS.search(text):
            out.append("O texto não usa {{PORT}}: confira se o programa escuta na porta que cada aplicação configurar.")
        if not re.search(r"(?mi)^\s*HEALTHCHECK\s", text):
            out.append("Sem HEALTHCHECK, o Docker não acompanha a saúde do container (o painel continua conferindo pela porta).")
        return out

    def recipe_remove(self, actor, recipe_id) -> dict[str, Any]:
        self.require(actor, "admin")
        rows = self.recipes()
        gone = next((r for r in rows if r["id"] == recipe_id), None)
        if not gone:
            raise self.Error("linguagem não encontrada", 404)
        self.db.set_setting(SETTING, json.dumps([r for r in rows if r is not gone], ensure_ascii=False))
        self.db.audit(actor["username"], "linguagem.removida", gone["name"])
        return {"ok": True}
