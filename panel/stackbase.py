"""Peças comuns do reconhecimento de tecnologia: o projeto visto só pela leitura dos arquivos e o resultado de um detector."""
import json
from dataclasses import dataclass
from pathlib import Path

from . import langversions
from .compose import inside

MAX_READ = 256 * 1024


@dataclass(frozen=True)
class Stack:
    id: str
    name: str        # como aparece para as pessoas
    reason: str      # arquivo que levou à conclusão
    dockerfile: str
    keeps: str = ""   # arquivo de banco que a imagem guarda em KEEP: só sobrevive à próxima publicação se a pasta for um volume
    web: bool = True  # falso: nada no código atende pedidos pela rede


GENERATED = "# Gerado pelo painel:"
KEEP, KEEP_NAME = "/data", "dados"


class Project:
    """Leitura segura da pasta do código, com o que o Dockerfile precisa saber da aplicação."""

    def __init__(self, root: Path, port: int, health_path: str, web: bool, public=()) -> None:
        self.public = tuple(public)       # variáveis que o build do navegador grava dentro dos arquivos
        self.root, self.port, self.health, self.web = Path(root), int(port or 3000), health_path or "/", web

    def has(self, name):
        p = self.root / name
        return p.is_file() and not p.is_symlink() and inside(self.root, p)

    def first(self, *names):
        return next((n for n in names if self.has(n)), None)

    def read(self, name, limit=MAX_READ) -> str:
        if not self.has(name):
            return ""
        with open(self.root / name, "rb") as f:
            return f.read(limit).decode("utf-8", "ignore")

    def footer(self, user, probe, cmd) -> str:
        """Final comum a todas as imagens: versão, porta, usuário sem privilégios, health check e comando."""
        out = ["ARG APP_VERSION=dev", f"ENV APP_VERSION=$APP_VERSION PORT={self.port}", f"USER {user}"]
        if self.web:
            out += [f"EXPOSE {self.port}", f"HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD {probe}"]
        return "\n".join(out + ["CMD " + json.dumps(cmd)]) + "\n"

    @property
    def bash_get(self) -> str:
        """Para imagens Debian sem wget nem curl: o próprio bash faz o pedido e confere se a resposta é 2xx ou 3xx."""
        ask = f"exec 3<>/dev/tcp/127.0.0.1/{self.port} && printf 'GET {self.health} HTTP/1.0\\r\\nHost: localhost\\r\\n\\r\\n' >&3 && head -n 1 <&3 | grep -Eq ' [23][0-9][0-9]'"
        return f'bash -c "{ask}" || exit 1'

    @property
    def wget(self) -> str:
        return f"wget -qO- http://127.0.0.1:{self.port}{self.health} || exit 1"


def nginx(p: Project, copy, pages=False) -> str:
    """Site estático em Nginx sem privilégios; o caminho de saúde sempre responde. Endereço sem arquivo cai no index.html, que é como um site de uma
    página só funciona; com `pages`, é a página 404 do próprio site."""
    health = f"  location = {p.health} {{ access_log off; return 200 \"ok\"; }}\n" if p.health != "/" else ""
    find = "  error_page 404 /404.html;\n  location / { try_files $uri $uri.html $uri/ =404; }\n" if pages else "  location / { try_files $uri $uri/ /index.html; }\n"
    conf = f"server {{\n  listen {p.port};\n  root /usr/share/nginx/html;\n  absolute_redirect off;\n{health}{find}}}\n"
    lines = "".join(f"    {json.dumps(line)} \\\n" for line in conf.splitlines()).replace("$", "\\$")
    return (f"FROM {langversions.NGINX}\nUSER 0\nRUN printf '%s\\n' \\\n{lines}    > /etc/nginx/conf.d/default.conf\n"
            f"{copy}\n" + p.footer("101", p.wget, ["nginx", "-g", "daemon off;"]))
