"""Reconstrução em máquina limpa: depois de trazer a pasta de dados do painel (backup), recria neste computador o que só existia
no Docker da máquina antiga: bancos, serviços, volumes e aplicações.

Regra de ouro: nunca toca no que já existe. Um container presente é deixado como está, e um volume presente nunca é sobrescrito;
só volumes que não existem recebem o conteúdo do último backup."""
import gzip
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import dbengines
from .area import Area
from .backups import MOMENT, file_sha
from .offsite import item_of, stamp
from .words import count


class _Skip(Exception):
    """O item precisa de algo que só uma pessoa pode fazer (ex.: montar o disco antigo)."""


def restore_panel_file(cfg, src):
    """Troca o banco do painel pelo conteúdo de um backup .sqlite.gz (painel parado). Devolve o caminho da cópia do banco que estava lá, se havia."""
    src, dst = Path(src), cfg.db_path
    if not src.is_file():
        raise ValueError(f"arquivo não encontrado: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".restore")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with gzip.open(src, "rb") as f, os.fdopen(fd, "wb") as g:
            while chunk := f.read(1 << 20):
                g.write(chunk)
        chk = sqlite3.connect(str(tmp))
        try:
            res = chk.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            chk.close()
        if res != "ok":
            raise ValueError(f"o backup está corrompido: {res}")
    except (OSError, EOFError, sqlite3.DatabaseError) as e:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"o backup não pôde ser lido: {e}") from e
    except ValueError:
        tmp.unlink(missing_ok=True)
        raise
    saved = None
    if dst.exists():
        saved = dst.with_name(f"panel.db.antes-da-restauracao-{int(time.time())}")
        old = sqlite3.connect(str(dst))      # cópia pela API do SQLite: leva junto o que ainda está no -wal
        new = sqlite3.connect(str(saved))
        try:
            old.backup(new)
        finally:
            old.close()
            new.close()
        os.chmod(saved, 0o600)
    for ext in ("-wal", "-shm"):
        Path(str(dst) + ext).unlink(missing_ok=True)
    os.replace(tmp, dst)
    return saved


class RebuildMixin(Area):
    rebuild_db_timeout = 180
    rebuild_deploy_timeout = 3600
    _rebuild: Any = None

    # ------------------------------------------------------------------ o que falta
    def rebuild_plan(self) -> list[Any]:
        """Lista o que está cadastrado no painel e não existe neste computador."""
        ok, info = self.engine.available()
        if not ok:
            raise self.Error(f"o Docker não respondeu, então não dá para saber o que falta: {info or 'sem resposta'}", 503)
        volumes = set(self.engine.volumes_with("tb-"))
        here = self.engine.statuses()          # uma pergunta só: com cem aplicações, uma por container levava segundos
        if here is None:
            raise self.Error("o Docker não respondeu, então não dá para saber o que falta", 503)
        items = []
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            if d["container"] not in here:
                has_data = self._data_present(d["volume"], volumes)
                items.append(self._rebuild_item("database", d["id"], d["name"], has_data, self._last_backup("database", d["id"])))
        for s in self.db.q("SELECT * FROM services ORDER BY name"):
            if s["container"] not in here:
                has_data = all(self._data_present(m[0], volumes) for m in self._service_mounts(s))
                items.append(self._rebuild_item("service", s["id"], s["name"], has_data, self._last_backup("service", s["id"])))
        for a in self.db.q("SELECT * FROM apps WHERE current_deployment_id IS NOT NULL ORDER BY name"):
            if not self._app_is_local(a):
                continue
            for v in self.p.apps.volumes(a["id"]):
                if v["volume"] not in volumes:
                    items.append(self._rebuild_item("volume", a["id"], f"{a['slug']}-{v['name']}", False, self._last_backup("volume", a["id"], f"{a['slug']}-{v['name']}")))
            if not a["stopped_at"] and self._app_absent(a, here):
                items.append({"kind": "app", "ref_id": a["id"], "name": a["name"], "action": "publicar de novo o mesmo commit", "backup_at": None, "warning": ""})
        return items

    @staticmethod
    def _rebuild_item(kind, ref_id, name, has_data, backup) -> dict[str, Any]:
        action = "recriar com os dados que já estão no disco" if has_data else "recriar e restaurar o último backup" if backup else "recriar vazio"
        return {"kind": kind, "ref_id": ref_id, "name": name, "action": action, "backup_at": backup["created_at"] if backup and not has_data else None,
                "warning": "" if has_data or backup else "não há backup deste item"}

    @staticmethod
    def _data_present(source, volumes) -> bool:
        """`source` é uma pasta do disco (caminho absoluto) ou um volume do Docker."""
        return Path(source).is_dir() if source.startswith("/") else source in volumes

    @staticmethod
    def _service_mounts(s):
        return json.loads(s["mounts"] or "[]")

    def _last_backups(self, kind) -> dict[Any, Any]:
        """{ref_id: último backup íntegro} de todos de um tipo, com a mesma regra de `_last_backup`."""
        out = {}
        for r in self.db.q("SELECT * FROM backups WHERE kind=? AND status='ok' AND trigger NOT IN ('pre-restore', ?) ORDER BY created_at DESC, id DESC", (kind, MOMENT)):
            if r["ref_id"] not in out and (self.cfg.backups_dir / r["file"]).is_file():
                out[r["ref_id"]] = r
        return out

    def _last_backup(self, kind, ref_id, ref_name=None):
        """Último backup íntegro. Ficam de fora os de "antes de restaurar", que guardam justamente o estado que alguém quis descartar, e os de um momento do passado."""
        for r in self.db.q("SELECT * FROM backups WHERE kind=? AND ref_id=? AND status='ok' AND trigger NOT IN ('pre-restore', ?) ORDER BY created_at DESC, id DESC", (kind, ref_id, MOMENT)):
            if (ref_name is None or r["ref_name"] == ref_name) and (self.cfg.backups_dir / r["file"]).is_file():
                return r
        return None

    def guard_missing_volumes(self, a) -> None:
        """Em máquina nova, publicar antes de restaurar criaria volumes vazios e os dados do backup ficariam esquecidos."""
        vols = self.p.apps.volumes(a["id"]) if a["current_deployment_id"] else []
        if not vols or not self._app_is_local(a):
            return
        existing = set(self.engine.volumes_with(f"tb-vol-{a['slug']}-"))
        lost = [v["name"] for v in vols if v["volume"] not in existing and self._last_backup("volume", a["id"], f"{a['slug']}-{v['name']}")]
        if lost:
            raise self.Error(f"os dados de {', '.join(lost)} não estão neste computador, mas há backup deles; em Backups, use Reconstruir nesta máquina antes de publicar", 409)

    def _local_placements(self, a) -> list[Any]:
        return [pl for pl in self.p.machines.placements(a, persist=False)[0] if not pl["server"]]

    def _app_is_local(self, a) -> bool:
        return bool(self._local_placements(a))

    def _app_absent(self, a, here) -> bool:
        if a["kind"] == "cron":      # tarefa agendada não deixa container no ar: o que conta é ter a imagem
            dep = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],))
            return bool(dep and dep["image"]) and not self.engine.image_exists(dep["image"])
        return any(pl["name"] not in here for pl in self._local_placements(a))

    # ------------------------------------------------------------------ preparação
    def rebuild_prepare(self) -> None:
        """Ajusta o banco do painel ao novo computador: backups que terminaram depois da cópia do painel e pastas que mudaram de lugar."""
        managed = self.cfg.data_dir / "managed-repos"
        for a in self.db.q("SELECT id, repo_url FROM apps WHERE repo_url LIKE '%/managed-repos/%'"):
            here = managed / Path(a["repo_url"]).name
            if not Path(a["repo_url"]).exists() and here.is_dir():
                self.db.x("UPDATE apps SET repo_url=? WHERE id=?", (str(here), a["id"]))
        for r in self.db.q("SELECT * FROM backups WHERE status='running' AND created_at<?", (self.p.started_at,)):      # começaram antes deste painel ligar: ninguém mais vai terminá-los
            path = self.cfg.backups_dir / r["file"]
            if path.is_file():
                self._close(r["id"], path, True)
            else:
                self.db.x("UPDATE backups SET status='failed', note='interrompido' WHERE id=?", (r["id"],))
        self._adopt_backups()

    def _backup_targets(self) -> dict[str, Any]:
        """Começo do nome do arquivo → (tipo, id, nome) de tudo o que tem backup hoje."""
        out = {"panel-painel": ("panel", None, "painel")}
        for kind, table in (("database", "databases"), ("service", "services")):
            out.update({f"{kind}-{r['name']}": (kind, r["id"], r["name"]) for r in self.db.q(f"SELECT id, name FROM {table}")})  # nosec B608 - nomes fixos
        for a in self.db.q("SELECT id, slug FROM apps"):
            for v in self.p.apps.volumes(a["id"]):
                ref = f"{a['slug']}-{v['name']}"
                out[f"volume-{ref}"] = ("volume", a["id"], ref)
        return out

    def adopt_backup(self, path, trigger="manual", note="encontrado na pasta de backups") -> None:
        """Põe na lista um arquivo de backup que está na pasta. Um item que não existe mais entra sem dono: dá para baixar, não para restaurar."""
        item, when = item_of(path.name)
        kind, name = item.split("-", 1)
        kind, ref_id, ref_name = self._backup_targets().get(item, (kind, None, name))
        self.db.x("INSERT INTO backups(kind,ref_id,ref_name,file,size,sha256,status,trigger,created_by,created_at,note) VALUES(?,?,?,?,?,?,'ok',?,'sistema',?,?)",
                  (kind, ref_id, ref_name, path.name, path.stat().st_size, file_sha(path), trigger, stamp(when), note))

    def _adopt_backups(self) -> None:
        """Arquivos de backup que estão na pasta, mas não na lista (foram feitos depois da cópia do banco do painel)."""
        known, targets = {r["file"] for r in self.db.q("SELECT file FROM backups")}, self._backup_targets()
        for f in self.cfg.backups_dir.glob("*.*"):
            key = item_of(f.name)
            if key and f.name not in known and key[0] in targets and key[0] != "panel-painel" and self._readable(f):
                self.adopt_backup(f)

    @staticmethod
    def _readable(f) -> bool:
        if not f.name.endswith(".gz"):
            return f.stat().st_size > 0
        try:
            with gzip.open(f, "rb") as g:
                while g.read(1 << 20):
                    pass
            return True
        except (OSError, EOFError):
            return False

    # ------------------------------------------------------------------ execução
    def rebuild_status(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        st = self._rebuild
        if st and st["running"]:
            return {"running": True, "missing": [], "steps": st["steps"]}
        return {"running": False, "missing": self.rebuild_plan(), "steps": st["steps"] if st else []}

    def rebuild_start(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        with self.p._mu:
            if self._rebuild and self._rebuild["running"]:
                raise self.Error("a reconstrução já está em andamento", 409)
            self._rebuild = {"running": True, "steps": []}
        t = threading.Thread(target=self.rebuild_run, args=(actor["username"],), daemon=True, name="rebuild")
        t.start()
        self.p.threads.append(t)
        return {"ok": True}

    def rebuild_run(self, user, log=lambda step: None):
        """Bancos e serviços primeiro, depois volumes e por fim as aplicações, uma de cada vez. Um item que falha não impede os outros."""
        st: dict[str, Any] = {"running": True, "steps": []}
        self._rebuild = st
        try:
            self.engine.ensure_network()
            self.rebuild_prepare()
            st["steps"] = [{**i, "status": "waiting", "detail": ""} for i in self.rebuild_plan()]
            self.db.audit(user, "reconstrucao.iniciada", "", f"{len(st['steps'])} item(ns)")
            for step in st["steps"]:
                step["status"] = "running"
                try:
                    step["detail"] = getattr(self, f"_rebuild_{step['kind']}")(step["ref_id"], step["name"], user)
                    step["status"] = "ok"
                except _Skip as e:
                    step.update(status="manual", detail=str(e))
                except Exception as e:  # noqa: BLE001
                    step.update(status="failed", detail=str(e)[-600:])
                log(step)
            bad = [s for s in st["steps"] if s["status"] != "ok"]
            self.db.audit(user, "reconstrucao.concluida", "", f"{len(st['steps']) - len(bad)} ok, {len(bad)} com pendência")
        except Exception as e:  # noqa: BLE001
            step = {"kind": "app", "ref_id": None, "name": "preparação", "action": "", "status": "failed", "detail": str(e)[-600:]}
            st["steps"].append(step)
            log(step)
        finally:
            st["running"] = False
        self.rebuild_alert()
        return st["steps"]

    def rebuild_alert(self) -> None:
        """Avisa quando o painel conhece coisas que não existem nesta máquina (sinal de que ela é nova)."""
        try:
            missing = self.rebuild_plan()
        except self.Error:
            return
        n = len(missing)
        self.p.monitoring.set_alert("backup.rebuild", bool(n), "warning", "Faltam itens nesta máquina",
                       f"{count(n, 'item cadastrado no painel não existe', 'itens cadastrados no painel não existem')} neste computador. Em Backups, use Reconstruir nesta máquina." if n else "")

    def _checked_file(self, b):
        path = self.cfg.backups_dir / b["file"]
        if file_sha(path) != b["sha256"]:
            raise self.Error(f"o arquivo {b['file']} está corrompido (checksum diferente)")
        return path

    def _rebuild_disk(self, data_base) -> None:
        """Dados num disco escolhido pelo usuário não fazem parte do backup do painel: a pasta precisa estar no lugar."""
        if data_base and not Path(data_base).is_dir():
            raise _Skip(f"os dados ficam em {data_base}, que não existe aqui; monte o disco ou copie a pasta e tente de novo")

    def _rebuild_database(self, did, name, user) -> str:
        d = self.db.one("SELECT * FROM databases WHERE id=?", (did,))
        backup, fresh = self._last_backup("database", did), not self._data_present(d["volume"], set(self.engine.volumes_with("tb-")))
        path = self._checked_file(backup) if fresh and backup else None
        if d["volume"].startswith("/") and fresh:
            loc = self.db.one("SELECT path FROM storage_locations WHERE id=?", (d["storage_id"],))
            if not loc or not Path(loc["path"]).is_dir():
                raise _Skip(f"o disco em {loc['path'] if loc else d['data_base']} não existe aqui; monte o disco e tente de novo")
            ok, out = self.engine.ensure_dirs(loc["path"], self.p.data.database_dirs(d, loc["path"]), d["image"])
            if not ok:
                raise self.Error(f"não consegui criar a pasta de dados: {out}")
        was_stopped = d["status"] == "stopped"
        try:
            if fresh:
                self.p.data.pitr_new_cluster(d)
            self.p.data.database_action({"username": user, "role": "admin"}, did, "start")
            self._wait_db(d)
            if path:
                ok, out = self.load_database_backup(d, path)
                if not ok:
                    raise self.Error(f"o banco subiu, mas a restauração falhou: {out}")
        except self.Error:
            if fresh:      # sem isso, a próxima tentativa acharia um banco vazio e o trataria como pronto
                self.engine.stop(d["container"])
                if d["volume"].startswith("/"):
                    self.engine.remove_dirs(loc["path"], os.path.relpath(d["data_base"], loc["path"]), d["image"])
                else:
                    self.engine.remove_volume(d["volume"])
            raise
        if was_stopped:
            self.p.data.database_action({"username": user, "role": "admin"}, did, "stop")
        return f"restaurado de {backup['file']}" if path else "criado vazio: não havia backup" if fresh else "recriado com os dados do disco"

    def _wait_db(self, d, timeout=0) -> None:
        end = time.time() + (timeout or self.rebuild_db_timeout)
        while time.time() < end:
            ok, out = self.engine.exec(d["container"], dbengines.ready_command(d), timeout=20)
            if ok:
                return
            time.sleep(1)
        raise self.Error(f"o banco não ficou pronto: {out[-200:]}")

    def _rebuild_service(self, sid, name, user) -> str:
        s = self.db.one("SELECT * FROM services WHERE id=?", (sid,))
        backup, volumes = self._last_backup("service", sid), set(self.engine.volumes_with("tb-"))
        if s["data_base"] and not Path(s["data_base"]).is_dir() and backup:
            self._checked_file(backup)
            if self.rebuild_service_folders(s, backup):
                self.p.catalog.service_action({"username": user, "role": "admin"}, sid, "start")
                return f"restaurado de {backup['file']}"
        self._rebuild_disk(s["data_base"])
        named = [m[0] for m in self._service_mounts(s) if not m[0].startswith("/")]
        fresh = bool(named) and named[0] not in volumes
        if fresh and backup:
            self._checked_file(backup)
            ok, out = self.engine.restore_volume(named[0], str(self.cfg.backups_dir), backup["file"])
            if not ok:
                self.engine.remove_volume(named[0])
                raise self.Error(f"a restauração dos dados falhou: {out}")
        self.p.catalog.service_action({"username": user, "role": "admin"}, sid, "start")
        return f"restaurado de {backup['file']}" if fresh and backup else "criado vazio: não havia backup" if fresh else "recriado"

    def _rebuild_volume(self, app_id, name, user) -> str:
        slug = self.p.apps.get_app(app_id)["slug"]
        backup = self._last_backup("volume", app_id, name)
        if not backup:
            raise _Skip("não há backup deste volume; a aplicação vai criar um vazio")
        self._checked_file(backup)
        volume = f"tb-vol-{slug}-{name[len(slug) + 1:]}"
        ok, out = self.engine.restore_volume(volume, str(self.cfg.backups_dir), backup["file"])
        if not ok:
            self.engine.remove_volume(volume)
            raise self.Error(f"a restauração falhou: {out}")
        return f"restaurado de {backup['file']}"

    def _rebuild_app(self, app_id, name, user) -> str:
        a = self.p.apps.get_app(app_id)
        broken = [s["name"] for s in self._rebuild["steps"] if self._app_needs(a, s)]
        if broken:
            raise _Skip(f"não publiquei porque os dados não voltaram: {', '.join(broken)}")
        dep = self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (a["current_deployment_id"],))
        did = self.p.deploys.start_deploy(user, app_id, "manual", sha=dep["commit_sha"] or None, direct=True)
        end = time.time() + self.rebuild_deploy_timeout
        while time.time() < end:
            d = self.db.one("SELECT status, note, approval, finished_at FROM deployments WHERE id=?", (did,))
            if d["approval"] == "pending":
                raise _Skip("a publicação espera a sua aprovação na página da aplicação")
            if d["finished_at"]:
                break
            time.sleep(0.5)
        if d["status"] != "success":
            raise self.Error(d["note"] or f"a publicação terminou como {d['status']}")
        return f"publicado o commit {(dep['commit_sha'] or '')[:7]}"

    def _app_needs(self, a, step) -> bool:
        """Este item não voltou e a aplicação depende dele? (volume sem backup não impede: a aplicação cria um vazio)"""
        if step["kind"] == "volume":
            return step["status"] == "failed" and step["ref_id"] == a["id"]
        return step["kind"] == "database" and step["status"] in ("failed", "manual") and bool(self.db.one("SELECT 1 FROM app_databases WHERE app_id=? AND database_id=?", (a["id"], step["ref_id"])))
