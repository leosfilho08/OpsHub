"""Publicação das imagens num registry (GHCR ou próprio): cada versão aprovada na segurança é enviada antes de publicar.
Se a cópia local for apagada, o rollback busca a imagem de volta. O registry fora do ar vira aviso, e não derruba a publicação."""
from typing import Any

from .area import Area
from .usage import CACHE_RX

LOCAL = "tb/"           # prefixo das imagens construídas pelo painel


class PublishMixin(Area):
    def image_publish_get(self) -> dict[str, Any]:
        ref = self.db.setting("image_publish_ref") or ""
        host = ref.split("/")[0]
        return {"ref": ref, "login": bool(ref and self.db.one("SELECT 1 FROM registries WHERE host=?", (host,)))}

    def image_publish_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        ref = str(d.get("ref", "")).strip().lower().removeprefix("https://").rstrip("/")
        if ref and (not CACHE_RX.match(ref) or ".." in ref or "/" not in ref):
            raise self.Error("endereço inválido; use algo como ghcr.io/sua-empresa ou 127.0.0.1:5000/apps", extra={"field": "ref"})
        self.db.set_setting("image_publish_ref", ref)
        self.db.audit(actor["username"], "imagens.registry", ref or "(desligado)", "")
        return {"ok": True, **self.image_publish_get()}

    def published_ref(self, image) -> str:
        """tb/loja:12-ab34cd5 vira ghcr.io/empresa/loja:12-ab34cd5. Só as imagens que o painel construiu têm destino."""
        base = self.db.setting("image_publish_ref") or ""
        return f"{base}/{image.removeprefix(LOCAL)}" if base and image.startswith(LOCAL) else ""

    def image_publish(self, images, engine, log):
        """Envia as imagens. Devolve True se todas chegaram ao registry."""
        host, good = self.published_ref(LOCAL).split("/")[0], True
        with self.p.security.registry_scope(hosts={host}, engine=engine) as (cfg, errs):
            for e in errs:
                log("⚠ " + e)
            for image in images:
                ref = self.published_ref(image)
                ok, out = (False, "sem login no registry") if errs else engine.push_as(image, ref, config=cfg)
                log(f"✔ {ref}" if ok else f"⚠ {ref} não foi publicada: {out}")
                good = good and ok
        return good

    def _images_of(self, a, dep) -> list[Any]:
        meta = self.p.apps.compose_meta(a, dep["image"]) if a["kind"] == "compose" else None
        return [i for i in (meta["images"] if meta else [dep["image"]]) if i.startswith(LOCAL)]

    def image_restore(self, a, dep) -> bool:
        """Traz do registry o que falta desta versão no computador. True se, no fim, está tudo aqui."""
        missing = [i for i in self._images_of(a, dep) if not self.engine.image_exists(i)]
        if missing and dep["published"]:
            with self.p.security.registry_scope(hosts={self.published_ref(LOCAL).split("/")[0]}) as (cfg, errs):
                for image in missing if not errs else []:
                    ref = self.published_ref(image)
                    if ref and self.engine.pull(ref, config=cfg)[0]:
                        self.engine.tag(ref, image)
                        self.engine.remove_image(ref)
        return all(self.engine.image_exists(i) for i in missing)
