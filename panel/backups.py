"""Backups: bancos de dados (agendados, com retenção e restauração), volumes das aplicações e o próprio banco do painel."""
import gzip
import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import dbengines
from .area import Area
from .appfacts import AppFacts
from .words import count


def file_sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


AUTO_TRIGGERS = ("pre-deploy", "pre-rollback", "pre-restore", "pre-update")  # feitos sozinhos antes de uma mudança
MOMENT = "pitr"  # o estado de um minuto escolhido no passado (pitr.py): não conta como o último backup do banco
KEEP_AUTO = 20  # quantos desses ficam por banco ou volume; sem limite, cada publicação ocuparia mais disco para sempre


class BackupsMixin(Area):
    # ------------------------------------------------------------------ núcleo
    def _slot(self, kind, ref_id, ref_name, trigger, user, ext) -> tuple[Any, Any]:
        ts = time.strftime("%Y%m%d-%H%M%S")
        name = re.sub(r"[^a-z0-9-]", "-", ref_name.lower())
        # o número sorteado no final separa dois pedidos no mesmo milissegundo, inclusive em processos diferentes:
        # o backup de segurança "pre-restore" nunca pode sobrescrever o arquivo que está sendo restaurado
        fname = f"{kind}-{name}-{ts}-{int(time.time() * 1000) % 1000:03d}-{secrets.randbelow(10 ** 8):08d}.{ext}"
        bid = self.db.x("INSERT INTO backups(kind,ref_id,ref_name,file,status,trigger,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (kind, ref_id, ref_name, fname, "running", trigger, user, time.time()))
        return bid, self.cfg.backups_dir / fname

    def _close(self, bid, path, ok, note=""):
        if ok and Path(path).exists():
            os.chmod(path, 0o600)
            self.db.x("UPDATE backups SET status='ok', size=?, sha256=?, note=? WHERE id=?", (Path(path).stat().st_size, file_sha(path), note, bid))
        else:
            Path(path).unlink(missing_ok=True)
            self.db.x("UPDATE backups SET status='failed', note=? WHERE id=?", (note[:400], bid))
        row = self.db.one("SELECT * FROM backups WHERE id=?", (bid,))
        about = f"backup:{row['kind']}:{row['ref_id']}:{row['ref_name']}"
        if ok:
            self.p.notifier.settled(about)
        else:
            self.p.notifier.send("backup.failed", f"Backup de {row['ref_name']} falhou", note[:400], link="#/backups", about=about)
        return row

    def prune_backups(self, kind, ref_id, keep, ref_name=None, triggers=("manual", "schedule")) -> None:
        marks = ",".join("?" * len(triggers))
        rows = self.db.q(f"SELECT id,file FROM backups WHERE kind=? AND ref_id IS ? AND (? IS NULL OR ref_name=?) AND status='ok' AND trigger IN ({marks}) ORDER BY created_at DESC, id DESC",  # nosec B608 - só marcadores "?"
                         (kind, ref_id, ref_name, ref_name, *triggers))
        for r in rows[max(keep, 1):]:
            (self.cfg.backups_dir / r["file"]).unlink(missing_ok=True)
            self.db.x("DELETE FROM backups WHERE id=?", (r["id"],))

    # ------------------------------------------------------------------ bancos de dados
    def load_database_backup(self, d, path, rename=None):
        """Carrega um arquivo de backup no banco, que precisa estar no ar."""
        if d["engine"] != "redis":
            return self.engine.restore_from_file(d["container"], dbengines.restore_command(d, rename), path)
        self.engine.halt(d["container"])
        ok, out = self.engine.cp_to(d["container"], path, "/data/dump.rdb")
        self.engine.resume(d["container"])
        return ok, out

    def _backup_db(self, d, trigger, user):
        ext = dbengines.DB_ENGINES[d["engine"]]["ext"]
        bid, path = self._slot("database", d["id"], d["name"], trigger, user, ext)
        try:
            if d["engine"] == "redis":
                ok, out = self.engine.exec(d["container"], ["redis-cli", "SAVE"])
                if ok and "OK" in out:
                    ok, out = self.engine.cp_from(d["container"], "/data/dump.rdb", path)
                else:
                    ok = False
            else:
                ok, out = self.engine.dump_to_file(d["container"], dbengines.dump_command(d), path)
        except Exception as e:  # noqa: BLE001
            ok, out = False, str(e)
        row = self._close(bid, path, ok, "" if ok else out)
        if ok:
            if trigger != MOMENT:
                self.db.x("UPDATE databases SET last_backup_at=? WHERE id=?", (time.time(), d["id"]))
            self.db.audit(user, "backup.banco", d["name"], f"{row['file']} ({trigger})")
        return row

    def backup_database(self, actor, db_id):
        self.require(actor, "dev")
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise self.Error("banco não encontrado", 404)
        row = self._backup_db(d, "manual", actor["username"])
        if row["status"] != "ok":
            raise self.Error(f"backup falhou: {row['note']}", 500)
        self.prune_backups("database", db_id, d["backup_keep"])
        return row

    def set_backup_policy(self, actor, db_id, every_h, keep) -> None:
        self.require(actor, "dev")
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise self.Error("banco não encontrado", 404)
        try:
            every_h, keep = int(every_h), int(keep)
        except (TypeError, ValueError):
            raise self.Error("valores inválidos")
        if not (0 <= every_h <= 24 * 30) or not (1 <= keep <= 90):
            raise self.Error("intervalo: 0 (desligado) a 720 horas; manter: 1 a 90 backups")
        self.db.x("UPDATE databases SET backup_every_h=?, backup_keep=? WHERE id=?", (every_h, keep, db_id))
        self.db.audit(actor["username"], "backup.politica", d["name"], f"a cada {every_h}h, manter {keep}")

    # ------------------------------------------------------------------ volumes e painel
    def backup_volumes_of(self, a, trigger, user) -> list[Any]:
        """Volumes que ainda não existem ficam de fora: copiar um volume ausente faria o Docker criar um vazio."""
        rows, existing = [], set(self.engine.volumes_with(f"tb-vol-{a['slug']}-"))
        for v in self.p.apps.volumes(a["id"]):
            if v["volume"] not in existing:
                continue
            bid, path = self._slot("volume", a["id"], f"{a['slug']}-{v['name']}", trigger, user, "tar.gz")
            ok, out = self.engine.backup_volume(v["volume"], str(self.cfg.backups_dir), path.name)
            rows.append(self._close(bid, path, ok, out))
        return rows

    def backup_volumes(self, actor, app_id) -> list[Any]:
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        rows = self.backup_volumes_of(a, "manual", actor["username"])
        if not rows:
            raise self.Error("a aplicação ainda não tem volumes com dados neste computador", 409)
        bad = [r for r in rows if r["status"] != "ok"]
        if bad:
            raise self.Error(f"backup falhou: {bad[0]['note']}", 500)
        self.db.audit(actor["username"], "backup.volumes", a["name"], count(len(rows), "volume", "volumes"))
        return rows

    def backup_app_data(self, a, trigger, user, log=lambda m: None, why="") -> int:
        """Bancos vinculados + volumes da aplicação (antes de uma publicação ou rollback). Falha de qualquer um aborta.
        `why` aparece na lista de backups, para saber qual deles restaurar."""
        n = 0

        def done(row) -> None:
            self.db.x("UPDATE backups SET note=? WHERE id=?", (why, row["id"]))
            self.prune_backups(row["kind"], row["ref_id"], KEEP_AUTO, row["ref_name"], AUTO_TRIGGERS)
        for d in self.db.q("SELECT d.* FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (a["id"],)):
            row = self._backup_db(d, trigger, user)
            log(f"banco {d['name']}: {row['file']} ({row['size']} bytes)" if row["status"] == "ok" else f"banco {d['name']}: FALHOU — {row['note']}")
            if row["status"] != "ok":
                raise self.Error(f"backup do banco {d['name']} falhou: {row['note']}")
            done(row)
            n += 1
        for row in self.backup_volumes_of(a, trigger, user):
            log(f"volume {row['ref_name']}: {row['file']}" if row["status"] == "ok" else f"volume {row['ref_name']}: FALHOU — {row['note']}")
            if row["status"] != "ok":
                raise self.Error(f"backup do volume {row['ref_name']} falhou: {row['note']}")
            done(row)
            n += 1
        return n

    def backup_panel(self, actor_name="sistema", trigger="schedule"):
        """Cópia consistente do banco do painel (SQLite). Contém segredos: o arquivo fica com permissão 0600."""
        bid, path = self._slot("panel", None, "painel", trigger, actor_name, "sqlite.gz")
        tmp = Path(str(path) + ".tmp")
        try:
            dst = sqlite3.connect(str(tmp))
            with self.db.lock:
                self.db.conn.backup(dst)
            dst.close()
            with open(tmp, "rb") as f, gzip.open(path, "wb") as g:
                shutil.copyfileobj(f, g, 1 << 20)
            ok, note = True, ""
        except Exception as e:  # noqa: BLE001
            ok, note = False, str(e)
        tmp.unlink(missing_ok=True)
        row = self._close(bid, path, ok, note)
        if ok:
            self._copy_panel_backup(path)
            self.db.set_setting("panel_last_backup", str(time.time()))
            self.prune_backups("panel", None, int(self.db.setting("panel_backup_keep") or 7))
        return row

    def _copy_panel_backup(self, path) -> None:
        """Copia o backup para a pasta externa configurada (disco/rede montado), confere o hash e mantém só os mais recentes."""
        dest = self.db.setting("panel_backup_copy_to")
        if not dest:
            return
        try:
            d = Path(dest)
            d.mkdir(parents=True, exist_ok=True)
            target = d / Path(path).name
            shutil.copyfile(path, target)
            os.chmod(target, 0o600)
            h = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
            if h(path) != h(target):
                raise OSError("a cópia não confere com o original")
            keep = int(self.db.setting("panel_backup_keep") or 7)
            for old in sorted(d.glob("*.sqlite.gz"), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]:
                old.unlink(missing_ok=True)
            self.p.monitoring.set_alert("backup.copy_failed", False, "warning", "Cópia externa do backup do painel", "")
        except OSError as e:
            self.p.monitoring.set_alert("backup.copy_failed", True, "warning", "Cópia externa do backup do painel falhou", f"{dest}: {e}")

    def backup_panel_now(self, actor):
        self.require(actor, "admin")
        row = self.backup_panel(actor["username"], "manual")
        if row["status"] != "ok":
            raise self.Error(f"backup falhou: {row['note']}", 500)
        self.db.audit(actor["username"], "backup.painel", row["file"])
        return row

    # ------------------------------------------------------------------ listar, baixar, apagar
    def backups(self, kind=None, ref_id=None, limit=100) -> list[Any]:
        q, args = "SELECT * FROM backups", []
        cond = []
        if kind:
            cond.append("kind=?"); args.append(kind)
        if ref_id is not None:
            cond.append("ref_id=?"); args.append(ref_id)
        if cond:
            q += " WHERE " + " AND ".join(cond)
        rows = self.db.q(q + " ORDER BY id DESC LIMIT ?", (*args, limit))
        for r in rows:
            r["exists"] = (self.cfg.backups_dir / r["file"]).exists()
        self.p.deploys._mark_gone(rows)
        return rows

    def backups_size(self):
        return self.db.one("SELECT COALESCE(SUM(size),0) s FROM backups WHERE status='ok'")["s"]

    def backup_overview(self) -> dict[str, Any]:
        dbs = []
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            last = self.db.one("SELECT id,created_at,size FROM backups WHERE kind='database' AND ref_id=? AND status='ok' AND trigger<>? ORDER BY id DESC LIMIT 1", (d["id"], MOMENT))
            dbs.append({"id": d["id"], "name": d["name"], "engine": d["engine"], "every_h": d["backup_every_h"], "keep": d["backup_keep"], "last": last, "pitr_days": d["pitr_days"],
                        "count": len(self.db.q("SELECT id FROM backups WHERE kind='database' AND ref_id=? AND status='ok'", (d["id"],)))})
        rows = self.db.q("SELECT * FROM apps ORDER BY name")
        facts, last = AppFacts(self.db, rows), self._last_backups("volume")
        apps = [{"id": a["id"], "name": a["name"], "volumes": facts.volumes(a), "before_deploy": bool(a["backup_before_deploy"]), "last": last.get(a["id"], {}).get("created_at")} for a in rows]
        services = []
        for s in self.services_with_data():
            last, folders = self._last_backup("service", s["id"]), self._service_folders(s)
            services.append({"id": s["id"], "name": s["name"], "title": s["title"], "every_h": s["backup_every_h"], "keep": s["backup_keep"], "last": last["created_at"] if last else None,
                             "copied": [dst for _, dst, copy in folders if copy], "left_out": [dst for _, dst, copy in folders if not copy]})
        panel = {"last": float(self.db.setting("panel_last_backup") or 0) or None, "every_h": int(self.db.setting("panel_backup_every_h") or 24), "keep": int(self.db.setting("panel_backup_keep") or 7)}
        return {"databases": dbs, "apps": apps, "services": services, "vault": self.p.vaults.vault_backup_row(), "volumes": self.volume_backup_policy(), "panel": panel, "total_bytes": self.backups_size(), "restore": self.restore_test_view()}

    def backup_file(self, actor, bid) -> tuple[Any, Any]:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM backups WHERE id=? AND status='ok'", (bid,))
        p = self.cfg.backups_dir / r["file"] if r else None
        if not p or not p.exists():
            raise self.Error("backup não encontrado", 404)
        self.db.audit(actor["username"], "backup.baixado", r["file"])
        return p, r

    def delete_backup(self, actor, bid) -> None:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM backups WHERE id=?", (bid,))
        if not r:
            raise self.Error("backup não encontrado", 404)
        (self.cfg.backups_dir / r["file"]).unlink(missing_ok=True)
        self.db.x("DELETE FROM backups WHERE id=?", (bid,))
        self.db.audit(actor["username"], "backup.removido", r["file"])

    def set_panel_backup_policy(self, actor, every_h, keep) -> None:
        self.require(actor, "admin")
        try:
            every_h, keep = int(every_h), int(keep)
        except (TypeError, ValueError):
            raise self.Error("valores inválidos")
        if not (0 <= every_h <= 720) or not (1 <= keep <= 90):
            raise self.Error("intervalo: 0 a 720 horas; manter: 1 a 90")
        self.db.set_setting("panel_backup_every_h", str(every_h))
        self.db.set_setting("panel_backup_keep", str(keep))
        self.db.audit(actor["username"], "backup.politica", "painel", f"a cada {every_h}h, manter {keep}")

    # ------------------------------------------------------------------ restauração
    def restore_backup(self, actor, bid, confirm, target=0) -> dict[str, Any]:
        """Restaura banco ou volume. Exige admin e a digitação do nome do alvo; antes cria um backup de segurança do estado atual.
        `target`: outro banco do mesmo tipo, para quando o do backup foi removido."""
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM backups WHERE id=? AND status='ok'", (bid,))
        if not r:
            raise self.Error("backup não encontrado", 404)
        if r["kind"] == "panel":
            raise self.Error("o banco do painel é restaurado com o painel parado: python -m panel restore-panel ARQUIVO", 409)
        path = self.cfg.backups_dir / r["file"]
        if not path.exists():
            raise self.Error("arquivo do backup não existe mais no disco", 404)
        if file_sha(path) != r["sha256"]:
            raise self.Error("o arquivo do backup foi alterado ou está corrompido (checksum diferente); restauração abortada", 409)
        d, rename = self.p.deploys._restore_target(r, path, target) if r["kind"] == "database" else (None, None)
        name = d["name"] if d else r["ref_name"]
        if confirm != name:
            raise self.Error(f"para confirmar, informe o nome do destino: {name}", 400)
        user = actor["username"]
        if d:
            return self._restore_database(d, r, path, rename, user)
        if r["kind"] == "service":
            return self.restore_service(r, user)
        return self._restore_app_volume(r, user)

    def _swap_content(self, d, user, load) -> tuple[Any, Any]:
        """Guarda uma cópia do que o banco tem e troca o conteúdo com `load()`. PostgreSQL troca o banco inteiro no fim, e o Redis para enquanto
        recebe o arquivo; nos outros, quem grava precisa parar. Devolve (cópia de segurança, quem não voltou ao ar)."""
        apps = self.db.q("SELECT a.* FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (d["id"],)) if d["engine"] in dbengines.LIVE_RESTORE else []
        undone = False
        with self.p.deploys.paused(apps) as lost:
            safety = self._backup_db(d, "pre-restore", user)
            if safety["status"] != "ok":
                raise self.Error(f"não foi possível criar o backup de segurança, então nada mudou: {safety['note']}", 500)
            ok, out = load()
            if not ok and d["engine"] != "postgres":
                undone = self.load_database_backup(d, self.cfg.backups_dir / safety["file"])[0]
        if not ok:
            kept = "Os dados de antes foram mantidos." if undone or d["engine"] == "postgres" else f"O estado anterior está no backup #{safety['id']}."
            raise self.Error(f"o banco recusou o arquivo: {out.strip()[-500:]}. {kept}", 500)
        return safety, lost

    def _restore_database(self, d, r, path, rename, user) -> dict[str, Any]:
        try:
            safety, lost = self._swap_content(d, user, lambda: self.load_database_backup(d, path, rename))
        except self.Error as e:
            self.db.audit(user, "backup.restaurado", d["name"], f"{r['file']} falhou")
            raise self.Error(f"restauração falhou: {e}", e.status) from None
        self.db.audit(user, "backup.restaurado", d["name"], f"{r['file']} ok=True")
        self.p.notifier.send("backup.restored", f"Banco {d['name']} restaurado", f"origem: {r['file']} · backup de segurança #{safety['id']}")
        return self._restored(safety, lost)

    def _restore_app_volume(self, r, user) -> dict[str, Any]:
        a = self.db.one("SELECT * FROM apps WHERE id=?", (r["ref_id"],))
        if not a or not r["ref_name"].startswith(a["slug"] + "-"):
            raise self.Error("a aplicação deste backup não existe mais", 404)
        vname = r["ref_name"][len(a["slug"]) + 1:]
        vol = next((v for v in self.p.apps.volumes(a["id"]) if v["name"] == vname), None)
        if not vol:
            raise self.Error("o volume deste backup não existe mais na aplicação", 404)
        folder = str(self.cfg.backups_dir)
        with self.p.deploys.paused([a], vol["volume"]) as lost:
            bid, path = self._slot("volume", a["id"], r["ref_name"], "pre-restore", user, "tar.gz")
            ok, out = self.engine.backup_volume(vol["volume"], folder, path.name)
            safety = self._close(bid, path, ok, out)
            if safety["status"] != "ok":
                raise self.Error(f"não foi possível criar o backup de segurança antes de restaurar: {safety['note']}", 500)
            ok, out = self.engine.restore_volume(vol["volume"], folder, r["file"])
            undone = ok or self.engine.restore_volume(vol["volume"], folder, safety["file"])[0]      # pela metade, o banco não abriria
        self.db.audit(user, "backup.restaurado", r["ref_name"], f"{r['file']} ok={ok}")
        if not ok:
            raise self.Error(f"restauração falhou: {out}. " + ("Os dados de antes foram mantidos." if undone else f"O estado anterior está no backup #{safety['id']}."), 500)
        return self._restored(safety, lost)

    def _restored(self, safety, lost) -> dict[str, Any]:
        if lost:
            raise self.Error(f"os dados foram trocados, mas não voltou ao ar: {'; '.join(lost)}. O estado anterior está no backup #{safety['id']}.", 502)
        return {"ok": True, "safety_backup": safety["id"]}

    # ------------------------------------------------------------------ agendador
    def set_volume_backup_policy(self, actor, every_h, keep) -> None:
        self.require(actor, "admin")
        try:
            every_h, keep = int(every_h), int(keep)
        except (TypeError, ValueError):
            raise self.Error("valores inválidos")
        if not (0 <= every_h <= 24 * 30) or not (1 <= keep <= 90):
            raise self.Error("intervalo: 0 (desligado) a 720 horas; manter: 1 a 90 backups")
        self.db.set_setting("volumes_backup_every_h", str(every_h))
        self.db.set_setting("volumes_backup_keep", str(keep))
        self.db.audit(actor["username"], "backup.politica", "volumes", f"a cada {every_h}h, manter {keep}")

    def volume_backup_policy(self) -> dict[str, Any]:
        return {"every_h": int(self.db.setting("volumes_backup_every_h") or 24), "keep": int(self.db.setting("volumes_backup_keep") or 3)}

    def backup_volumes_tick(self, now) -> None:
        pol = self.volume_backup_policy()
        if not pol["every_h"] or now - float(self.db.setting("volumes_last_backup") or 0) < pol["every_h"] * 3600:
            return
        self.db.set_setting("volumes_last_backup", str(now))
        for a in self.db.q("SELECT * FROM apps WHERE id IN (SELECT app_id FROM app_volumes) AND current_deployment_id IS NOT NULL"):
            if a["id"] in self.p._running:      # o pipeline está mexendo nestes containers; fica para a próxima
                continue
            for name in {r["ref_name"] for r in self.backup_volumes_of(a, "schedule", "sistema")}:
                self.prune_backups("volume", a["id"], pol["keep"], name)

    def backup_tick(self) -> None:
        now = time.time()
        for d in self.db.q("SELECT * FROM databases WHERE backup_every_h>0 AND status='running'"):
            if now - (d["last_backup_at"] or 0) >= d["backup_every_h"] * 3600 and self.engine.status(d["container"]) != "absent":
                self._backup_db(d, "schedule", "sistema")
                self.prune_backups("database", d["id"], d["backup_keep"])
                self.db.x("UPDATE databases SET last_backup_at=? WHERE id=?", (time.time(), d["id"]))  # evita insistir a cada minuto se falhar
        self.backup_volumes_tick(now)
        self.services_backup_tick(now)
        every = int(self.db.setting("panel_backup_every_h") or 24)
        if every > 0 and now - float(self.db.setting("panel_last_backup") or 0) >= every * 3600:
            self.backup_panel()
