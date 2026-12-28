"""Banco que não fica no ar: a causa, o que fazer e a troca de versão. Os logs são os que os bancos de verdade escreveram."""
import pytest

from panel import dbengines, dbtrouble
from panel.errors import PanelError

NO_AVX = """/usr/local/bin/docker-entrypoint.sh: line 416:    26 Illegal instruction     "${mongodHackedArgs[@]}" --fork

WARNING: MongoDB 5.0+ requires a CPU with AVX support, and your current system does not appear to have that!"""
WRONG = '2026-12-28T14:29:42.718Z {"t":{"$date":"2026-12-28T14:29:42.718+00:00"},"s":"F",  "c":"CONTROL",  "id":20573,   "ctx":"initandlisten","msg":"Wrong mongod version","attr":{"error":"UPGRADE PROBLEM: Found an invalid featureCompatibilityVersion document"}}'
KERNEL = '{"t":{"$date":"2026-12-28T14:29:42.718+00:00"},"s":"F","c":"CONTROL","id":12257600,"ctx":"main","msg":"MongoDB cannot start: Linux kernel versions 6.19 and newer has a known incompatibility with this version of MongoDB."}'


def fate(code=1, **more):
    return {"status": "restarting", "exit": code, "oom": False, "restarts": 4, "up": 0, **more}


@pytest.mark.parametrize("engine,image,state,log,title,switch", [
    ("mongo", "mongo:7", fate(132), NO_AVX, "Processador sem AVX", "4.4"), ("mongo", "mongo:7", fate(62), WRONG, "Dados de outra versão", ""), ("mongo", "mongo:8", fate(1), KERNEL, "Versão incompatível com o Linux do servidor", "7"),
    ("postgres", "postgres:16-alpine", fate(1), "FATAL:  database files are incompatible with server", "Dados de outra versão", ""), ("redis", "redis:7-alpine", fate(1), "# Can't handle RDB format version 12", "Dados de outra versão", ""),
    ("mysql", "mysql:8.4", fate(1), "[ERROR] --initialize specified but the data directory has files in it. Aborting.", "Pasta de dados ocupada", ""), ("mariadb", "mariadb:11", fate(137, oom=True), "", "Faltou memória", ""),
    ("postgres", "postgres:16-alpine", fate(1), "chmod: /var/lib/postgresql/data: Operation not permitted", "Sem permissão na pasta de dados", ""), ("redis", "redis:7-alpine", fate(3), "algo nunca visto", "O banco liga e cai", "")])
def test_cause(engine, image, state, log, title, switch):
    t = dbtrouble.explain(engine, image, state, log)
    assert (t["title"], t["switch_to"]) == (title, switch) and t["cause"] and t["fix"]


def test_evidence_is_readable_and_has_no_password():
    assert dbtrouble.explain("mongo", "mongo:7", fate(62), WRONG)["evidence"].startswith("Wrong mongod version: UPGRADE PROBLEM")
    assert "segredo" not in dbtrouble.explain("postgres", "postgres:16", fate(), "error: postgres://app:segredo@x/y")["evidence"]


def test_which_images_need_avx():
    assert all(map(dbengines.needs_avx, ("mongo:7", "mongo", "mongo:latest", "docker.io/library/mongo:8.0", "mongo:5@sha256:" + "a" * 64)))
    assert not any(map(dbengines.needs_avx, ("mongo:4.4", "mongo-express:1", "postgres:16", "")))


def test_server_without_avx_gets_a_version_that_starts(panel, admin):
    panel.engine.shared["no_avx"] = True
    assert panel._db(panel.create_database(admin, "dados", "mongo"))["image"] == "mongo:4.4"
    assert dbengines.versions_for(True)["mongo"] == ["4.4"] and dbengines.versions_for(False)["mongo"][0] == "7"
    with pytest.raises(PanelError, match="AVX"):
        panel.create_database(admin, "outro", "mongo", version="7")
    item = panel.db.one("SELECT id FROM catalog_items WHERE key='mongo'")
    assert not item or panel.catalog_item(item["id"])["image"] == "mongo:4.4"


@pytest.fixture
def broken(panel, admin):
    did = panel.create_database(admin, "dados", "mongo")
    panel.engine.shared["fate"] = {"tb-db-dados": fate(132)}
    panel.engine.write_log("tb-db-dados", NO_AVX)
    return did


def test_screen_and_alert_say_why(panel, admin, broken):
    row = panel.databases(admin)[0]
    assert row["status"] == "restarting" and row["trouble"]["title"] == "Processador sem AVX"
    panel.engine.shared["fate"]["tb-db-dados"].update(status="running", up=2)      # o instante entre duas quedas
    assert panel.database_page(admin, broken)["status"] == "restarting"
    panel.sample_databases(1e10, {})
    panel.evaluate_alerts()
    alert = panel.db.one("SELECT * FROM alerts WHERE key=?", (f"db.down:{broken}",))
    assert "não inicia" in alert["title"] and "AVX" in alert["detail"]


def test_switch_keeps_password_and_refuses_when_there_is_data(panel, admin, broken):
    before = panel._db(broken)
    with pytest.raises(PanelError, match="só vale"):
        panel.database_switch(admin, broken, "6")
    panel.engine.shared["data_names"] = {before["volume"]: ["WiredTiger", "mongod.lock"]}
    with pytest.raises(PanelError, match="já há dados"):
        panel.database_switch(admin, broken, "4.4")
    assert panel._db(broken)["image"] == before["image"]
    panel.engine.shared["data_names"] = {}
    panel.database_switch(admin, broken, "4.4")
    after = panel._db(broken)
    assert after["image"] == "mongo:4.4" and after["db_password"] == before["db_password"]
    panel.engine.shared["fate"] = {}
    assert panel.databases(admin)[0]["trouble"] is None


def test_stopped_by_someone_is_not_trouble(panel, admin):
    did = panel.create_database(admin, "dados", "postgres")
    panel.database_action(admin, did, "stop")
    assert panel.databases(admin)[0]["trouble"] is None


def test_container_that_was_never_created(panel, admin, monkeypatch):
    monkeypatch.setattr(panel.engine, "start_db", lambda *a, **k: (False, "Bind for 127.0.0.1:20001 failed: port is already allocated"))
    with pytest.raises(PanelError):
        panel.create_database(admin, "dados", "redis")
    assert panel.databases(admin)[0]["trouble"]["title"] == "Porta ocupada"
