"""Página de um banco com o motor simulado: o que passa pelo filtro, o tratamento do arquivo e o envio pelo navegador. Os bancos de verdade estão em tests/docker/test_dbpage.py."""
import gzip
import urllib.error
import urllib.request

import pytest

from panel import dbimport, dbquery
from panel.errors import PanelError
from test_clientaccess import PW, http, token  # noqa: F401


@pytest.mark.parametrize("engine,text,clean", [
    ("postgres", "SELECT 1;", "SELECT 1"), ("postgres", "-- oi\nselect ';--' /* x; */", "select ';--'"), ("mysql", "SELECT 'a\\';b' # fim", "SELECT 'a\\';b'"),
    ("mariadb", "(SELECT 1) UNION (SELECT 2)", "(SELECT 1) UNION (SELECT 2)"), ("postgres", 'SELECT "a;b"', 'SELECT "a;b"')])
def test_query_is_cleaned(engine, text, clean):
    assert dbquery.one_statement(text, engine) == clean


@pytest.mark.parametrize("engine,text", [
    ("postgres", "SELECT 1; DROP TABLE x"), ("postgres", "\\! ls"), ("mysql", "SELECT 1 \\! ls"), ("mysql", "system ls"), ("postgres", "DELETE FROM x"), ("mysql", "SELECT 1 /*!50000 ; drop table x"),
    ("postgres", ""), ("postgres", "SELECT 'x"), ("mysql", "source /etc/passwd")])
def test_query_refused(engine, text):
    with pytest.raises(dbquery.BadQuery):
        dbquery.one_statement(text, engine)


def test_redis_and_mongo_only_read():
    assert dbquery.redis_command('GET "a b"')[-2:] == ["GET", "a b"]
    for bad in ("SET a 1", "EVAL 'x' 0", "-h outro GET a", ""):
        with pytest.raises(dbquery.BadQuery):
            dbquery.redis_command(bad)
    for bad in ('{"$where": "1"}', '{"a": {"$function": {}}}', "[1]", "{a: 1}"):
        with pytest.raises(dbquery.BadQuery):
            dbquery.mongo_filter(bad)


def prepared(tmp_path, engine, text):
    src, dest = tmp_path / "a", tmp_path / "b"
    src.write_bytes(text.encode())
    dbimport.prepare(engine, dbimport.check(engine, src), src, dest)
    return gzip.decompress(dest.read_bytes()).decode()


def test_import_drops_only_what_belongs_to_the_other_server(tmp_path):
    out = prepared(tmp_path, "postgres", "-- PostgreSQL database dump\nCREATE DATABASE loja;\n\\connect loja\nALTER TABLE public.a OWNER TO maria;\nCREATE TABLE a(x text);\nCOPY a FROM stdin;\nGRANT ALL ON a TO b;\n\\.\nGRANT ALL ON a TO b;\n")
    assert out == "-- PostgreSQL database dump\nCREATE TABLE a(x text);\nCOPY a FROM stdin;\nGRANT ALL ON a TO b;\n\\.\n"
    out = prepared(tmp_path, "mariadb", "-- MySQL dump 10\nCREATE DATABASE `loja`;\nUSE `loja`;\nCREATE DEFINER=`root`@`%` VIEW v AS SELECT 1;\nCREATE TABLE a(x int) COLLATE=utf8mb4_0900_ai_ci;\nINSERT INTO a VALUES ('DEFINER=`root`@`%`');\n")
    assert "USE" not in out and "CREATE  VIEW" in out and "utf8mb4_unicode_ci" in out and "('DEFINER=`root`@`%`')" in out


@pytest.mark.parametrize("engine,body,why", [
    ("postgres", b"-- MySQL dump 10\n", "é de MySQL"), ("redis", b"select 1;", "é SQL"), ("mysql", b"PK\x03\x04", "zip"), ("postgres", b"-- PostgreSQL database cluster dump\n", "pg_dumpall"),
    ("mysql", b"-- MySQL dump\nUSE `a`;\nUSE `b`;\n", "mais de um banco"), ("postgres", b"\x1f\x8bquebrado", "estragado")])
def test_wrong_files(tmp_path, engine, body, why):
    (tmp_path / "a").write_bytes(body)
    with pytest.raises(ValueError, match=why):
        dbimport.prepare(engine, dbimport.check(engine, tmp_path / "a"), tmp_path / "a", tmp_path / "b")


@pytest.mark.parametrize("motor", ["postgres", "mysql", "mongo", "redis"])
def test_page_rows_and_query(panel, admin, motor):
    did = panel.create_database(admin, "dados", motor)
    page = panel.database_page(admin, did)
    assert page["problem"] == "" and page["usage"]["tables"] and page["usage"]["connections"] >= 2
    text = {"mongo": "{}", "redis": "GET a"}.get(motor, "SELECT 1")
    assert panel.database_query(admin, did, text, "clientes")["rows"][0]
    assert panel.db.one("SELECT 1 FROM audit WHERE action='banco.consulta'")
    panel.database_action(admin, did, "stop")
    assert panel.database_page(admin, did)["usage"] is None
    with pytest.raises(PanelError, match="parado"):
        panel.database_query(admin, did, text, "clientes")


def test_password_changes_in_the_container_and_in_the_vault(panel, admin):
    did = panel.create_database(admin, "dados", "postgres")
    old = panel._db(did)
    panel.database_password(admin, did)
    new = panel._db(did)["db_password"]
    assert new != old["db_password"] and panel.engine.dbs[old["container"]]["env"]["POSTGRES_PASSWORD"] == new
    raw = panel.db.conn.execute("SELECT db_password FROM databases WHERE id=?", (did,)).fetchone()[0]
    assert new not in raw


def test_version(panel, admin):
    did = panel.create_database(admin, "novo", "postgres", version="18")
    d = panel._db(did)
    assert d["image"] == "postgres:18-alpine" and panel.engine.dbs[d["container"]]["env"]["PGDATA"] == d["mount"]
    with pytest.raises(PanelError, match="versão inválida"):
        panel.create_database(admin, "outro", "postgres", version="9; rm")


def send(base, did, data, tok, confirm):
    r = urllib.request.Request(f"{base}/api/databases/{did}/import?confirm={confirm}", data=data, method="POST", headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(r, timeout=20) as a:
            return a.status, a.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_upload_through_the_web(panel, admin, http):  # noqa: F811
    did = panel.create_database(admin, "dados", "postgres")
    panel.create_user(admin, "da-equipe", PW, "dev")
    big = b"-- PostgreSQL database dump\n" + b"-- linha de enchimento\n" * 200_000        # passa do limite dos outros pedidos
    panel.create_user(admin, "chefe", PW, "admin")
    boss = token(panel, "chefe")
    assert send(http, did, big, token(panel, "da-equipe"), "dados")[0] == 403
    assert send(http, did, big, boss, "errado")[0] == 400
    status, text = send(http, did, big, boss, "dados")
    assert status == 200, text
    assert ("restore", panel._db(did)["container"]) in panel.engine.history
    assert send(http, did, b"", boss, "dados")[0] == 400
    assert not [p for p in panel.cfg.data_dir.iterdir() if p.name.startswith(("envio-", "importar-"))]
