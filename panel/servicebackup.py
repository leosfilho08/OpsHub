"""Backup dos serviços instalados pelo catálogo: todas as pastas de dados em um arquivo, com agenda, retenção e escolha do que fica de fora.

O cofre de segredos (hostedvault.py) também é um serviço, mas tem a sua própria forma de copiar, que pede ao programa uma cópia do banco dele."""
import json
import os
import re
import shutil
import tarfile
import time
from pathlib import Path
from typing import Any

from .area import Area
from .backups import AUTO_TRIGGERS, KEEP_AUTO
from .enginecopies import LIST
from .hostedvault import ITEM_KEY

# Pastas que o programa refaz sozinho. Só estas ficam de fora sem ninguém pedir; o resto, ou vai na cópia ou alguém escolheu
REMADE = re.compile(r"(?i)(^|/)(caches?|transcod\w*|te?mp|logs?)(/|$)")
GB = 1024 ** 3
ASK_ABOVE = 5 * GB               # acima disto, a cópia automática espera alguém escolher as pastas
FREE_MARGIN = GB


def folders_in(path):
    """As pastas que estão em uma cópia, sem ler o arquivo inteiro."""
    with tarfile.open(path, "r|gz") as tar:
        first = tar.next()
        if not first or first.name != LIST:
            raise ValueError("este arquivo não é uma cópia de serviço")
        return json.loads(tar.extractfile(first).read())      # type: ignore[union-attr]


class ServiceBackupMixin(Area):
    @staticmethod
    def _service_folders(s) -> list[tuple[Any, Any, bool]]:
        """[(origem, pasta no container, vai na cópia?)]"""
        chosen = json.loads(s["backup_skip"]) if s["backup_skip"] else None
        return [(src, dst, dst not in chosen if chosen is not None else not REMADE.search(dst)) for src, dst in json.loads(s["mounts"] or "[]")]

    def services_with_data(self) -> list[Any]:
        """Serviços do catálogo que guardam dados; o cofre fica de fora."""
        return [s for s in self.db.q("SELECT * FROM services WHERE item_key<>? ORDER BY name", (ITEM_KEY,)) if json.loads(s["mounts"] or "[]")]

    def _service_to_copy(self, sid):
        s = self.p.catalog._svc(sid)
        if s["item_key"] == ITEM_KEY:
            raise self.Error("o backup do cofre fica na tela Cofres de segredos", 409)
        if not json.loads(s["mounts"] or "[]"):
            raise self.Error("este serviço não guarda dados, então não há o que copiar", 409)
        return s

    # ------------------------------------------------------------------ escolher
    def service_backup_view(self, actor, sid) -> dict[str, Any]:
        """As pastas do serviço com o tamanho de cada uma, para escolher o que copiar."""
        self.require(actor, "admin")
        s = self._service_to_copy(sid)
        folders = self._service_folders(s)
        sizes = self.engine.folder_sizes([(src, dst) for src, dst, _ in folders])
        return {"every_h": s["backup_every_h"], "keep": s["backup_keep"], "chosen": s["backup_skip"] is not None, "free": shutil.disk_usage(self.cfg.backups_dir).free,
                "folders": [{"path": dst, "size": sizes.get(dst), "copy": copy, "remade": bool(REMADE.search(dst))} for _, dst, copy in folders]}

    def service_backup_policy(self, actor, sid, d) -> None:
        self.require(actor, "admin")
        s = self._service_to_copy(sid)
        try:
            every_h, keep = int(d.get("every_h")), int(d.get("keep"))
        except (TypeError, ValueError):
            raise self.Error("valores inválidos") from None
        if not (0 <= every_h <= 720) or not (1 <= keep <= 90):
            raise self.Error("intervalo: 0 (desligado) a 720 horas; manter: 1 a 90 backups")
        paths = [dst for _, dst, _ in self._service_folders(s)]
        skip = [x for x in paths if x in (d.get("skip") or [])]
        if len(skip) == len(paths):
            raise self.Error("escolha pelo menos uma pasta para copiar, ou desligue a agenda com 0 horas")
        self.db.x("UPDATE services SET backup_every_h=?, backup_keep=?, backup_skip=? WHERE id=?", (every_h, keep, json.dumps(skip), sid))
        self.db.audit(actor["username"], "backup.politica", s["name"], f"a cada {every_h}h, manter {keep}" + (f", sem {', '.join(skip)}" if skip else ""))

    # ------------------------------------------------------------------ copiar
    def backup_service(self, s, trigger, user):
        if s["item_key"] == ITEM_KEY:
            return self.p.vaults.backup_vault(s, trigger, user)
        bid, path = self._slot("service", s["id"], s["name"], trigger, user, "tar.gz")
        mounts = [(src, dst) for src, dst, copy in self._service_folders(s) if copy]
        problem = self._service_copy_problem(s, mounts, trigger)
        ok, out = (False, problem) if problem else self.engine.backup_folders(s["container"], mounts, str(path))
        row = self._close(bid, path, ok, "" if ok else out)
        if ok:
            self.db.audit(user, "backup.servico", s["name"], f"{row['file']} ({trigger})")
            self.prune_backups("service", s["id"], s["backup_keep"])
            self.prune_backups("service", s["id"], KEEP_AUTO, triggers=AUTO_TRIGGERS)
        return row

    def _service_copy_problem(self, s, mounts, trigger) -> str:
        """Motivo para não copiar: encher o disco do servidor seria pior do que ficar sem esta cópia."""
        sizes = self.engine.folder_sizes(mounts)
        if len(sizes) < len(mounts):
            return "não consegui medir as pastas do serviço (o local de dados está montado?)"
        total = sum(sizes.values())
        if trigger == "schedule" and s["backup_skip"] is None and total > ASK_ABOVE:
            return f"os dados têm {total / GB:.0f} GB. Escolha em Backups quais pastas copiar (filmes e músicas, por exemplo, podem ficar de fora)"
        free = shutil.disk_usage(self.cfg.backups_dir).free
        if total + FREE_MARGIN > free:
            return f"os dados têm {total / GB:.1f} GB e há só {free / GB:.1f} GB livres para backups. Escolha menos pastas ou libere espaço"
        return ""

    def backup_service_now(self, actor, sid):
        self.require(actor, "admin")
        s = self._service_to_copy(sid)
        self.p.catalog._service_free(s)
        row = self.backup_service(s, "manual", actor["username"])
        if row["status"] != "ok":
            raise self.Error(f"backup falhou: {row['note']}", 500)
        return row

    def services_backup_tick(self, now) -> None:
        for s in self.services_with_data():
            busy = self.db.one("SELECT 1 FROM catalog_installs WHERE name=? AND status IN ('queued','running')", (s["name"],))
            if not busy and s["status"] == "running" and s["backup_every_h"] and now - (s["last_backup_at"] or s["created_at"] or 0) >= s["backup_every_h"] * 3600 and self.engine.status(s["container"]) == "running":
                self.db.x("UPDATE services SET last_backup_at=? WHERE id=?", (now, s["id"]))       # antes: se falhar, tenta no próximo horário, e não a cada minuto
                self.backup_service(s, "schedule", "sistema")

    # ------------------------------------------------------------------ restaurar
    def restore_service(self, r, user) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM services WHERE id=?", (r["ref_id"],))
        if not s or s["name"] != r["ref_name"]:
            raise self.Error("o serviço deste backup não existe mais", 404)
        if s["item_key"] == ITEM_KEY:
            return self.p.vaults.restore_vault(r, s, user)
        self.p.catalog._service_free(s)
        mounts = self._mounts_in(s, self.cfg.backups_dir / r["file"])
        safety = self.backup_service(s, "pre-restore", user)
        if safety["status"] != "ok":
            raise self.Error(f"não foi possível criar o backup de segurança antes de restaurar: {safety['note']}", 500)
        on_air = self.engine.status(s["container"]) == "running"
        self.engine.halt(s["container"])
        ok, out = self.engine.restore_folders(mounts, str(self.cfg.backups_dir / r["file"]))
        if on_air:
            self.engine.resume(s["container"])
        self.db.audit(user, "backup.restaurado", s["name"], f"{r['file']} ok={ok}")
        if not ok:
            raise self.Error(f"restauração falhou: {out}. O estado anterior está no backup #{safety['id']}.", 500)
        return {"ok": True, "safety_backup": safety["id"]}

    def _mounts_in(self, s, path) -> list[Any]:
        """As pastas do serviço que estão nesta cópia. As outras ficam como estão."""
        try:
            saved = folders_in(path)
        except (OSError, ValueError, tarfile.TarError) as e:
            raise self.Error(f"não consegui ler o backup: {e}", 409) from None
        mounts = [(src, dst) for src, dst, _ in self._service_folders(s) if dst in saved]
        if not mounts:
            raise self.Error("as pastas deste backup não existem mais no serviço", 409)
        return mounts

    def rebuild_service_folders(self, s, backup) -> bool:
        """Em máquina nova: cria no local cadastrado as pastas que faltam e põe nelas o último backup. False se o local não está montado."""
        loc = self.db.one("SELECT path FROM storage_locations WHERE id=?", (s["storage_id"],))
        if not loc or not Path(loc["path"]).is_dir():
            return False
        rels = [os.path.relpath(src, loc["path"]) for src, _, _ in self._service_folders(s)]
        ok, out = self.engine.ensure_dirs(loc["path"], rels, s["image"])
        if ok:
            ok, out = self.engine.restore_folders(self._mounts_in(s, self.cfg.backups_dir / backup["file"]), str(self.cfg.backups_dir / backup["file"]))
        if not ok:
            self.engine.remove_dirs(loc["path"], os.path.relpath(s["data_base"], loc["path"]), s["image"])
            raise self.Error(f"a restauração dos dados falhou: {out}")
        return True
