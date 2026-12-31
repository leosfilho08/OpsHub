"""Rosto do catálogo: o logo e a descrição em português de cada aplicativo.

Logo: o endereço vem da loja, mas quem baixa é o painel, na primeira vez que alguém vê o item. Ele guarda uma cópia em disco e a entrega do
próprio endereço. O navegador nunca fala com o site de terceiros, e a política de segurança da página continua fechada.
Descrição: `catalog_pt.txt` traz uma frase em português por aplicativo. O que não está lá fica com o texto da loja.
"""
import hashlib
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any

from .area import Area
from .catalogspec import CatalogError, fetch, plain, slug

TEXTS_FILE = Path(__file__).parent / "catalog_pt.txt"
MAX_LOGO, LOGO_TIMEOUT, LOGO_DEADLINE, RETRY_AFTER = 1 << 20, 8, 12, 3600
ICONS = "https://raw.githubusercontent.com/homarr-labs/dashboard-icons/main/png/{}.png"      # coleção aberta: último recurso para quem não tem logo na loja
_downloads = threading.BoundedSemaphore(8)


def fold(s) -> str:
    """Minúsculas e sem acento: "musica" acha "Músicas"."""
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).lower()


def text_key(title) -> str:
    """"Adguard Home (stack)" → "adguard-home"."""
    return slug(str(title).split("(")[0])


def load_texts() -> dict[Any, Any]:
    lines = (x.partition("|") for x in TEXTS_FILE.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#"))
    return {key: text.strip() for key, _, text in lines}


TEXTS = load_texts()


def summary_of(spec):
    if (spec.get("logo") or "").startswith("/img/"):        # os que vêm com o painel já têm texto próprio, com o que só vale para eles
        return spec["description"]
    return TEXTS.get(text_key(spec["title"])) or plain(spec.get("description"))


def find_text(spec, summary):
    """Tudo o que a busca olha, em uma coluna só."""
    return fold(" ".join((spec["title"], summary, spec.get("description") or "", spec.get("image") or "", spec.get("category") or "")))


def picture_type(data) -> str | None:
    """Tipo pelo conteúdo, nunca pelo que o site diz. None: não é uma imagem que o painel mostra."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"\x00\x00\x01\x00":
        return "image/x-icon"
    head = data[:4096].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if head.startswith((b"<svg", b"<?xml", b"<!--", b"<!doctype svg")) and b"<svg" in head and b"<html" not in head:
        return "image/svg+xml"
    return None


def logo_url(item_id, logo):
    """Endereço no próprio painel. O `v` muda junto com o logo da loja e renova a cópia do navegador."""
    if (logo or "").startswith("/img/"):
        return logo
    return f"/api/catalog/logo/{item_id}?v={hashlib.sha256((logo or '').encode()).hexdigest()[:8]}"


class CatalogArtMixin(Area):
    def _catalog_texts_init(self) -> None:
        """O arquivo de textos mudou com a atualização do painel: refaz o que está no banco, sem baixar as lojas de novo."""
        version = hashlib.sha256(TEXTS_FILE.read_bytes()).hexdigest()[:16]
        if self.db.setting("catalog_texts") == version:
            return
        rows = []
        for r in self.db.q("SELECT id,title,description,image,category,logo FROM catalog_items"):
            summary = summary_of(r)
            rows.append((summary, find_text(r, summary), r["id"]))
        self.db.many("UPDATE catalog_items SET summary=?, find=? WHERE id=?", rows)
        self.db.set_setting("catalog_texts", version)

    def _logo_dir(self):
        d = self.cfg.data_dir / "catalog-logos"
        d.mkdir(exist_ok=True)
        return d

    @staticmethod
    def _logo_file(url) -> str:
        return hashlib.sha256(url.encode()).hexdigest()[:40]

    def _logo_candidates(self, item) -> list[Any]:
        """O logo da loja; depois o do mesmo aplicativo em outra loja; por fim, o da coleção aberta."""
        urls = [item["logo"] or ""]
        urls += [r["logo"] for r in self.db.q("SELECT DISTINCT logo FROM catalog_items WHERE logo<>'' AND id<>? AND (title=? COLLATE NOCASE OR (image<>'' AND image=?)) ORDER BY logo LIMIT 2",
                                              (item["id"], item["title"], item["image"] or ""))]
        urls.append(ICONS.format(text_key(item["title"])))
        return [u for u in dict.fromkeys(urls) if urllib.parse.urlparse(u).scheme in ("http", "https")]

    def _logo_cached(self, url):
        """Conteúdo guardado; b"" se falhou há pouco; None se ainda não foi baixado."""
        path = self._logo_dir() / self._logo_file(url)
        try:
            data = path.read_bytes()
            return data if data or time.time() - path.stat().st_mtime < RETRY_AFTER else None
        except OSError:
            return None

    def _logo_download(self, url):
        try:
            with _downloads, fetch(url, MAX_LOGO, self._allow_private_sources(), timeout=LOGO_TIMEOUT) as f:
                data = f.read()
        except (CatalogError, OSError, ValueError):
            data = b""
        if not picture_type(data):
            data = b""
        path = self._logo_dir() / self._logo_file(url)
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)           # quem lê ao mesmo tempo nunca vê meio arquivo
        return data

    def catalog_logo(self, item_id) -> tuple[Any, str | None] | None:
        """(conteúdo, tipo) ou None, caso em que a tela fica com a letra."""
        item = self.db.one("SELECT id,title,image,logo FROM catalog_items WHERE id=?", (item_id,))
        if not item:
            return None
        limit = time.monotonic() + LOGO_DEADLINE
        for url in self._logo_candidates(item):
            data = self._logo_cached(url)
            if data is None:
                if time.monotonic() > limit:
                    return None
                data = self._logo_download(url)
            if data:
                return data, picture_type(data)
        return None

    def _logos_prune(self) -> None:
        """Depois de atualizar uma loja: apaga os logos que nenhum item usa mais."""
        rows = self.db.q("SELECT title,logo FROM catalog_items")
        keep = {self._logo_file(u) for r in rows for u in (r["logo"] or "", ICONS.format(text_key(r["title"])))}
        for path in self._logo_dir().iterdir():
            if path.name not in keep and not path.name.endswith(".tmp"):
                path.unlink(missing_ok=True)

    def _service_logos(self) -> dict[Any, Any]:
        """{(loja, item): endereço do logo} para as telas que mostram serviços instalados."""
        return {(r["source"], r["key"]): logo_url(r["id"], r["logo"]) for r in
                self.db.q("SELECT i.id,i.key,i.logo,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id JOIN services v ON v.source=s.name AND v.item_key=i.key")}
