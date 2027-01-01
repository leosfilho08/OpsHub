"""A página de um banco: uso, tabelas, consulta que só lê, troca da senha e entrada de um arquivo de fora.

Os comandos e a leitura das respostas ficam em dbquery.py; o tratamento do arquivo, em dbimport.py."""
import contextlib
import json
import secrets
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import dbengines, dbimport, dbquery
from .area import Area
from .web.gate import room
from .words import count

ROOT_PASSWORDS = ("MARIADB_ROOT_PASSWORD", "MYSQL_ROOT_PASSWORD", "MONGO_INITDB_ROOT_PASSWORD", "MONGODB_ROOT_PASSWORD")


class DbPageMixin(Area):
    """`_db_busy` guarda os bancos com troca de senha ou importação em andamento."""

    @contextlib.contextmanager
    def _only_one(self, d) -> Iterator[None]:
        with self.p._db_mu:
            if d["id"] in self.p._db_busy or self._pitr_busy(d["id"]):
                raise self.Error("espere terminar o que está em andamento neste banco", 409)
            self.p._db_busy.add(d["id"])
        try:
            yield
        finally:
            with self.p._db_mu:
                self.p._db_busy.discard(d["id"])

    def _live_db(self, db_id):
        d = self._db(db_id)
        if self.engine.status(d["container"]) != "running":
            raise self.Error("o banco está parado: inicie antes", 409)
        return d

    def _ask_db(self, d, command, timeout=60):
        args, given = command
        ok, out = self.engine.exec(d["container"], args, timeout=timeout, input_=given)
        if not ok:
            raise self.Error(dbquery.said(out), 400)
        return out

    # ------------------------------------------------------------------ uso e tabelas
    def database_page(self, actor, db_id) -> dict[str, Any]:
        """O que a página mostra. `usage` é None com o banco parado; `problem` diz por que não deu para perguntar a ele."""
        self.require(actor, "viewer")
        d = self._db(db_id)
        row = next(x for x in self.databases(actor) if x["id"] == d["id"])
        out = {**row, "limits": self.engine.container_limits(d["container"]), "usage": None, "problem": "", "accepts": dbimport.KINDS[d["engine"]], "import_max": room(self.cfg.data_dir),
               "last_backup_at": d["last_backup_at"], "backup_every_h": d["backup_every_h"], "backup_keep": d["backup_keep"]}
        if row["status"] == "running":
            cpu, mem = self.engine.stats().get(d["container"], (None, None))
            try:
                found = dbquery.read_usage(d["engine"], self._ask_db(d, dbquery.usage_command(d), 20))
                out["usage"] = {**found, "cpu": cpu, "memory_mb": mem}
            except (self.Error, ValueError, KeyError, StopIteration) as e:
                out["problem"] = str(e) if isinstance(e, self.Error) else "o banco ainda está ligando ou respondeu algo que o painel não entendeu"
        return out

    # ------------------------------------------------------------------ ler os dados
    def database_rows(self, actor, db_id, table, schema="") -> dict[str, Any]:
        """As primeiras linhas de uma tabela, coleção ou chave."""
        self.require(actor, "admin")
        d, table = self._live_db(db_id), str(table)[:300]
        self.db.audit(actor["username"], "banco.dados_vistos", d["name"], table)
        if d["engine"] == "redis":
            read = {"string": ["GET", table], "hash": ["HGETALL", table], "list": ["LRANGE", table, "0", str(dbquery.MAX_ROWS)], "set": ["SSCAN", table, "0", "COUNT", str(dbquery.MAX_ROWS)],
                    "zset": ["ZRANGE", table, "0", str(dbquery.MAX_ROWS), "WITHSCORES"], "stream": ["XRANGE", table, "-", "+", "COUNT", str(dbquery.MAX_ROWS)]}.get(schema)
            if not read:
                raise self.Error("não sei mostrar este tipo de chave")
            return self._answered(d, (["timeout", str(dbquery.SECONDS), "redis-cli", *read], None))
        return self._answered(d, dbquery.rows_command(d, table, str(schema)[:300]))

    def database_query(self, actor, db_id, text, collection="") -> dict[str, Any]:
        """Uma consulta que só lê. O texto fica na auditoria."""
        self.require(actor, "admin")
        d, text = self._live_db(db_id), str(text)
        try:
            if d["engine"] == "mongo":
                if not collection:
                    raise dbquery.BadQuery("escolha a coleção")
                command = dbquery.find_command(d, str(collection)[:300], dbquery.mongo_filter(text))
            elif d["engine"] == "redis":
                command = dbquery.redis_command(text), None
            else:
                command = dbquery.query_command(d, dbquery.one_statement(text, d["engine"]))
        except dbquery.BadQuery as e:
            raise self.Error(str(e), 400, {"field": "query"}) from None
        self.db.audit(actor["username"], "banco.consulta", d["name"], f"{collection} {text}".strip()[:500])
        return self._answered(d, command)

    def _answered(self, d, command) -> dict[str, Any]:
        begin, ready = time.monotonic(), dbquery.prepare_reader(d)
        if ready:
            self._ask_db(d, ready)
        out = self._ask_db(d, command, dbquery.SECONDS + 10)
        if d["engine"] == "redis" and out.startswith(("ERR ", "WRONGTYPE", "NOAUTH")):
            raise self.Error(dbquery.said(out), 400)
        try:
            return {**dbquery.read_rows(d["engine"], out), "ms": round((time.monotonic() - begin) * 1000)}
        except ValueError:
            raise self.Error("o banco respondeu algo que o painel não entendeu", 502) from None

    # ------------------------------------------------------------------ trocar a senha
    def database_password(self, actor, db_id, restart=True) -> dict[str, Any]:
        """Cria outra senha, troca no banco e no container e, se pedido, reinicia quem está vinculado."""
        self.require(actor, "admin")
        d = self._live_db(db_id)
        if not d["db_password"]:
            raise self.Error("este banco foi instalado sem senha", 409)
        with self._only_one(d):
            self.p.copies._wait_db(d)
            new, old = secrets.token_urlsafe(18), d["db_password"]
            origin = json.loads(d["origin"]) if d["origin"] else None
            root = not origin or any(origin["env"].get(k) == old for k in ROOT_PASSWORDS)
            self._ask_db(d, dbquery.password_command(d, new, root))
            if origin:
                origin["env"] = {k: new if v == old else v for k, v in origin["env"].items()}
            self.db.x("UPDATE databases SET db_password=?, origin=? WHERE id=?", (self.db.seal(new), self.db.seal(json.dumps(origin)) if origin else d["origin"], d["id"]))
            self.db.audit(actor["username"], "banco.senha_trocada", d["name"])
            ok, out = self._pitr_restart(self._db(db_id))
            if not ok:
                raise self.Error(f"a senha foi trocada, mas o banco não voltou: {out}", 500)
        apps = self.db.q("SELECT a.id, a.name, a.current_deployment_id, a.stopped_at FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=? ORDER BY a.name", (d["id"],))
        done, failed = [], []
        for a in apps if restart else []:
            if not a["current_deployment_id"] or a["stopped_at"]:
                continue
            try:
                self.p.deploys.restart_app(actor, a["id"])
                done.append(a["name"])
            except self.Error as e:
                failed.append(f"{a['name']} ({e})")
        return {"ok": True, "restarted": done, "failed": failed}

    # ------------------------------------------------------------------ trazer um arquivo
    def database_import(self, actor, db_id, path, confirm) -> dict[str, Any]:
        """Troca o conteúdo do banco pelo do arquivo. Antes guarda uma cópia do que havia e, se o arquivo não entrar, ela volta."""
        self.require(actor, "admin")
        d = self._live_db(db_id)
        if confirm != d["name"]:
            raise self.Error(f"para confirmar, informe o nome do banco: {d['name']}", 400)
        begin = time.monotonic()
        with self._only_one(d), tempfile.TemporaryDirectory(dir=self.cfg.data_dir, prefix="importar-") as tmp:
            ready = Path(tmp) / "pronto"
            try:
                form = dbimport.check(d["engine"], path)
                dbimport.prepare(d["engine"], form, path, ready)
                rename = dbengines.rename_for(d, ready) if form == "archive" else None
            except ValueError as e:                         # BadFile e o que rename_for recusa
                raise self.Error(str(e), 400) from None
            Path(path).unlink(missing_ok=True)              # o disco não precisa guardar o enviado e o preparado ao mesmo tempo
            self.p.copies._wait_db(d)
            safety, lost = self.p.copies._swap_content(d, actor["username"], lambda: self._load_import(d, form, ready, rename))
        n = self.p.copies._db_content(d)
        self.db.audit(actor["username"], "banco.importado", d["name"], f"{n} itens")
        self.p.copies._restored(safety, lost)
        return {"ok": True, "safety_backup": safety["id"], "content": count(n, *dbengines.CONTENT[d["engine"]]) if n is not None else "", "seconds": round(time.monotonic() - begin)}

    def _load_import(self, d, form, ready, rename):
        clear = dbimport.clear_command(d)
        if clear:
            ok, out = self.engine.exec(d["container"], clear)
            if not ok:
                return False, out
        if d["engine"] != "redis":
            return self.engine.restore_from_file(d["container"], dbimport.load_command(d, form, rename), ready)
        inside = "/tmp/opsteira-importar.rdb"                 # conferir antes: com um arquivo ruim, o Redis não liga mais
        ok, out = self.engine.cp_to(d["container"], ready, inside)
        if ok:
            ok, out = self.engine.exec(d["container"], ["sh", "-c", 'redis-check-rdb "$1"; r=$?; rm -f "$1"; exit $r', "sh", inside])
            if not ok:
                return False, "o arquivo está incompleto ou é de uma versão mais nova que a deste banco"
        ok, out = self.p.copies.load_database_backup(d, ready) if ok else (ok, out)
        if ok:
            try:
                self.p.copies._wait_db(d, 60)
            except self.Error as e:
                return False, str(e)
        return ok, out
