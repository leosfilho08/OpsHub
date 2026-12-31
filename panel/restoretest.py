"""Teste de restauração: um backup que nunca foi restaurado é só uma esperança.

De tempos em tempos, o último backup de cada item é aberto de verdade. O de um banco é restaurado em um banco de ensaio, vazio e isolado,
que depois é apagado; os de pastas são lidos até o último arquivo. Nada do que está no ar é tocado. Se a cópia fora do servidor está
ligada, o teste usa o arquivo de lá, e assim confere também a senha e o caminho de volta."""
import gzip
import json
import re
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from . import dbengines
from .area import Area
from .backups import file_sha
from .enginecopies import LIST
from .offsite import SENT, download
from .offsite.crypt import CryptError
from .offsite.stores import StoreError
from .vault import VaultError
from .words import count

DAY = 86400
CHOICES = (0, 7, 30)              # desligado, toda semana, todo mês
FIRST_AFTER = DAY                 # quem acabou de instalar ainda está mexendo; o primeiro teste espera um dia
KEEP = 12                         # resultados guardados de cada item
TRIAL = "tb-ensaio"
ALERT = "backup.restore_test:"


class RestoreTestMixin(Area):
    _restoring: Any = None             # o que está sendo testado agora
    _restore_cleaned = False      # as sobras de antes de o painel reiniciar já foram apagadas?
    trial_timeout = 180

    def restore_test_every(self) -> int:
        value = self.db.setting("restore_test_every_d")
        return int(value) if value else 30

    def restore_test_policy(self, actor, every_d) -> None:
        self.require(actor, "admin")
        if every_d not in CHOICES:
            raise self.Error("escolha toda semana, todo mês ou desligado")
        self.db.set_setting("restore_test_every_d", str(every_d))
        self.db.audit(actor["username"], "backup.teste_automatico", "", f"a cada {every_d} dias" if every_d else "desligado")

    def restore_test_cleanup(self) -> None:
        """Um painel que parou no meio de um teste deixa para trás o banco de ensaio e a pasta temporária."""
        for folder in self.cfg.data_dir.glob("ensaio-*"):
            shutil.rmtree(folder, ignore_errors=True)
        if self.engine.available()[0]:
            self.engine.drop_trial()

    def restore_test_view(self) -> dict[str, Any]:
        items = self._restore_items()
        return {"every_d": self.restore_test_every(), "running": (self._restoring or {}).get("name", ""), "total": len(items),
                "items": [{"kind": b["kind"], "ref_id": b["ref_id"], "name": b["ref_name"], **test} for b, test in items if test]}

    # ------------------------------------------------------------------ o que testar
    def _restore_items(self) -> list[Any]:
        """O último backup de cada item que ainda existe, com o último teste: [(backup, teste ou None)]."""
        marks, out = ",".join("?" * len(SENT)), []
        rows = self.db.q(f"SELECT * FROM backups WHERE id IN (SELECT MAX(id) FROM backups WHERE status='ok' AND trigger IN ({marks}) GROUP BY kind, ref_id, ref_name)", SENT)  # nosec B608 - só marcadores "?"
        table = {"database": "databases", "service": "services", "volume": "apps"}
        for r in rows:
            if r["kind"] != "panel" and not self.db.one(f"SELECT 1 FROM {table[r['kind']]} WHERE id=?", (r["ref_id"],)):  # nosec B608 - nome vindo do dicionário acima
                continue
            if r["offsite_at"] or (self.cfg.backups_dir / r["file"]).is_file():
                out.append((r, self.last_restore_test(r["kind"], r["ref_id"], r["ref_name"])))
        return out

    def last_restore_test(self, kind, ref_id, ref_name):
        return self.db.one("SELECT ok, detail, outside, at FROM restore_tests WHERE kind=? AND ref_id IS ? AND ref_name=? ORDER BY id DESC LIMIT 1", (kind, ref_id, ref_name))

    def restore_test_tick(self) -> bool | None:
        """Um item por vez, e nunca durante um deploy: o teste não pode atrapalhar quem está trabalhando."""
        every, now = self.restore_test_every(), time.time()
        if self._restoring or any(j["running"] for j in list(self.p._pitr_jobs.values())):      # a limpeza apagaria o banco de ensaio da volta ao minuto
            return None
        if not self._restore_cleaned:
            self._restore_cleaned = True
            self.restore_test_cleanup()
        if not every or self.p._running:
            return None
        items = self._restore_items()
        names = {ALERT + self._restore_key(b) for b, _ in items}
        for a in self.db.q("SELECT key FROM alerts WHERE resolved_at IS NULL AND key LIKE ?", (ALERT + "%",)):
            if a["key"] not in names:                 # o item foi removido
                self.p.monitoring.set_alert(a["key"], False)
        for b, last in items:
            first = self.db.one("SELECT MIN(created_at) at FROM backups WHERE kind=? AND ref_id IS ? AND ref_name=?", (b["kind"], b["ref_id"], b["ref_name"]))["at"]
            if now - last["at"] >= every * DAY if last else now - first >= FIRST_AFTER:
                return self._restore_test_start([b], "sistema")
        return None

    def restore_test_now(self, actor, d) -> dict[str, Any]:
        """Testa um item ou, sem dizer qual, todos."""
        self.require(actor, "admin")
        items = [b for b, _ in self._restore_items() if not d.get("kind") or (b["kind"] == d["kind"] and (b["ref_id"] == d.get("ref_id")) and d.get("name") in (None, "", b["ref_name"]))]
        if not items:
            raise self.Error("ainda não há backup para testar; faça um primeiro", 409)
        if not self._restore_test_start(items, actor["username"]):
            raise self.Error("já há um teste em andamento; espere terminar", 409)
        self.db.audit(actor["username"], "backup.teste", ", ".join(b["ref_name"] for b in items)[:200])
        return {"ok": True}

    def _restore_test_start(self, items, user) -> bool:
        with self.p._mu:
            if self._restoring:
                return False
            self._restoring = {"name": items[0]["ref_name"]}

        def run() -> None:
            try:
                for b in items:
                    self._restoring["name"] = b["ref_name"]
                    self.restore_test(b, user)
            finally:
                self._restoring = None
        t = threading.Thread(target=run, daemon=True, name="restore-test")
        t.start()
        self.p.threads.append(t)
        return True

    # ------------------------------------------------------------------ testar
    @staticmethod
    def _restore_key(b) -> str:
        return f"{b['kind']}:{b['ref_name']}"

    def restore_test(self, b, user="sistema") -> tuple[bool, Any]:
        started, outside = time.time(), bool(b["offsite_at"] and self.offsite_config())
        try:
            with tempfile.TemporaryDirectory(dir=self.cfg.data_dir, prefix="ensaio-") as tmp:
                ok, detail = True, getattr(self, f"_trial_{b['kind']}")(b, self._trial_file(b, outside, Path(tmp)), Path(tmp))
        except (self.Error, StoreError, CryptError, VaultError, OSError, EOFError, ValueError, tarfile.TarError, sqlite3.Error) as e:
            ok, detail = False, str(e)[:400] or type(e).__name__
        self.db.x("INSERT INTO restore_tests(kind,ref_id,ref_name,file,outside,ok,detail,seconds,at) VALUES(?,?,?,?,?,?,?,?,?)",
                  (b["kind"], b["ref_id"], b["ref_name"], b["file"], int(outside), int(ok), detail, time.time() - started, time.time()))
        self.db.x("DELETE FROM restore_tests WHERE kind=? AND ref_id IS ? AND ref_name=? AND id NOT IN (SELECT id FROM restore_tests WHERE kind=? AND ref_id IS ? AND ref_name=? ORDER BY id DESC LIMIT ?)",
                  (b["kind"], b["ref_id"], b["ref_name"]) * 2 + (KEEP,))
        self.db.audit(user, "backup.testado", b["ref_name"], f"{b['file']} {'restaura' if ok else 'NÃO restaura'}: {detail}"[:300])
        self.p.monitoring.set_alert(ALERT + self._restore_key(b), not ok, "critical", f"O backup de {b['ref_name']} não restaurou no teste", detail)
        return ok, detail

    def _trial_file(self, b, outside, tmp):
        """O arquivo a testar, conferido com a soma guardada quando ele foi feito."""
        path = self.cfg.backups_dir / b["file"]
        if outside:
            path = tmp / b["file"]
            download(self.offsite_store(), b["file"], path, self.db.setting("offsite_passphrase"))
        if file_sha(path) != b["sha256"]:
            raise self.Error("o arquivo foi alterado ou está corrompido (checksum diferente)")
        return path

    def _trial_database(self, b, path, tmp) -> str:
        d = self.db.one("SELECT * FROM databases WHERE id=?", (b["ref_id"],))
        need, free = path.stat().st_size * 12 + 2 ** 30, shutil.disk_usage(self.cfg.data_dir).free
        if need > free:
            raise self.Error(f"não testei: um banco de ensaio pode ocupar {need / 2 ** 30:.1f} GB e há {free / 2 ** 30:.1f} GB livres")
        trial = {**d, "container": f"{TRIAL}-{d['name']}"}
        env, cmd = dbengines.start_config(d)
        if d["origin"]:
            o = json.loads(d["origin"])
            env, cmd = o["env"], o["command"]
        try:
            ok, out = self.engine.start_trial(trial["container"], d["image"] or dbengines.DB_ENGINES[d["engine"]]["image"], env, cmd)
            if not ok:
                raise self.Error(f"o banco de ensaio não ligou: {out}")
            self._wait_db(trial, self.trial_timeout)
            ok, out = self.load_database_backup(trial, path)
            if not ok:
                raise self.Error(f"o banco recusou o backup: {out[-300:]}")
            self._wait_db(trial, self.trial_timeout)          # o Redis religa para carregar o arquivo
            here, there = self._db_content(trial), self._db_content(d)
        finally:
            self.engine.drop_trial(trial["container"])
        if here == 0 and there:
            raise self.Error(f"o backup restaurou vazio, e o banco tem {count(there, *dbengines.CONTENT[d['engine']])}")
        return "restaurou" + (f" com {count(here, *dbengines.CONTENT[d['engine']])}" if here is not None else " sem erros")

    def _db_content(self, d) -> int | None:
        """Quantas tabelas (ou coleções, ou chaves) há; None se não deu para saber."""
        ok, out = self.engine.exec(d["container"], dbengines.count_command(d), timeout=60)
        m = re.fullmatch(r"\D*(\d+)", out.strip().splitlines()[-1]) if ok and out.strip() else None
        return int(m[1]) if m else None

    @staticmethod
    def _trial_volume(b, path, tmp) -> str:
        """Lê até o fim: um arquivo cortado ou estragado só aparece quando se chega nele."""
        files = size = 0
        with tarfile.open(path, "r|gz") as tar:
            for m in tar:
                if m.isfile() and m.name != LIST:
                    files, size = files + 1, size + m.size
        return f"abriu inteiro: {count(files, 'arquivo', 'arquivos')}, {size / 2 ** 20:.1f} MB"

    _trial_service = _trial_volume

    def _trial_panel(self, b, path, tmp) -> str:
        plain = tmp / "painel.db"
        with gzip.open(path, "rb") as f, open(plain, "wb") as g:
            shutil.copyfileobj(f, g, 1 << 20)
        plain.chmod(0o600)
        db = sqlite3.connect(plain)
        try:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise self.Error("o banco do painel está danificado")
            users, apps = (db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "apps"))  # nosec B608 - nomes fixos
            sealed = db.execute("SELECT value FROM settings WHERE value LIKE 'enc:%' LIMIT 1").fetchone()
        finally:
            db.close()
        if sealed and self.db.vault:
            self.db.vault.open(sealed[0])
        return f"abriu com {count(users, 'usuário', 'usuários')} e {count(apps, 'aplicação', 'aplicações')}"
