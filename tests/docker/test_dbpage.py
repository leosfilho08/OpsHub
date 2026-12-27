"""A página de um banco com os cinco bancos de verdade: uso, tabelas, consulta que só lê, troca da senha e entrada de um arquivo de fora."""
import gzip

import pytest

from conftest import docker, in_box
from panel import dbengines, dbquery
from panel.errors import PanelError

VERSIONS = [("postgres", "16"), ("postgres", "18"), ("mysql", "8.4"), ("mariadb", "11"), ("mongo", "7"), ("redis", "7")]


@pytest.fixture
def admin(panel):
    return dict(panel.db.one("SELECT * FROM users WHERE username='admin'"))


def make(panel, admin, name, engine, version=""):
    did = panel.create_database(admin, name, engine, version=version)
    d = panel._db(did)
    panel._wait_db(d, 120)
    return d


def tell(panel, d, sql):
    """Escreve no banco como administrador, do jeito que uma aplicação escreveria."""
    d = panel._db(d["id"])
    if d["engine"] == "postgres":
        args = dbquery._psql(d["db_user"], d, "-q")
    elif d["engine"] == "mongo":
        args, sql = dbquery._mongosh(dbquery.MONGO_LOGIN + f"const b = db.getSiblingDB('{d['db_name']}'); {sql}"), None
    elif d["engine"] == "redis":
        args, sql = ["redis-cli", *sql.split()], None
    else:
        args = dbquery._mysql(d, d["db_name"])
    ok, out = panel.engine.exec(d["container"], args, input_=sql)
    assert ok, out


FILL = {"sql": "CREATE TABLE clientes(id INT PRIMARY KEY, nome VARCHAR(80), nota VARCHAR(80)); INSERT INTO clientes VALUES (1,'João; o \"bom\"',NULL),(2,'Zoé','linha 1\nlinha 2');",
        "mongo": "b.clientes.insertMany([{_id: 1, nome: 'João'}, {_id: 2, nome: 'Zoé', cidade: 'Recife'}])", "redis": "SET cliente:1 João"}
WRITES = {"postgres": ["WITH x AS (DELETE FROM clientes RETURNING 1) SELECT * FROM x", "SELECT pg_read_file('/etc/passwd')", "SELECT lo_import('/etc/passwd')"],
          "mysql": ["SELECT 1 INTO OUTFILE '/tmp/x'", "SELECT * FROM mysql.user"]}
WRITES["mariadb"] = WRITES["mysql"]


def fill(panel, d):
    tell(panel, d, FILL.get(d["engine"], FILL["sql"]))


def answers(panel, admin, d):
    """O que uma leitura devolve em cada banco."""
    if d["engine"] == "mongo":
        return panel.database_query(admin, d["id"], '{"cidade": "Recife"}', "clientes")["rows"]
    if d["engine"] == "redis":
        return panel.database_query(admin, d["id"], "GET cliente:1")["rows"]
    return panel.database_query(admin, d["id"], "SELECT nome, nota FROM clientes ORDER BY id -- tudo\n;")["rows"]


RIGHT = {"mongo": [["2", "Zoé", "Recife"]], "redis": [["João"]]}
SQL_RIGHT = [['João; o "bom"', None], ["Zoé", "linha 1\nlinha 2"]]


@pytest.mark.parametrize("engine,version", VERSIONS)
def test_page_query_password_and_import(panel, admin, tag, engine, version, tmp_path):
    d = make(panel, admin, f"a-{tag}", engine, version)
    right = RIGHT.get(engine, SQL_RIGHT)
    fill(panel, d)
    page = panel.database_page(admin, d["id"])
    assert page["problem"] == "" and page["usage"]["version"].startswith(version) and page["usage"]["bytes"] > 0, page
    assert [t["name"] for t in page["usage"]["tables"]] == ["cliente:1" if engine == "redis" else "clientes"]
    table = page["usage"]["tables"][0]
    assert panel.database_rows(admin, d["id"], table["name"], table["schema"])["rows"]
    assert answers(panel, admin, d) == right

    for text in WRITES.get(engine, []):                      # passa pelo filtro do texto, e quem recusa é o banco
        with pytest.raises(PanelError):
            panel.database_query(admin, d["id"], text)
    assert answers(panel, admin, d) == right

    old = d["db_password"]
    assert panel.database_password(admin, d["id"])["ok"]
    now = panel._db(d["id"])
    assert now["db_password"] != old and answers(panel, admin, now) == right
    assert old not in docker("inspect", d["container"])
    if engine in ("mysql", "mariadb"):                       # por TCP a senha é sempre pedida
        for pw, ok in ((old, False), (now["db_password"], True)):
            out = in_box(d["container"], f"MYSQL_PWD='{pw}' $(command -v mariadb || command -v mysql) -h127.0.0.1 -uapp -N -e 'SELECT 41+1'")
            assert ("42" in out) is ok, out
    elif engine == "postgres":
        ip = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", d["container"])
        for pw, ok in ((old, False), (now["db_password"], True)):
            out = in_box(d["container"], f"PGPASSWORD='{pw}' psql -h {ip} -U app -d {d['db_name']} -Atc 'SELECT 41+1'")
            assert ("42" in out) is ok, out
    assert panel._backup_db(now, "manual", "admin")["status"] == "ok"

    # um arquivo feito por fora, em outro banco com outro nome
    b = make(panel, admin, f"b-{tag}", engine, version)
    fill(panel, b)
    path = tmp_path / "de-fora"
    row = panel._backup_db(b, "manual", "admin")
    path.write_bytes((panel.cfg.backups_dir / row["file"]).read_bytes())
    junk = {"mongo": "b.sobra.insertOne({a: 1}); b.clientes.deleteMany({})", "redis": "FLUSHALL"}.get(engine, "CREATE TABLE sobra(a INT); DELETE FROM clientes;")
    tell(panel, d, junk)
    if engine != "redis":
        assert sorted(t["name"] for t in panel.database_page(admin, d["id"])["usage"]["tables"]) == ["clientes", "sobra"]
    if engine == "mariadb":                                  # o backup do painel leva o nome do banco; o mysqldump comum não
        text = gzip.decompress(path.read_bytes()).decode()
        path.write_text(text)
    out = panel.database_import(admin, d["id"], str(path), d["name"])
    assert out["ok"] and not path.exists()
    assert answers(panel, admin, d) == right
    assert "sobra" not in [t["name"] for t in panel.database_page(admin, d["id"])["usage"]["tables"]]

    # um arquivo cortado no meio não pode levar os dados embora
    whole = (panel.cfg.backups_dir / row["file"]).read_bytes()
    body = whole if engine == "redis" else gzip.decompress(whole)
    path.write_bytes(body[:len(body) * 2 // 3] + (b"\nISTO NAO E SQL;\n" if engine not in ("mongo", "redis") else b""))
    with pytest.raises(PanelError):
        panel.database_import(admin, d["id"], str(path), d["name"])
    assert answers(panel, admin, d) == right


def test_postgres_dump_from_another_server(panel, admin, tag, tmp_path):
    """Um .dump de um PostgreSQL mais velho, com dono e permissões que não existem aqui."""
    old = make(panel, admin, f"v-{tag}", "postgres", "15")
    fill(panel, old)
    tell(panel, old, "CREATE ROLE vendas; ALTER TABLE clientes OWNER TO vendas; GRANT SELECT ON clientes TO vendas; CREATE VIEW so_nomes AS SELECT nome FROM clientes; ALTER VIEW so_nomes OWNER TO vendas;")
    new = make(panel, admin, f"n-{tag}", "postgres", "16")
    for kind in ("-Fc", "-C"):
        path = tmp_path / "loja"
        in_box(old["container"], f"pg_dump -U app {kind} {old['db_name']} > /tmp/loja")
        docker("cp", f"{old['container']}:/tmp/loja", str(path))
        out = panel.database_import(admin, new["id"], str(path), new["name"])
        assert out["content"].startswith("2 ") and answers(panel, admin, new) == SQL_RIGHT
    assert dbengines.engine_label("postgres") == "PostgreSQL"
