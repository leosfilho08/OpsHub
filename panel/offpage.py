"""O que o visitante vê quando o site não pode atender: a página de "volta já", com a marca do painel, e o modo manutenção.

A página vai pronta dentro do arquivo do proxy: assim ela aparece mesmo com a aplicação e o painel parados. Nada nela depende de outro endereço."""
import base64
import html
import time
from typing import Any

from .area import Area
from .errors import PanelError

LOGO_BYTES = 48 * 1024           # um logo maior deixaria o arquivo do proxy pesado: aí fica só o nome
TEXT_MAX = 400
RETRY_SECONDS = 30
STYLE = (":root{color-scheme:light dark;--bg:light-dark(#fbfbfc,#0d0e12);--text:light-dark(#1b1d22,#e6e8ed);--muted:light-dark(#5c6270,#9ba1ae)}"
         "body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--text);font:16px/1.6 Inter,-apple-system,system-ui,\"Segoe UI\",sans-serif}"
         "main{max-width:460px;padding:32px 24px;text-align:center}img{height:36px;max-width:200px;object-fit:contain}.b{color:var(--muted);font-weight:600;margin-bottom:32px;display:flex;gap:10px;align-items:center;justify-content:center}"
         "h1{font-size:24px;line-height:1.3;margin:0 0 12px;letter-spacing:-.02em}p{margin:0;color:var(--muted);white-space:pre-wrap;overflow-wrap:anywhere}i{display:block;width:40px;height:3px;border-radius:2px;margin:28px auto 0}")


def _safe(text) -> str:
    """Além do HTML, tira o sentido das chaves e da crase, que o arquivo do proxy leria como dele."""
    return html.escape(text).replace("{", "&#123;").replace("}", "&#125;").replace("`", "&#96;")


def page(brand, title, text, logo="") -> str:
    mark = (f'<img src="{logo}" alt="{_safe(brand["name"]) if brand["logo_mode"] == "wordmark" else ""}">' if logo else "") + ("" if logo and brand["logo_mode"] == "wordmark" else f"<span>{_safe(brand['name'])}</span>")
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f'<meta http-equiv="refresh" content="{RETRY_SECONDS}"><title>{_safe(title)}</title><style>{STYLE}</style></head>'
            f'<body><main><div class="b">{mark}</div><h1>{_safe(title)}</h1><p>{_safe(text)}</p><i style="background:{brand["color"]}"></i></main></body></html>')


class OffPageMixin(Area):
    def _logo_inline(self) -> str:
        found = self.p.access.brand_logo_file() if self.db.setting("brand_logo_v") else None
        return f"data:{found[1]};base64,{base64.b64encode(found[0]).decode()}" if found and len(found[0]) <= LOGO_BYTES else ""

    def down_page(self):
        return page(self.p.access.brand(), "Voltamos já", "Este site está fora do ar por alguns instantes. A página tenta de novo sozinha.", self._logo_inline())

    def maintenance_page(self, a):
        return page(self.p.access.brand(), "Em manutenção", a["maintenance_text"] or "Estamos fazendo uma melhoria e voltamos em breve.", self._logo_inline())

    def set_maintenance(self, actor, app_id, on, text="") -> dict[str, Any]:
        """Com a manutenção ligada, o proxy mostra o aviso no lugar do site. A aplicação continua rodando, e o painel a alcança normalmente."""
        self.require(actor, "dev")
        a, text = self.p.apps.get_app(app_id), str(text or "").strip()
        if len(text) > TEXT_MAX:
            raise PanelError(f"o recado pode ter até {TEXT_MAX} caracteres", 400, {"field": "text"})
        if on:
            if not a["domain"]:
                raise PanelError("o aviso aparece no endereço da aplicação: cadastre um domínio antes", 409)
            if self.db.setting("proxy_enabled") != "1":
                raise PanelError("quem mostra o aviso é o proxy: ligue-o em Rede, Domínios", 409)
            self._no_cluster(a)
        self.db.x("UPDATE apps SET maintenance_at=?, maintenance_text=? WHERE id=?", ((a["maintenance_at"] or time.time()) if on else None, text if on else a["maintenance_text"], app_id))
        ok, why = self.p.machines.sync_proxy()
        if not ok:
            self.db.x("UPDATE apps SET maintenance_at=?, maintenance_text=? WHERE id=?", (a["maintenance_at"], a["maintenance_text"], app_id))
            self.p.machines.sync_proxy(force=True)
            raise PanelError(f"o proxy recusou a mudança, então nada mudou: {str(why)[-200:]}", 500)
        self.db.audit(actor["username"], "app.manutencao_ligada" if on else "app.manutencao_desligada", a["name"], text)
        return {"ok": True}
