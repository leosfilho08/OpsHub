"""Atualizar um aplicativo instalado pelo Catálogo: saber se há versão nova, copiar os dados, trocar e voltar atrás se a nova não ficar no ar.

Há versão nova quando a loja passou a indicar outra versão da mesma imagem, ou quando a mesma versão (`latest`, `15`) ganhou outro conteúdo no
registry. A consulta pergunta só pelo resumo da imagem, sem baixar nada, uma vez por dia ou quando alguém pede."""
import json
import re
import time
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from .area import Area
from .cataloginstall import ACTIVE
from .hostedvault import ITEM_KEY

CHECK_SECONDS = 86400
TRIGGER = "pre-update"


def split_ref(ref):
    """(imagem, versão) de uma referência: "ghcr.io/a/b:1.2" vira ("ghcr.io/a/b", "1.2")."""
    base = ref.split("@")[0]
    name, _, tag = base.rpartition(":")
    return (name, tag) if name and "/" not in tag else (base, "latest")


def _numbers(tag) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", re.split(r"[-+]", tag.lstrip("v"))[0])]


def newer(old, new) -> bool:
    """A loja indica uma versão mais nova da mesma imagem? Outra imagem, ou um número menor, não conta."""
    (a, x), (b, y) = split_ref(old), split_ref(new)
    if a != b or x == y or "@" in new:
        return False
    one, two = _numbers(x), _numbers(y)
    return bool(one and two) and two > one


class ServiceUpdateMixin(Area):
    update_web_seconds = 180          # quanto a página da versão nova pode demorar: algumas atualizam o próprio banco na primeira partida

    def _store_image(self, s):
        r = self.db.one("SELECT i.image FROM catalog_items i JOIN catalog_sources c ON c.id=i.source_id WHERE c.name=? AND i.key=?", (s["source"], s["item_key"]))
        return (r or {}).get("image") or ""

    def _find_update(self, s):
        """A imagem para a qual dá para atualizar, "" se já é a mais nova, None se não deu para saber."""
        store = self._store_image(s)
        if store and newer(s["image"], store):
            return store
        if "@sha256:" in s["image"]:
            return ""
        there, here = self.engine.remote_digest(s["image"]), self.engine.container_digests(s["container"])
        return None if not there or not here else "" if there in here else s["image"]

    def _check_updates(self, rows) -> list[Any]:
        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(self._find_update, rows))
        now = time.time()
        for s, image in zip(rows, found):
            if image is not None:
                self.db.x("UPDATE services SET update_image=?, update_checked=? WHERE id=?", (image, now, s["id"]))
        return found

    def services_check_updates(self, actor) -> dict[str, Any]:
        """Procura versões novas de todos os aplicativos agora."""
        self.require(actor, "admin")
        found = self._check_updates(self.db.q("SELECT * FROM services WHERE item_key<>?", (ITEM_KEY,)))
        return {"found": sum(bool(x) for x in found), "unknown": sum(x is None for x in found)}

    def service_updates_tick(self, now=None) -> None:
        """Uma vez por dia, só os que ainda não foram conferidos hoje."""
        now = now or time.time()
        due = self.db.q("SELECT * FROM services WHERE item_key<>? AND status='running' AND COALESCE(update_checked,0)<?", (ITEM_KEY, now - CHECK_SECONDS))
        if due:
            self._check_updates(due)

    def service_update_start(self, actor, sid) -> int:
        """Atualiza em segundo plano, com o mesmo acompanhamento de uma instalação."""
        self.require(actor, "admin")
        with self._inst_mu:
            s = self._svc(sid)
            self._service_free(s)
            image = s["update_image"] or s["image"]
            self.db.x("DELETE FROM catalog_installs WHERE name=? AND status NOT IN (?,?)", (s["name"], *ACTIVE))
            iid = self.db.x("INSERT INTO catalog_installs(name,title,kind,status,step,payload,created_by,created_at) VALUES(?,?,'update','queued','image',?,?,?)",
                            (s["name"], s["title"], json.dumps({"image": image}), actor["username"], time.time()))
        self.db.audit(actor["username"], "servico.atualizacao", s["name"], f"{s['image']} para {image}")
        self._install_spawn(iid, actor)
        return iid

    def _install_update(self, iid, name, image, user, stopped):
        s = self.db.one("SELECT * FROM services WHERE name=?", (name,))
        result = {"kind": "service", "id": s["id"], "generated": {}, "ports": [], "updated_from": s["image"], "updated_to": image}
        running, old = self.engine.status(s["container"]) == "running", self.engine.container_image(s["container"])
        if not running or not old:
            raise self.Error("ligue o serviço antes de atualizar: é preciso saber que ele funciona para poder voltar atrás")
        ports = self.db.q("SELECT host_port,container_port,proto FROM service_ports WHERE service_id=? ORDER BY host_port", (s["id"],))
        had_page = (self._service_web(s, ports, "running") or {}).get("ready")
        self._install_step(iid, "image", "Conectando ao registry")
        keep = f"{s['container']}:anterior"          # sem nome, a imagem que funciona poderia ser apagada por uma limpeza no meio da troca
        self.engine.tag(old, keep)
        try:
            return self._swap_version(iid, s, image, old, user, stopped, ports, had_page, result)
        finally:
            self.engine.remove_image(keep)

    def _swap_version(self, iid, s, image, old, user, stopped, ports, had_page, result):
        try:
            self._install_pull(iid, image, 0, 1, stopped, fresh=True)
        except BaseException:
            self._undo_tag(s, image, old)
            raise
        if self.engine.image_id(image) == old:
            self.db.x("UPDATE services SET update_image='', update_checked=? WHERE id=?", (time.time(), s["id"]))
            return {**result, "same": True}
        self._install_step(iid, "save", "Guardando uma cópia dos dados")
        saved = self.p.copies.backup_service(s, TRIGGER, user) if any(copy for *_, copy in self.p.copies._service_folders(s)) else None
        if saved and saved["status"] != "ok":
            self._undo_tag(s, image, old)
            raise self.Error(f"não consegui copiar os dados, então nada mudou: {saved['note']}")
        self._install_step(iid, "container", "Trocando a versão")
        try:
            ok, out = self._service_start(dict(s, image=image))
            if not ok:
                raise self.Error(out)
            self._install_step(iid, "check", "Conferindo se a versão nova ficou no ar")
            self._install_watch(iid, result)
            if had_page:
                self._wait_page(iid, s, ports)
        except self.Error as e:
            raise self.Error(f"a versão nova não ficou no ar. {self._go_back(iid, s, image, old, saved)} Motivo: {e}") from None
        self.db.x("UPDATE services SET image=?, update_image='', update_checked=?, status='running' WHERE id=?", (image, time.time(), s["id"]))
        return result

    def _wait_page(self, iid, s, ports) -> None:
        end, begin = time.time() + self.update_web_seconds, time.time()
        while not (self._service_web(s, ports, "running") or {}).get("ready"):
            if time.time() > end:
                raise self.Error("a página dele parou de responder")
            if self.engine.status(s["container"]) != "running":
                raise self.Error("o container desligou")
            self._inst_live[iid] = {"fraction": min(0.95, (time.time() - begin) / self.update_web_seconds), "message": "Esperando a página responder"}
            time.sleep(1)
            self.p._svc_web.pop(s["id"], None)

    def _undo_tag(self, s, image, old) -> None:
        """O download trocou o conteúdo desta versão: o nome volta para a imagem que funcionava."""
        if image == s["image"]:
            self.engine.tag(old, image)

    def _go_back(self, iid, s, image, old, saved) -> str:
        """Volta a versão e os dados de antes. Devolve a frase que explica como ficou."""
        self._install_log(iid, "A versão nova falhou; voltando a anterior")
        self._inst_live[iid] = {"fraction": 0.0, "message": "Voltando a versão anterior"}
        self.engine.halt(s["container"])
        data = True
        if saved:
            path = self.cfg.backups_dir / saved["file"]
            data, out = self.engine.restore_folders(self.p.copies._mounts_in(s, path), str(path))
            if not data:
                self._install_log(iid, out)
        self._undo_tag(s, image, old)
        ok, out = self._service_start(s)
        if not ok:
            self._install_log(iid, out)
            return "E a anterior não ligou: os dados estão no backup feito antes da atualização, em Backups."
        return "A anterior voltou, com os dados de antes." if data else "A anterior voltou, mas os dados não: eles estão no backup feito antes da atualização, em Backups."
