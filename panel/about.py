"""Configurações, Sobre: a versão do painel, com o que ele é feito e onde está o projeto.

Os nomes e os endereços são para quem entrou no painel. As versões saem só para o administrador, porque ajudam quem procura uma falha conhecida.
Tudo é lido deste servidor, sem internet, e nada aqui diz o endereço, o nome da máquina ou uma pasta dela."""
import platform
import re
import sqlite3
import time
from importlib import metadata
from pathlib import Path
from typing import Any

from .area import Area
from . import __version__, releases

HERE = Path(__file__).resolve().parent
KEEP_SECONDS = 300           # perguntar a versão ao Docker e ao Caddy leva até um segundo
NUMBER = re.compile(r"\d+\.\d+[\w.+-]*")
SERVER, SCREENS = "No servidor", "Nas telas"

# (id, nome, para que serve, onde roda, logo)
MADE_WITH = (
    ("python", "Python", "A linguagem do painel", SERVER, "tech/python"),
    ("fastapi", "FastAPI", "Recebe os pedidos das telas e da API", SERVER, "tech/fastapi"),
    ("uvicorn", "Uvicorn", "O servidor web que atende o navegador", SERVER, ""),
    ("sqlite", "SQLite", "Guarda os dados do painel em um arquivo", SERVER, "about/sqlite"),
    ("docker", "Docker", "Constrói e roda as aplicações", SERVER, "tech/docker"),
    ("caddy", "Caddy", "Endereços e certificados HTTPS", SERVER, "about/caddy"),
    ("git", "Git", "Baixa o código dos repositórios", SERVER, "about/git"),
    ("typescript", "TypeScript", "A linguagem das telas", SCREENS, "about/typescript"),
    ("codemirror", "CodeMirror", "O editor dos campos de código", SCREENS, "about/codemirror"),
    ("xterm", "xterm.js", "O terminal web", SCREENS, ""),
)


def number(text):
    """Só o número: o `git version 2.43.0` vira 2.43.0, e o Caddy perde a soma que escreve depois."""
    found = NUMBER.search(text or "")
    return found.group() if found else ""


def package(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return ""


def written(path, before):
    """A versão que um arquivo do próprio painel declara logo depois de `before`."""
    try:
        return number((HERE / path).read_text(encoding="utf-8").partition(before)[2][:40])
    except OSError:
        return ""


def system() -> str:
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except OSError:
        name = ""
    return f"{name or platform.system()}, {platform.machine()}"


def sees_versions(user) -> bool:
    return user["role"] == "admin" and user["client_id"] is None


class AboutMixin(Area):
    _about_versions: tuple[float, Any] = (0.0, None)

    def about(self, actor) -> dict[str, Any]:
        admin = sees_versions(actor)
        versions = self._versions() if admin else {}
        out = {"made_with": [{"id": key, "name": name, "why": why, "where": where, "logo": logo and f"/img/{logo}.svg", **({"version": versions[key]} if admin else {})}
                             for key, name, why, where, logo in MADE_WITH],
               "project": self._project_links()}
        if admin:
            out["panel"] = self._panel_version(actor)
        return out

    def _project_links(self) -> dict[str, Any]:
        home = self.own_repository().removesuffix(".git").rstrip("/")
        return {"home": home, "manual": f"{home}/blob/{self._update_branch() or 'main'}/docs/MANUAL-DA-PLATAFORMA.md"} if home else {"home": "", "manual": ""}

    def _panel_version(self, actor) -> dict[str, Any]:
        now = self.update_status(actor)
        date = next((v["date"] for v in releases.installed(self.update_root) if v["version"] == __version__), "")
        return {"version": __version__, "date": date, "system": system(), "sha": now.get("sha", "")[:7], "exact": now.get("exact", True),
                "updates": now["supported"], "behind": now.get("behind", 0), "latest": now.get("latest", ""), "checked_at": now.get("checked_at", 0)}

    def _versions(self):
        read_at, versions = self._about_versions
        if versions is None or time.time() - read_at > KEEP_SECONDS:
            versions = self._read_versions()
            self._about_versions = (time.time(), versions)
        return versions

    def _read_versions(self) -> dict[str, Any]:
        up, docker = self.engine.available()
        caddy = self.engine.proxy_version() if up else ""
        if not caddy and self.which_fn("caddy"):
            rc, out = self.run_fn(["caddy", "version"])
            caddy = out if rc == 0 else ""
        return {"python": platform.python_version(), "fastapi": package("fastapi"), "uvicorn": package("uvicorn"), "sqlite": sqlite3.sqlite_version,
                "docker": number(docker) if up else "", "caddy": number(caddy), "git": number(self._g("--version")[1]),
                "typescript": written("../ui/package.json", '"typescript":'), "codemirror": written("static/vendor/LICENSE-codemirror.txt", "@codemirror/view"),
                "xterm": written("static/vendor/LICENSE-xterm.txt", "@xterm/xterm")}
