"""Mudanças do banco numeradas (panel/migrations.py): um banco de qualquer versão chega ao mesmo formato, uma vez só e sem perder dados."""
import hashlib
import sqlite3
import threading
from pathlib import Path

import pytest

from panel import __version__, cli, db as dbmod, migrations
from panel.db import DB

SCHEMAS = Path(__file__).parent / "fixtures" / "schemas"
FROZEN = "0fdc8ae91bcd010c3f06df0c7c118f27f3ca87966337dc513420c52a528487c2"


def shape(path):
    """{tabela: colunas com tipo e valor padrão} e índices, sem depender da ordem em que entraram."""
    c = sqlite3.connect(path)
    try:
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        cols = {t: {r[1]: (r[2], r[4], r[5]) for r in c.execute(f"PRAGMA table_info({t})")} for t in tables}
        return cols, {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")}
    finally:
        c.close()


def old_db(tmp_path, version):
    f = tmp_path / f"{version}.db"
    c = sqlite3.connect(f)
    c.executescript((SCHEMAS / f"{version}.sql").read_text())
    c.execute("INSERT INTO users(username,pass_hash,role,created_at) VALUES('antigo','x','admin',1)")
    c.execute("INSERT INTO apps(name,slug,repo_url,trivy) VALUES('loja','loja','/r',0)")
    c.commit()
    c.close()
    return f


def step(n, action):
    return (n, f"passo {n}", action)


def run(f, *steps):
    conn = sqlite3.connect(f, isolation_level=None, timeout=1)
    try:
        return migrations.migrate(conn, f, dbmod.SCHEMA, dbmod.MIGRATIONS, "9.9.9", list(steps))
    finally:
        conn.close()


def copies(tmp_path):
    return sorted(tmp_path.glob("*.antes-da-migracao-*"))


@pytest.mark.parametrize("version", sorted(p.stem for p in SCHEMAS.glob("*.sql")))
def test_every_released_format_reaches_the_current_one(tmp_path, version):
    f, new = old_db(tmp_path, version), tmp_path / "novo.db"
    db = DB(f)
    DB(new)
    assert shape(f) == shape(new)
    assert db.one("SELECT username FROM users")["username"] == "antigo" and db.one("SELECT name FROM apps")["name"] == "loja"
    assert db.one("SELECT app_version v FROM schema_migrations WHERE version=1")["v"] == __version__


def test_the_format_from_before_is_frozen():
    """Se este teste falhou, a mudança no banco foi para o lugar errado: ela entra no fim de STEPS, em panel/migrations.py."""
    assert hashlib.sha256((dbmod.SCHEMA + "\n".join(dbmod.MIGRATIONS)).encode()).hexdigest() == FROZEN


def test_runs_once_and_a_choice_made_later_stays(tmp_path):
    f = old_db(tmp_path, "2.1.0")
    db = DB(f)
    db.x("UPDATE apps SET trivy=0")
    db.x("DELETE FROM settings")
    applied = db.q("SELECT * FROM schema_migrations")
    again = DB(f)
    assert again.one("SELECT trivy FROM apps")["trivy"] == 0
    assert again.q("SELECT * FROM schema_migrations") == applied and len(copies(tmp_path)) == 1


def test_a_failed_change_leaves_everything_as_it_was(tmp_path):
    f = tmp_path / "p.db"
    assert run(f) == [1] and not copies(tmp_path)          # banco novo não precisa de cópia
    before = shape(f)
    with pytest.raises(migrations.MigrationError, match="mudança 3 .*desfeita"):
        run(f, step(2, ["CREATE TABLE boa(id INTEGER)"]), step(3, ["CREATE TABLE meia(id INTEGER)", "UPDATE users SET role='dono'", "INSERT INTO nao_existe VALUES(1)"]))
    cols, _ = shape(f)
    assert "boa" in cols and "meia" not in cols and {k: v for k, v in cols.items() if k != "boa"} == before[0]
    assert run(f, step(2, ["CREATE TABLE boa(id INTEGER)"]), step(3, ["CREATE TABLE meia(id INTEGER)"])) == [3]     # corrigida, só ela roda


def test_an_error_in_the_old_list_is_not_swallowed(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "MIGRATIONS", [*dbmod.MIGRATIONS, "ALTER TABLE nao_existe ADD COLUMN x TEXT"])
    with pytest.raises(migrations.MigrationError, match="no such table"):
        DB(tmp_path / "p.db")


def test_the_copy_opens_and_only_the_last_two_are_kept(tmp_path):
    f = old_db(tmp_path, "2.1.0")
    run(f)
    copy = copies(tmp_path)[0]
    assert copy.stat().st_mode & 0o777 == 0o600 and "schema_migrations" not in shape(copy)[0] and "apps" in shape(copy)[0]
    steps = [step(n, [f"CREATE TABLE t{n}(id INTEGER)"]) for n in range(2, 5)]
    for i in range(1, 4):
        run(f, *steps[:i])
    assert len(copies(tmp_path)) == 2


def test_no_room_for_the_copy_does_not_stop_the_update(tmp_path, monkeypatch, capsys):
    f = old_db(tmp_path, "2.1.0")
    monkeypatch.setattr(migrations.shutil, "disk_usage", lambda p: type("U", (), {"free": 0})())
    assert run(f) == [1] and not copies(tmp_path) and "Sem espaço" in capsys.readouterr().err


def test_two_processes_open_at_the_same_time(tmp_path):
    f, ran, errors = old_db(tmp_path, "2.1.0"), [], []

    def go():
        try:
            ran.append(run(f, step(2, ["CREATE TABLE uma_vez(id INTEGER)"])))
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and sorted(n for r in ran for n in r) == [1, 2]


def test_a_database_from_a_newer_version_still_opens(tmp_path):
    """A atualização desfeita volta ao código anterior com o banco já mudado."""
    f = tmp_path / "p.db"
    run(f, step(2, ["ALTER TABLE apps ADD COLUMN do_futuro TEXT DEFAULT ''"]))
    db = DB(f)
    db.x("INSERT INTO apps(name,slug,repo_url) VALUES('a','a','/r')")
    assert [n for n, *_ in migrations.status(f)][-1] >= 2


def test_numbers_cannot_repeat_or_skip(tmp_path):
    for bad in ((3,), (2, 2)):
        with pytest.raises(migrations.MigrationError, match="ordem"):
            run(tmp_path / "p.db", *[step(n, []) for n in bad])


def test_command_shows_without_changing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PANEL_DATA", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["panel", "migrations"])
    assert cli.main(None) == 1
    old_db(tmp_path, "2.1.0").rename(tmp_path / "panel.db")
    assert cli.main(None) == 0
    assert "[falta] 1 formato inicial" in capsys.readouterr().out and "schema_migrations" not in shape(tmp_path / "panel.db")[0]
    DB(tmp_path / "panel.db")
    cli.main(None)
    assert "[aplicada] 1 formato inicial" in capsys.readouterr().out


def test_databases_installed_before_are_recognized_as_from_the_store(tmp_path):
    path = tmp_path / "p.db"
    db = DB(path)
    for name, at in (("loja", 100), ("maria", 100), ("manual", 100), ("refeito", 300)):
        db.x("INSERT INTO databases(name,engine,created_at) VALUES(?,'postgres',?)", (name, at))
    for name, detail in (("loja", "casaos-oficial/postgresql (integrado)"), ("maria", "embutido/mariadb mariadb:11 em ssd"), ("refeito", "embutido/postgres (integrado)")):
        db.x("INSERT INTO audit(ts,user,action,target,detail) VALUES(200,'ana','catalogo.instalado',?,?)", (name, detail))
    db.x("ALTER TABLE databases DROP COLUMN store_item")
    db.x("DELETE FROM schema_migrations WHERE version=9")
    rows = {r["name"]: r["store_item"] for r in DB(path).q("SELECT name, store_item FROM databases")}
    assert rows == {"loja": "casaos-oficial/postgresql", "maria": "embutido/mariadb", "manual": "", "refeito": ""}       # o último foi criado à mão, depois, com o nome de um antigo
