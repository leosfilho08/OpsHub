"""Peças comuns do reconhecimento de tecnologia: o projeto visto só pela leitura dos arquivos e o resultado de um detector."""
import json
from dataclasses import dataclass
from pathlib import Path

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


KEEP, KEEP_NAME = "/data", "dados"


class Project:
    """Leitura segura da pasta do código, com o que o Dockerfile precisa saber da aplicação."""

    def __init__(self, root: Path, port: int, health_path: str, web: bool, public=()):
        self.public = tuple(public)       # variáveis que o build do navegador grava dentro dos arquivos
        self.root, self.port, self.health, self.web = Path(root), int(port or 3000), health_path or "/", web

    def has(self, name):
        p = self.root / name
        return p.is_file() and not p.is_symlink() and inside(self.root, p)

    def first(self, *names):
        return next((n for n in names if self.has(n)), None)

    def read(self, name, limit=MAX_READ):
        if not self.has(name):
            return ""
        with open(self.root / name, "rb") as f:
            return f.read(limit).decode("utf-8", "ignore")

    def footer(self, user, probe, cmd):
        """Final comum a todas as imagens: versão, porta, usuário sem privilégios, health check e comando."""
        out = ["ARG APP_VERSION=dev", f"ENV APP_VERSION=$APP_VERSION PORT={self.port}", f"USER {user}"]
        if self.web:
            out += [f"EXPOSE {self.port}", f"HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD {probe}"]
        return "\n".join(out + ["CMD " + json.dumps(cmd)]) + "\n"

    @property
    def bash_get(self):
        """Para imagens Debian sem wget nem curl: o próprio bash faz o pedido e confere se a resposta é 2xx ou 3xx."""
        ask = f"exec 3<>/dev/tcp/127.0.0.1/{self.port} && printf 'GET {self.health} HTTP/1.0\\r\\nHost: localhost\\r\\n\\r\\n' >&3 && head -n 1 <&3 | grep -Eq ' [23][0-9][0-9]'"
        return f'bash -c "{ask}" || exit 1'

    @property
    def wget(self):
        return f"wget -qO- http://127.0.0.1:{self.port}{self.health} || exit 1"
