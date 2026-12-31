"""Imagem própria de cada aplicação, no lugar do ícone da tecnologia. Fica no banco do painel, e por isso entra na cópia dele e sai com a aplicação."""
import base64
import binascii
import hashlib
import re
import time
from typing import Any

from .area import Area
from .brand import sniff_image

APP_LOGO_MAX = 300_000          # a tela reduz a imagem antes de enviar; isto barra quem manda direto pela API
KINDS = ("png", "jpg", "webp")  # sem SVG: ele pode levar código, e quem envia aqui não é só o administrador


class AppLogoMixin(Area):
    def app_logos(self) -> dict[Any, Any]:
        """{aplicação: endereço da imagem}. O endereço muda a cada troca, e o navegador pode guardar a imagem."""
        return {r["app_id"]: f"/api/apps/{r['app_id']}/logo?v={r['v']}" for r in self.db.q("SELECT app_id, v FROM app_logos")}

    def app_logo_set(self, actor, app_id, data) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self._logo_owner(app_id)
        text = re.sub(r"^data:[^,]*,", "", str(data or ""))
        if len(text) > APP_LOGO_MAX * 4 // 3 + 4:
            raise self.Error(f"imagem: no máximo {APP_LOGO_MAX // 1000} KB")
        try:
            raw = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError) as e:
            raise self.Error("arquivo inválido") from e
        ext, ctype = sniff_image(raw)
        if ext not in KINDS:
            raise self.Error("formato não aceito: use PNG, JPG ou WebP")
        self.db.x("INSERT INTO app_logos(app_id,v,ctype,data,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(app_id) DO UPDATE SET v=excluded.v, ctype=excluded.ctype, data=excluded.data, updated_at=excluded.updated_at",
                  (a["id"], hashlib.sha256(raw).hexdigest()[:12], ctype, raw, time.time()))
        self.db.audit(actor["username"], "app.imagem_trocada", a["name"], f"{ext}, {len(raw)} bytes")
        return {"logo": self.app_logos()[a["id"]]}

    def app_logo_clear(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self._logo_owner(app_id)
        if self.db.one("SELECT 1 FROM app_logos WHERE app_id=?", (a["id"],)):
            self.db.x("DELETE FROM app_logos WHERE app_id=?", (a["id"],))
            self.db.audit(actor["username"], "app.imagem_removida", a["name"])
        return {"ok": True}

    def app_logo(self, app_id) -> tuple[bytes, Any] | None:
        r = self.db.one("SELECT data, ctype FROM app_logos WHERE app_id=?", (app_id,))
        return (bytes(r["data"]), r["ctype"]) if r else None

    def _logo_owner(self, app_id):
        a = self.get_app(app_id)
        if a["preview_of"]:
            raise self.Error("o ambiente de teste e o preview usam a imagem da aplicação de origem: troque nela", 409)
        return a
