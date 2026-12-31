"""Os arquivos das pastas guardadas (aplicações e aplicativos do Catálogo): ver, baixar e enviar pela tela. Tudo fica na Auditoria."""
import json
import os
import tempfile
from typing import Any

from .area import Area
from .enginefiles import MAX_ITEMS
from .hostedvault import ITEM_KEY
from .web.gate import SPARE, room

MAX_TEXT = 256 * 1024
SMALL = 1 << 20


def clean_path(path) -> str | None:
    """O caminho dentro da pasta, sem barras sobrando. None se ele tenta sair dela."""
    parts = [x for x in str(path or "").split("/") if x not in ("", ".")]
    return None if ".." in parts or any(ord(c) < 32 or ord(c) == 127 for x in parts for c in x) else "/".join(parts)


class FilesMixin(Area):
    # ------------------------------------------------------------------ onde estão as pastas
    def _file_roots(self, kind, ref):
        """(nome de quem é dono, {id da pasta: {engine, src, label, where}})"""
        if kind == "service":
            s = self.p.catalog._svc(ref)
            if s["item_key"] == ITEM_KEY:
                raise self.Error("os arquivos do cofre não se abrem por aqui", 409)
            return s["title"] or s["name"], {str(i): {"engine": self.engine, "src": src, "label": dst, "where": ""} for i, (src, dst) in enumerate(json.loads(s["mounts"] or "[]"))}
        if kind != "app":
            raise self.Error("tipo desconhecido", 404)
        a = self.p.apps.get_app(ref)
        servers = {(p["server"] or {}).get("id", 0): p["server"] for p in self.placements(a, persist=False)[0]}
        found = {}
        for sid, srv in servers.items():
            if srv and srv["kind"] == "kubernetes":
                raise self.Error("em um cluster Kubernetes, os arquivos ficam nos volumes do próprio cluster", 409)
            eng = self.engine.for_server(srv)
            there = set(eng.volumes_with(f"tb-vol-{a['slug']}-"))
            for v in self.p.apps.volumes(a["id"]):
                if v["volume"] in there:
                    found[f"{sid}-{v['name']}"] = {"engine": eng, "src": v["volume"], "label": v["path"], "where": srv["name"] if srv and len(servers) > 1 else ""}
        return a["name"], found

    def _file_at(self, kind, ref, root, path) -> tuple[Any, Any, str | None, str]:
        owner, roots = self._file_roots(kind, ref)
        if str(root) not in roots:
            raise self.Error("pasta não encontrada", 404)
        where = clean_path(path)
        if where is None:
            raise self.Error("caminho inválido")
        r = roots[str(root)]
        return owner, r, where, f"{r['label'].rstrip('/')}/{where}".rstrip("/")

    # ------------------------------------------------------------------ o que a tela pede
    def files_roots(self, actor, kind, ref) -> dict[str, Any]:
        self.require(actor, "admin")
        owner, roots = self._file_roots(kind, ref)
        self.db.audit(actor["username"], "arquivos.abertos", owner)
        return {"owner": owner, "roots": [{"id": k, "label": r["label"], "where": r["where"]} for k, r in roots.items()], "max": room(self.cfg.data_dir)}

    def files_list(self, actor, kind, ref, root, path) -> dict[str, Any]:
        self.require(actor, "admin")
        _, r, where, _ = self._file_at(kind, ref, root, path)
        rows = r["engine"].folder_list(r["src"], where)
        if rows is None:
            raise self.Error("esta pasta não existe mais", 404)
        rows.sort(key=lambda x: (not x["dir"], x["name"].lower()))
        return {"path": where, "items": rows[:MAX_ITEMS], "more": len(rows) > MAX_ITEMS}

    def _file_copy(self, r, where, limit) -> tuple[Any, Any]:
        """Traz o arquivo para a pasta temporária do painel. Quem chama apaga."""
        found = r["engine"].path_size(r["src"], where)
        if not found:
            raise self.Error("este arquivo não existe mais", 404)
        size, folder = found
        if limit and (folder or size > limit + 4096):
            raise self.Error(f"só dá para ver arquivos de texto de até {limit >> 10} KB; baixe para abrir", 413)
        if size > SMALL and size > 2 * room(self.cfg.data_dir) - SPARE // 2:
            raise self.Error("não há espaço no servidor do painel para preparar este arquivo", 507)
        fd, tmp = tempfile.mkstemp(prefix="baixar-", dir=self.cfg.data_dir)
        os.close(fd)
        try:
            ok, out = r["engine"].path_read(r["src"], where, tmp)
            if not ok:
                raise self.Error(f"não consegui ler: {out}", 409)
        except BaseException:
            os.unlink(tmp)
            raise
        return tmp, folder

    def files_text(self, actor, kind, ref, root, path) -> dict[str, Any]:
        """O conteúdo de um arquivo de texto pequeno, para ver na tela."""
        self.require(actor, "admin")
        owner, r, where, shown = self._file_at(kind, ref, root, path)
        tmp, _ = self._file_copy(r, where, MAX_TEXT)
        try:
            with open(tmp, "rb") as f:
                data = f.read(MAX_TEXT + 1)
        finally:
            os.unlink(tmp)
        try:
            if len(data) > MAX_TEXT or b"\0" in data:
                raise ValueError
            text = data.decode()
        except ValueError:
            raise self.Error("este arquivo não é um texto; baixe para abrir", 415) from None
        self.db.audit(actor["username"], "arquivos.visto", owner, shown)
        return {"text": text}

    def files_download(self, actor, kind, ref, root, path) -> tuple[Any, Any]:
        """(arquivo temporário, nome): um arquivo, ou uma pasta inteira em .tar.gz."""
        self.require(actor, "admin")
        owner, r, where, shown = self._file_at(kind, ref, root, path)
        tmp, folder = self._file_copy(r, where, 0)
        self.db.audit(actor["username"], "arquivos.baixado", owner, shown)
        name = shown.rsplit("/", 1)[-1] or "pasta"
        return tmp, name + ".tar.gz" if folder else name

    def files_upload(self, actor, kind, ref, root, path, name, origin, replace=False) -> dict[str, Any]:
        self.require(actor, "admin")
        owner, r, where, shown = self._file_at(kind, ref, root, path)
        name = str(name or "")
        if clean_path(name) != name or not name or "/" in name or len(name.encode()) > 200:
            raise self.Error("nome de arquivo inválido")
        ok, why = r["engine"].path_write(r["src"], where, name, origin, replace)
        if not ok:
            raise self.Error(why or "não consegui gravar o arquivo", 409, {"exists": "um arquivo com esse nome" in why})
        self.db.audit(actor["username"], "arquivos.enviado", owner, f"{shown}/{name}" + (" (no lugar do que havia)" if replace else ""))
        return {"ok": True}
