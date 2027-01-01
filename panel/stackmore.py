"""Mais tecnologias que o painel monta sozinho: .NET, PHP, Ruby, Rust, C, C++ e programas já compilados para Linux (o caso do Delphi).

As etapas copiam primeiro a lista de dependências e só depois o código: um commit que não muda dependência reaproveita o cache do build.
`why_not` explica o que não roda em container Linux, para a pessoa não descobrir só depois de tentar."""
import json
import re
import struct
from typing import Any

from . import langversions
from .stackbase import KEEP, Project, Stack

SKIP = {"node_modules", "vendor", "target", "bin", "obj", "dist", "build", "packages", "__pycache__", "tests", "test"}
MAX_SEEN = 400                      # arquivos olhados por projeto: um repositório enorme não segura a publicação
DEBIAN = "debian:bookworm-slim"
UBUNTU = "ubuntu:24.04"             # C e programas prontos: é a distribuição que o Delphi e a maioria dos compiladores declaram suportar
APT = "apt-get update && apt-get install -y --no-install-recommends {} && rm -rf /var/lib/apt/lists/*"


def _rx(rx, text, default=""):
    m = re.search(rx, text)
    return m[1] if m else default


def _files(p: Project, *suffixes, depth=3, skip=SKIP) -> list[Any]:
    """Caminhos relativos dos arquivos com estas terminações, da raiz para dentro, sem seguir atalhos."""
    out, level, seen = [], [p.root], 0
    for _ in range(depth + 1):
        below = []
        for d in level:
            for f in sorted(d.iterdir()):
                seen += 1
                if seen > MAX_SEEN:
                    return out
                if f.is_symlink() or f.name.startswith("."):
                    continue
                if f.is_dir():
                    if f.name.lower() not in skip:
                        below.append(f)
                elif f.name.lower().endswith(suffixes):
                    out.append(f.relative_to(p.root).as_posix())
        level = below
    return out


def _copy(*paths, to="./") -> str:
    return "COPY " + json.dumps([*paths, to]) + "\n"


# ----------------------------------------------------------------------------- .NET (C#, F# e VB)
def _dotnet_projects(p) -> list[tuple[Any, Any]]:
    return [(f, p.read(f)) for f in _files(p, ".csproj", ".fsproj", ".vbproj")[:20]]


def _dotnet_windows(text) -> bool:
    """Só roda no Windows: .NET Framework, WinForms ou WPF."""
    return bool(re.search(r"<TargetFrameworkVersion>|<TargetFrameworks?>\s*net[1-4]\d|<TargetFrameworks?>[^<]*-windows|<UseW(PF|indowsForms)>\s*true", text, re.I))


def detect_dotnet(p: Project):
    found = [(f, t) for f, t in _dotnet_projects(p) if "Microsoft.NET.Test.Sdk" not in t and not _dotnet_windows(t)]
    runs = [(f, t) for f, t in found if "Microsoft.NET.Sdk.Web" in t] or [(f, t) for f, t in found if "Sdk.Worker" in t or re.search(r"<OutputType>\s*Exe", t, re.I)]
    if not runs:
        return None
    path, text = runs[0]
    ver = _rx(r"<TargetFrameworks?>[^<]*?net(\d+\.\d+)", text, "8.0")
    dll = _rx(r"<AssemblyName>\s*([\w.-]+)\s*<", text, path.rsplit("/", 1)[-1].rsplit(".", 1)[0]) + ".dll"
    web = "Microsoft.NET.Sdk.Web" in text
    where = path.rsplit("/", 1)[0] + "/" if "/" in path else "./"
    arg = json.dumps(path)
    return Stack("dotnet", "ASP.NET Core" if web else ".NET", path,
                 f"FROM mcr.microsoft.com/dotnet/sdk:{ver} AS build\nWORKDIR /src\n{_copy(path, to=where)}RUN dotnet restore {arg} || true\nCOPY . .\n"
                 f"RUN dotnet publish {arg} -c Release -o /out\n\nFROM mcr.microsoft.com/dotnet/{'aspnet' if web else 'runtime'}:{ver}\nWORKDIR /app\nCOPY --from=build /out ./\n"
                 f"RUN useradd --uid 10001 --create-home app10001 && chown 10001 /app\nENV ASPNETCORE_URLS=http://+:{p.port}\n" + p.footer("10001", p.bash_get, ["dotnet", dll]))


# ----------------------------------------------------------------------------- PHP
def detect_php(p: Project):
    pub = next((d for d in ("public", "web", ".") if p.has("index.php" if d == "." else f"{d}/index.php")), None)
    if pub is None or not p.web:
        return None
    composer, laravel = p.has("composer.json"), p.has("artisan")
    code = p.read("composer.json") + p.read(".env.example") + p.read("composer.lock")
    pg = re.search(r"pgsql|postgres", code, re.I)
    ver = langversions.php(p)
    stages = after = ""
    if composer:
        stages += (f"FROM composer:2 AS deps\nWORKDIR /app\nCOPY composer.json composer.lock* ./\nRUN composer config platform.php {ver}.99 && composer install --no-dev --no-interaction --no-scripts --no-autoloader --ignore-platform-req='ext-*' --ignore-platform-req='lib-*'\n"
                   "COPY . .\nRUN composer dump-autoload --optimize --no-dev --no-scripts --ignore-platform-reqs\n\n")
        after += "COPY --from=deps /app/vendor ./vendor\n"
    try:
        scripts = json.loads(p.read("package.json") or "{}").get("scripts") or {}
    except (ValueError, AttributeError):
        scripts = {}
    if laravel and "build" in scripts:
        stages += f"FROM node:{langversions.node(p)}-alpine AS assets\nWORKDIR /app\nCOPY . .\nRUN {'npm ci' if p.has('package-lock.json') else 'npm install'} && npm run build\n\n"
        after += "COPY --from=assets /app/public/build ./public/build\n"
    if laravel:
        after += "RUN mkdir -p storage/framework/cache storage/framework/sessions storage/framework/views storage/logs bootstrap/cache && chown -R www-data storage bootstrap/cache\n"
    keeps = "database/database.sqlite" if laravel and re.search(r"(?m)^\s*DB_CONNECTION\s*=\s*[\"']?sqlite", p.read(".env.example")) else ""
    if keeps:
        after += f"RUN mkdir -p {KEEP} && touch {KEEP}/database.sqlite && rm -f {keeps} && ln -s {KEEP}/database.sqlite {keeps} && chown -R www-data {KEEP}\n"
    libs = f"RUN {APT.format('libpq-dev')}\n" if pg else ""
    root = "/var/www/html" + ("" if pub == "." else "/" + pub)
    return Stack("php", "Laravel" if laravel else "PHP (Apache)", "composer.json" if composer else ("index.php" if pub == "." else f"{pub}/index.php"),
                 f"{stages}FROM php:{ver}-apache\n{libs}RUN docker-php-ext-install -j\"$(nproc)\" opcache mysqli pdo_mysql{' pdo_pgsql pgsql' if pg else ''}\n"
                 f"RUN a2enmod rewrite && sed -ri 's/^Listen 80$/Listen {p.port}/' /etc/apache2/ports.conf && sed -ri 's!:80>!:{p.port}>!; s!DocumentRoot .*!DocumentRoot {root}!' /etc/apache2/sites-available/000-default.conf "
                 f"&& printf '<Directory /var/www/>\\nAllowOverride All\\n</Directory>\\nServerName localhost\\n' > /etc/apache2/conf-enabled/opsteira.conf\nWORKDIR /var/www/html\nCOPY . .\n{after}"
                 + p.footer("www-data", f"curl -fsS -o /dev/null http://127.0.0.1:{p.port}{p.health} || exit 1", ["apache2-foreground"]), keeps=keeps)


# ----------------------------------------------------------------------------- Ruby
def detect_ruby(p: Project):
    if not p.has("Gemfile"):
        return None
    gems = p.read("Gemfile") + p.read("Gemfile.lock")
    ver = _rx(r"(\d\.\d+)", p.read(".ruby-version"), _rx(r"""(?m)^\s*ruby\s+["'][^"'\d]*(\d\.\d+)""", gems, "3.3"))
    main = p.first("app.rb", "server.rb", "main.rb")
    extra = ""
    if p.has("config/application.rb"):
        name, cmd = "Ruby on Rails", ["bundle", "exec", "rails", "server", "-b", "0.0.0.0", "-p", str(p.port)]
        extra = "ENV RAILS_ENV=production RAILS_LOG_TO_STDOUT=1 RAILS_SERVE_STATIC_FILES=1\nRUN mkdir -p tmp log storage\n"
        if re.search(r"sprockets|propshaft", gems):
            extra += "RUN SECRET_KEY_BASE=so-para-o-build bundle exec rails assets:precompile\n"
    elif p.has("config.ru"):
        name = "Ruby (Rack)"
        cmd = ["bundle", "exec", "puma", "-b", f"tcp://0.0.0.0:{p.port}"] if "puma" in gems else ["bundle", "exec", "rackup", "-o", "0.0.0.0", "-p", str(p.port)]
    elif main:
        name, cmd = "Ruby", ["bundle", "exec", "ruby", main, *(["-o", "0.0.0.0", "-p", str(p.port)] if "sinatra" in gems and p.web else [])]
    else:
        return None
    probe = f"ruby -rnet/http -e 'exit Net::HTTP.get_response(URI(\"http://127.0.0.1:{p.port}{p.health}\")).code.to_i < 400' || exit 1"
    packages = " ".join(pkg for rx, pkg in ((r"\bpg\b", "libpq5"), (r"\bmysql2\b", "libmariadb3"), (r"\bsqlite3\b", "libsqlite3-0")) if re.search(rx, gems))
    install = f"RUN {APT.format(packages)}\n" if packages else ""       # a imagem completa, usada só no build, já traz os compiladores
    return Stack("ruby", name, "Gemfile",
                 f"FROM ruby:{ver}-bookworm AS gems\nWORKDIR /app\nCOPY Gemfile Gemfile.lock* ./\nRUN bundle config set --global without 'development test' && bundle install --jobs 4\n\n"
                 f"FROM ruby:{ver}-slim-bookworm\nWORKDIR /app\n{install}COPY --from=gems /usr/local/bundle /usr/local/bundle\nCOPY . .\nCOPY --from=gems /app/Gemfile.lock ./\n{extra}"
                 "RUN useradd --uid 10001 --create-home app && chown -R app /app\n" + p.footer("10001", probe, cmd))


# ----------------------------------------------------------------------------- Rust
def detect_rust(p: Project):
    toml = p.read("Cargo.toml") if p.has("Cargo.toml") else ""
    package = _rx(r'(?s)\[package\][^\[]*?\bname\s*=\s*"([\w-]+)"', toml)
    binary = _rx(r'(?s)\[\[bin\]\][^\[]*?name\s*=\s*"([\w-]+)"', toml, package)
    if not package or not (p.has("src/main.rs") or "[[bin]]" in toml):
        return None
    tls = "openssl" in toml + p.read("Cargo.lock")      # a biblioteca do sistema só entra para quem usa: instalar pacotes é o que mais demora no build
    return Stack("rust", "Rust", "Cargo.toml",
                 f"FROM rust:1-slim-bookworm AS build\nWORKDIR /src\n{'RUN ' + APT.format('pkg-config libssl-dev') + chr(10) if tls else ''}"
                 "COPY Cargo.toml Cargo.lock* ./\nRUN mkdir src && echo 'fn main() {}' > src/main.rs && (cargo build --release || true) && rm -rf src\n"
                 f"COPY . .\nRUN find . -name '*.rs' -not -path './target/*' -exec touch {{}} + && cargo build --release && cp target/release/{binary} /app.bin\n"
                 "RUN mkdir -p /libs && ldd /app.bin | awk '/lib(ssl|crypto)/ {print $3}' | xargs -r -I{} cp -L {} /libs/\n\n"
                 f"FROM {DEBIAN}\nWORKDIR /app\nRUN useradd --uid 10001 app\nCOPY --from=build /etc/ssl/certs /etc/ssl/certs\nCOPY --from=build /libs /usr/local/lib/app\nCOPY --from=build /app.bin /usr/local/bin/app\nCOPY . .\n"
                 "ENV LD_LIBRARY_PATH=/usr/local/lib/app\n" + p.footer("10001", p.bash_get, ["/usr/local/bin/app"]))


# ----------------------------------------------------------------------------- C e C++
# biblioteca que o código inclui → (pacote do Debian, opção do compilador)
C_LIBS = (("curl/", "libcurl4-openssl-dev", "-lcurl"), ("microhttpd.h", "libmicrohttpd-dev", "-lmicrohttpd"), ("openssl/", "libssl-dev", "-lssl -lcrypto"), ("libpq-fe.h", "libpq-dev", "-lpq"),
          ("mysql", "default-libmysqlclient-dev", "-lmysqlclient"), ("sqlite3.h", "libsqlite3-dev", "-lsqlite3"), ("json-c/", "libjson-c-dev", "-ljson-c"), ("cjson/", "libcjson-dev", "-lcjson"),
          ("jansson.h", "libjansson-dev", "-ljansson"), ("zlib.h", "zlib1g-dev", "-lz"), ("ncurses.h", "libncurses-dev", "-lncurses"), ("boost/", "libboost-all-dev", "-lboost_system"),
          ("nlohmann/", "nlohmann-json3-dev", ""), ("event2/", "libevent-dev", "-levent"), ("uv.h", "libuv1-dev", "-luv"), ("hiredis/", "libhiredis-dev", "-lhiredis"))
CPP = (".cpp", ".cc", ".cxx")
# O programa montado é o primeiro executável de verdade (ELF) que apareceu; as bibliotecas que ele usa vão junto, sem as de desenvolvimento
PICK = ("RUN set -e; for f in $(find /src /out -type f -perm /111 -not -path '*/CMakeFiles/*' -not -path '*/.git/*' -not -name '*.so*' -newer /tmp/antes); do "
        "if [ \"$(head -c 4 \"$f\" | tail -c 3)\" = ELF ]; then cp \"$f\" /app.bin; break; fi; done; "
        "test -f /app.bin || { echo 'a compilação terminou sem gerar um programa executável'; exit 1; }; "
        "mkdir -p /libs; ldd /app.bin | awk '$3 ~ /^\\// {print $3}' | grep -Ev '/(libc|libm|libpthread|libdl|librt|libresolv)\\.so' | xargs -r -I{} cp -L {} /libs/\n")


def detect_c(p: Project):
    sources = _files(p, ".c", *CPP)
    cpp = any(f.endswith(CPP) for f in sources)
    tool = p.first("CMakeLists.txt", "Makefile", "makefile", "GNUmakefile")
    texts = [p.read(f) for f in sources[:60]]
    if not sources or not (tool or any(re.search(r"\bmain\s*\(", t) for t in texts)):
        return None
    code = "\n".join(re.findall(r"(?m)^\s*#\s*include\s*[<\"]([^>\"]+)", "\n".join(texts + [p.read(f) for f in _files(p, ".h", ".hpp")[:60]])))
    libs = [(pkg, flag) for name, pkg, flag in C_LIBS if re.search(r"(?m)^" + re.escape(name), code)]
    if tool == "CMakeLists.txt":
        build = "cmake -S . -B /out -DCMAKE_BUILD_TYPE=Release && cmake --build /out -j \"$(nproc)\""
    elif tool:
        build = "make -j \"$(nproc)\""
    else:
        names = " ".join(json.dumps("./" + f) for f in sources)
        build = f"{'g++ -std=c++17' if cpp else 'gcc'} -O2 -o /out/app {names} -lm -pthread {' '.join(f for _, f in libs)}".rstrip()
    packages = " ".join(["build-essential", "pkg-config", *(["cmake"] if tool == "CMakeLists.txt" else []), *(pkg for pkg, _ in libs)])
    return Stack("c", "C++" if cpp else "C", tool or sources[0],
                 f"FROM {UBUNTU} AS build\nWORKDIR /src\nRUN {APT.format(packages)}\nCOPY . .\nRUN mkdir -p /out && touch /tmp/antes && {build}\n{PICK}\n"
                 f"FROM {UBUNTU}\nWORKDIR /app\nRUN {APT.format('ca-certificates')} && useradd --uid 10001 app\nCOPY . .\nCOPY --from=build /app.bin /usr/local/bin/app\nCOPY --from=build /libs /usr/local/lib/app\n"
                 "ENV LD_LIBRARY_PATH=/usr/local/lib/app\n" + p.footer("10001", p.bash_get, ["/usr/local/bin/app"]))


# ----------------------------------------------------------------------------- programa já compilado para Linux (Delphi, Free Pascal e outros)
MACHINES = {62: "x86-64", 183: "ARM64"}


def _elf(p, rel):
    """Arquitetura de um programa Linux, ou "" (não é um, ou é biblioteca)."""
    if not p.has(rel):
        return ""
    try:
        with open(p.root / rel, "rb") as f:
            head = f.read(4096)
    except OSError:
        return ""
    if len(head) < 64 or head[:5] != b"\x7fELF\x02" or b"/ld-" not in head and struct.unpack_from("<H", head, 16)[0] != 2:
        return ""
    return MACHINES.get(struct.unpack_from("<H", head, 18)[0], "")


def _programs(p) -> list[Any]:
    """Programas Linux que vieram prontos no repositório. O compilador do Delphi grava em Linux64/Release, sem extensão."""
    out, level, seen = [], [p.root], 0
    for _ in range(5):
        below = []
        for d in level:
            for f in sorted(d.iterdir()):
                seen += 1
                if seen > MAX_SEEN:
                    return out
                if f.is_symlink() or f.name.startswith(".") or f.name in ("node_modules", "vendor"):
                    continue
                if f.is_dir():
                    below.append(f)
                elif f.suffix.lower() in ("", ".bin", ".run") and (arch := _elf(p, f.relative_to(p.root).as_posix())):
                    out.append((f.relative_to(p.root).as_posix(), arch))
        level = below
    return sorted(out, key=lambda x: "/debug/" in f"/{x[0].lower()}")


def _delphi(p):
    return next(iter(_files(p, ".dproj", ".dpr", ".lpr", ".lpi")), "")


def detect_program(p: Project):
    found = _programs(p)
    if not found:
        return None
    rel, arch = found[0]
    source = _delphi(p)
    name = "Delphi para Linux" if source.endswith((".dproj", ".dpr")) else f"Programa pronto para Linux ({arch})"
    return Stack("binary", name, rel,
                 f"FROM {UBUNTU}\nWORKDIR /app\nRUN {APT.format('ca-certificates libcurl4 libssl3 libstdc++6 zlib1g libpq5 libsqlite3-0')} && useradd --uid 10001 app\nCOPY . .\n"
                 f"RUN cp {json.dumps('./' + rel)} /usr/local/bin/app && chmod 755 /usr/local/bin/app && chown 10001 /app\n"
                 "RUN falta=$(ldd /usr/local/bin/app | awk '/not found/ {print $1}'); test -z \"$falta\" || { echo \"faltam bibliotecas para este programa: $falta. Acrescente um Dockerfile que as instale\"; exit 1; }\n" + p.footer("10001", p.bash_get, ["/usr/local/bin/app"]))


# ----------------------------------------------------------------------------- o que não roda aqui, e o caminho
def why_not(p: Project) -> dict[str, Any] | None:
    """{title, text} quando o projeto claramente não roda em container Linux; None nos outros casos."""
    projects = _dotnet_projects(p)
    if projects and all(_dotnet_windows(t) or "Microsoft.NET.Test.Sdk" in t for _, t in projects):
        return {"title": "Este projeto .NET só roda no Windows",
                "text": "Ele usa .NET Framework, WinForms ou WPF, e o painel trabalha com containers Linux. Passe a regra de negócio para um projeto ASP.NET Core (.NET 8 ou mais novo) e publique essa API; "
                        "a tela do Windows pode continuar no computador de cada pessoa, chamando a API."}
    if _delphi(p):
        screens = _files(p, ".dfm", ".fmx", ".lfm")
        return {"title": "Projeto Delphi sem o programa para Linux" if not screens else "Este projeto Delphi tem telas do Windows",
                "text": ("Programa com tela não roda em container. Crie um projeto de servidor (WebBroker, Horse, DataSnap ou RAD Server) com a regra de negócio e " if screens else "O compilador do Delphi só roda no Windows. ")
                        + ("compile" if screens else "Compile") + " para a plataforma Linux 64-bit (exige a edição Enterprise ou superior). Depois envie ao repositório o arquivo gerado em Linux64/Release: o painel o reconhece e publica."}
    if _files(p, ".vbp", ".frm"):
        return {"title": "Visual Basic 6 só roda no Windows", "text": "O painel trabalha com containers Linux. O caminho é reescrever a regra de negócio como API em uma linguagem atual, como C# com ASP.NET Core."}
    if _files(p, ".xcodeproj", ".swiftui") or p.has("AndroidManifest.xml") or p.has("app/src/main/AndroidManifest.xml"):
        return {"title": "Este projeto é um aplicativo de celular", "text": "Ele é instalado no aparelho, não publicado num servidor. O painel publica a API que o aplicativo usa."}
    return None


FIRST = (detect_php, detect_ruby)                                               # antes do Node: Laravel e Rails também têm package.json
LAST = (detect_dotnet, detect_rust, detect_c, detect_program)                  # depois das linguagens de sempre e antes do site estático
