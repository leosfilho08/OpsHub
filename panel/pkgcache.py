"""Pacotes já baixados, aproveitados de uma publicação para a outra.

Um commit novo refaz a etapa que instala as dependências, e sem isto ela baixa tudo de novo. No build, a pasta de downloads de cada ferramenta
vira um cache do BuildKit, que não entra na imagem; nos testes, um volume. Os dois são de uma aplicação só: assim o código de um projeto não
consegue trocar um pacote que outro vai usar."""
import re

from .stackbase import GENERATED

# (o que aparece no comando, nome do cache, pasta em que a ferramenta guarda os downloads, quando roda como root)
TOOLS = (
    (r"\b(?:npm|npx)\b", "npm", "/root/.npm"),
    (r"\bpnpm\b", "pnpm", "/root/.local/share/pnpm/store"),
    (r"\byarn\b", "yarn", "/usr/local/share/.cache/yarn"),
    (r"\bbunx? ", "bun", "/root/.bun/install/cache"),
    (r"\bpip install\b", "pip", "/root/.cache/pip"),
    (r"\buv (?:sync|pip)\b", "uv", "/root/.cache/uv"),
    (r"\bmvn\b", "maven", "/root/.m2"),
    (r"\bgo (?:mod|build)\b", "go-mod", "/go/pkg/mod"),
    (r"\bgo build\b", "go-build", "/root/.cache/go-build"),
)
NO_CACHE = re.compile(r" --no-cache(?:-dir)?\b(?=.*$)")
RUN = re.compile(r"(?m)^RUN (?!--)(.+)$")

FOLDER = "/tb-cache"
VOLUME, LABEL = "tb-pacotes-", "opsteira.pacotes"
KEEP_DAYS = 30              # depois disto o volume é refeito: cache só cresce, e a aplicação pode nem existir mais
# Onde cada ferramenta guarda o que baixa. As que misturam resultado com download (Go, Gradle, Poetry) ficam de fora ou só com o download
TEST_ENV = {"npm_config_cache": "npm", "YARN_CACHE_FOLDER": "yarn", "BUN_INSTALL_CACHE_DIR": "bun", "PIP_CACHE_DIR": "pip", "UV_CACHE_DIR": "uv", "GOMODCACHE": "go", "COMPOSER_CACHE_DIR": "composer",
            "NUGET_PACKAGES": "nuget"}


def slug_of(image):
    """`tb/loja:12-abc` → `loja`; vazio para o que não é imagem de aplicação."""
    m = re.fullmatch(r"tb/([a-z0-9][a-z0-9._-]*):[\w.-]+", image)
    return m[1] if m else ""


def with_mounts(dockerfile, slug):
    """O Dockerfile gerado pelo painel, com os caches. O que veio do repositório volta igual: ali quem decide é quem escreveu."""
    if not slug or not dockerfile.startswith(GENERATED):
        return dockerfile

    def add(m):
        cmd = m[1]
        found = [(name, folder) for pattern, name, folder in TOOLS if re.search(pattern, cmd)]
        if not found or cmd.endswith("\\"):
            return m[0]
        if any(name in ("pip", "uv") for name, _ in found):
            cmd = NO_CACHE.sub("", cmd)
        return "RUN " + " ".join(f"--mount=type=cache,id=opsteira-{slug}-{name},target={folder}" for name, folder in found) + " " + cmd
    return RUN.sub(add, dockerfile).replace(" UV_NO_CACHE=1", "")


def test_command(command) -> str:
    """Quem roda sem ser root não grava no volume, e o npm pararia aí: nesse caso cada ferramenta volta à pasta dela."""
    return f"[ -w {FOLDER} ] || unset {' '.join(TEST_ENV)}\n{command}"
