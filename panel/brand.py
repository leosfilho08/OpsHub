"""Marca do painel: nome, cor, texto da tela de entrada e logo configuráveis (white label)."""
import base64
import hashlib
import html
import re
import time
from typing import Any

from .area import Area

DEFAULTS = {"name": "Opsteira", "tagline": "Deploy, pipelines e monitoramento da sua infraestrutura.", "color": "#3F6AE0", "logo_mode": "mark"}
DEFAULT_LOGO, DEFAULT_HERO, DEFAULT_ICON = "/img/opsteira.svg", "/img/opsteira.svg", "/img/opsteira-64.png"
LOGO_MAX = 400_000
COLOR_RX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SVG_BAD = re.compile(r"<\s*(script|foreignObject|iframe|object|embed|audio|video|link|meta|style\b[^>]*@import)|\bon[a-z]+\s*=|javascript:|<!DOCTYPE|<!ENTITY|(?:xlink:)?href\s*=\s*[\"']\s*(?!#|data:image/)", re.I)


def _luma(hexcolor):
    r, g, b = (int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_fg(hexcolor) -> str:
    """Cor do texto sobre o fundo de destaque (branco ou quase preto), a que tiver mais contraste."""
    L = _luma(hexcolor)
    return "#ffffff" if 1.05 / (L + 0.05) >= (L + 0.05) / 0.057 else "#111418"


def sniff_image(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    head = data[:2048].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:4096].lower()):
        return "svg", "image/svg+xml"
    return None, None


class BrandMixin(Area):
    def brand(self) -> dict[str, Any]:
        g = self.db.setting
        v = g("brand_logo_v")
        c = g("brand_color") or DEFAULTS["color"]
        return {"name": g("brand_name") or DEFAULTS["name"], "tagline": g("brand_tagline") or DEFAULTS["tagline"], "color": c, "fg": contrast_fg(c),
                "logo": f"/brand/logo?v={v}" if v else "", "logo_url": f"/brand/logo?v={v}" if v else DEFAULT_LOGO, "hero_url": f"/brand/logo?v={v}" if v else DEFAULT_HERO,
                "logo_mode": g("brand_logo_mode") or DEFAULTS["logo_mode"],
                "footer": g("brand_footer") or "", "custom": bool(v or g("brand_name") or g("brand_color"))}

    def brand_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        upd = {}
        if "name" in d:
            n = str(d["name"]).strip()
            if not 1 <= len(n) <= 40:
                raise self.Error("nome: de 1 a 40 caracteres")
            upd["brand_name"] = "" if n == DEFAULTS["name"] else n
        if "tagline" in d:
            t = str(d["tagline"]).strip()
            if len(t) > 140:
                raise self.Error("texto da tela de entrada: no máximo 140 caracteres")
            upd["brand_tagline"] = "" if t == DEFAULTS["tagline"] else t
        if "footer" in d:
            t = str(d["footer"]).strip()
            if len(t) > 140:
                raise self.Error("rodapé: no máximo 140 caracteres")
            upd["brand_footer"] = t
        if "color" in d:
            c = str(d["color"]).strip()
            if c and not COLOR_RX.match(c):
                raise self.Error("cor: use o formato #RRGGBB")
            if c and _luma(c) > 0.62:
                raise self.Error("essa cor é clara demais para botões e links; escolha uma mais escura")
            upd["brand_color"] = "" if c.lower() == DEFAULTS["color"].lower() else c
        if "logo_mode" in d:
            if d["logo_mode"] not in ("mark", "wordmark"):
                raise self.Error("modo do logo inválido")
            upd["brand_logo_mode"] = d["logo_mode"]
        for k, v in upd.items():
            self.db.set_setting(k, v)
        self.db.audit(actor["username"], "marca.alterada", ",".join(sorted(k[6:] for k in upd)))
        self.p.machines.sync_proxy()          # a página de "voltamos já" leva a marca
        return self.brand()

    def brand_logo_set(self, actor, data_b64, filename="") -> dict[str, Any]:
        self.require(actor, "admin")
        try:
            raw = base64.b64decode(re.sub(r"^data:[^,]*,", "", str(data_b64)), validate=False)
        except Exception as e:  # noqa: BLE001
            raise self.Error("arquivo inválido") from e
        if not raw or len(raw) > LOGO_MAX:
            raise self.Error(f"logo: envie uma imagem de até {LOGO_MAX // 1000} KB")
        ext, _ = sniff_image(raw)
        if not ext:
            raise self.Error("formato não aceito: use PNG, JPG, WebP ou SVG")
        if ext == "svg":
            txt = raw.decode("utf-8", "replace")
            if _SVG_BAD.search(txt):
                raise self.Error("o SVG contém scripts, referências externas ou elementos não permitidos; exporte um SVG simples (só formas e texto)")
        d = self.cfg.data_dir / "brand"
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("logo.*"):
            old.unlink(missing_ok=True)
        (d / f"logo.{ext}").write_bytes(raw)
        self.db.set_setting("brand_logo_v", hashlib.sha256(raw).hexdigest()[:10] + str(int(time.time()))[-4:])
        self.db.audit(actor["username"], "marca.logo_enviado", ext, f"{len(raw)} bytes {filename[:60]}")
        self.p.machines.sync_proxy()          # a página de "voltamos já" leva a marca
        return self.brand()

    def brand_logo_clear(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        for old in (self.cfg.data_dir / "brand").glob("logo.*"):
            old.unlink(missing_ok=True)
        self.db.set_setting("brand_logo_v", "")
        self.db.audit(actor["username"], "marca.logo_removido")
        self.p.machines.sync_proxy()          # a página de "voltamos já" leva a marca
        return self.brand()

    def brand_reset(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        self.brand_logo_clear(actor)
        for k in ("brand_name", "brand_tagline", "brand_color", "brand_logo_mode", "brand_footer"):
            self.db.set_setting(k, "")
        self.db.audit(actor["username"], "marca.restaurada")
        self.p.machines.sync_proxy()          # a página de "voltamos já" leva a marca
        return self.brand()

    def brand_logo_file(self) -> tuple[Any, Any] | None:
        for f in (self.cfg.data_dir / "brand").glob("logo.*"):
            raw = f.read_bytes()
            ext, ct = sniff_image(raw)
            if ct:
                return raw, ct
        return None

    def brand_head(self, title_suffix="") -> str:
        """Trechos de <head> aplicados no servidor (evita piscar a marca padrão ao abrir)."""
        b = self.brand()
        e = html.escape
        fav = f'<link rel="icon" href="{e(b["logo"] or DEFAULT_ICON)}">'
        css = f':root{{--acc:{b["color"]};--acc-fg:{b["fg"]}}}'
        return (f'<title>{e(b["name"])}{e(title_suffix)}</title>{fav}<meta name="theme-color" content="{b["color"]}">'
                f'<style id="brand-vars">{css}</style>')
