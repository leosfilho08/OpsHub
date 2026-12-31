"""Arquivos da interface, servidos da memória.

A página inicial aponta para `/v/<versão>/...`, e a versão é o resumo do conteúdo de todos os arquivos. Assim o navegador guarda tudo para
sempre e uma atualização do painel troca o endereço: ninguém fica com metade da tela antiga, e voltar ao painel não baixa nada de novo.
O caminho sem versão continua valendo, com ETag.
"""
import gzip
import hashlib
import mimetypes
import re
import time
from pathlib import Path
from typing import Any

STATIC = Path(__file__).parent / "static"
mimetypes.add_type("font/woff2", ".woff2")      # nem todo sistema conhece
COMPRESSIBLE = {"application/json", "application/javascript", "text/javascript", "image/svg+xml", "application/xml"}
FOREVER, REVALIDATE = "public, max-age=31536000, immutable", "public, max-age=60, must-revalidate"
CHECK_SECONDS = 2


def compressible(ctype) -> bool:
    return ctype.startswith("text/") or ctype in COMPRESSIBLE


class Asset:
    __slots__ = ("body", "gz", "ctype", "etag")

    def __init__(self, path) -> None:
        self.body = path.read_bytes()
        self.ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        self.gz = gzip.compress(self.body, 6, mtime=0) if len(self.body) > 1200 and compressible(self.ctype) else None
        self.etag = '"' + hashlib.sha1(self.body, usedforsecurity=False).hexdigest()[:16] + '"'


class Assets:
    def __init__(self, root=STATIC) -> None:
        self.root = root.resolve()
        self.files, self.version, self._checked = {}, "", 0.0
        self._stamp: list[Any] | None = None

    def _refresh(self) -> None:
        """Relê os arquivos quando algum muda (atualização do painel ou desenvolvimento), olhando o disco no máximo a cada 2 s."""
        if self._stamp and time.monotonic() - self._checked < CHECK_SECONDS:
            return
        found = sorted(p for p in self.root.rglob("*") if p.is_file())
        stamp = [(str(p), p.stat().st_mtime_ns) for p in found]
        if stamp != self._stamp:
            files = {p.relative_to(self.root).as_posix(): Asset(p) for p in found}
            digest = hashlib.sha256("".join(f"{k}{a.etag}" for k, a in files.items()).encode()).hexdigest()[:12]
            self.files, self.version, self._stamp = files, digest, stamp
        self._checked = time.monotonic()

    def get(self, path):
        """(arquivo, regra de cache) ou (None, None), caso em que a resposta é a página inicial."""
        self._refresh()
        m = re.match(r"^/v/([0-9a-f]{12})/(.+)$", path)
        name = m.group(2) if m else path.lstrip("/")
        a = self.files.get(name) if name != "index.html" else None
        return (a, FOREVER if m and m.group(1) == self.version else REVALIDATE) if a else (None, None)

    def index(self, head="") -> str:
        """Página inicial, com os endereços desta versão e a marca no cabeçalho."""
        self._refresh()
        base = f"/v/{self.version}/"
        html = self.files["index.html"].body.decode()
        html = re.sub(r'(<link rel="stylesheet" href=|<script (?:type="module" )?src=)"/', rf'\1"{base}', html)
        return html.replace("<!--BRAND-->", head)
