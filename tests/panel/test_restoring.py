"""Restaurar sem ninguém gravando: quem usa os dados para antes, volta depois, e o backup de um banco removido vai para outro."""
import gzip
import struct

import pytest
from helpers import deploy, new_app

from panel import dbengines
from panel.errors import PanelError

COMPOSE = """services:
  web:
    build: .
    ports: ["8080:3000"]
  mongo:
    image: mongo:7
    volumes: ["dados:/data/db"]
volumes:
  dados:
"""


def linked(panel, admin, repo, engine_name):
    did = panel.create_database(admin, "loja", engine_name)
    aid = new_app(panel, admin, repo)
    panel.link_database(admin, aid, did)
    assert deploy(panel, aid)["status"] == "success"
    return did, aid


def after(engine, mark):
    return [h[:2] for h in engine.history[mark:]]


@pytest.mark.parametrize("name,stops", [("mongo", True), ("mariadb", True), ("mysql", True), ("postgres", False)])
def test_the_app_stops_while_its_database_is_restored(panel, admin, repo, engine, name, stops):
    did, aid = linked(panel, admin, repo, name)
    b, mark = panel.backup_database(admin, did), len(engine.history)
    panel.restore_backup(admin, b["id"], "loja")
    app, box = "tb-demo-app", "tb-db-loja"
    middle = [("dump", box), ("restore", box)]
    assert after(engine, mark) == ([("halt", app), *middle, ("resume", app)] if stops else middle)
    assert deploy(panel, aid)["status"] == "success"                   # a vez da aplicação foi devolvida


def test_the_app_comes_back_when_the_restore_fails(panel, admin, repo, engine, monkeypatch):
    did, aid = linked(panel, admin, repo, "mongo")
    b, mark = panel.backup_database(admin, did), len(engine.history)
    monkeypatch.setattr(engine, "restore_from_file", lambda *a, **k: (False, "E11000"))
    with pytest.raises(PanelError, match="E11000"):
        panel.restore_backup(admin, b["id"], "loja")
    assert after(engine, mark)[-1] == ("resume", "tb-demo-app")


def test_nothing_is_restored_during_a_deploy_or_when_the_app_does_not_stop(panel, admin, repo, engine, monkeypatch):
    did, aid = linked(panel, admin, repo, "mongo")
    b, mark = panel.backup_database(admin, did), len(engine.history)
    panel._claim(aid)
    with pytest.raises(PanelError, match="em andamento"):
        panel.restore_backup(admin, b["id"], "loja")
    panel.release(aid)
    monkeypatch.setattr(engine, "halt", lambda name: (False, "não respondeu"))
    with pytest.raises(PanelError, match="nada foi restaurado"):
        panel.restore_backup(admin, b["id"], "loja")
    assert after(engine, mark) == [("resume", "tb-demo-app")]
    assert aid not in panel._running and aid not in panel._restarting


@pytest.fixture
def compose_backup(panel, admin, repo, engine):
    repo.commit("compose", **{"docker-compose.yml": COMPOSE, "Dockerfile": "FROM node:22-alpine\nHEALTHCHECK CMD true\nUSER node\nCMD [\"node\"]\n"})
    aid = new_app(panel, admin, repo, name="almox", kind="compose")
    assert deploy(panel, aid)["status"] == "success"
    engine.volumes["tb-vol-almox-dados"] = "antes"
    b = panel.backup_volumes(admin, aid)[0]
    engine.volumes["tb-vol-almox-dados"] = "depois"
    return b


def test_compose_stops_the_database_before_its_files_change(panel, admin, engine, compose_backup):
    mark, vol = len(engine.history), "tb-vol-almox-dados"
    panel.restore_backup(admin, compose_backup["id"], "almox-dados")
    assert after(engine, mark) == [("halt", "tb-almox"), ("halt", "tb-almox.mongo"), ("vol-backup", vol), ("vol-restore", vol), ("resume", "tb-almox.mongo"), ("resume", "tb-almox")]
    assert engine.volumes[vol] == "antes"


def test_a_volume_that_fails_goes_back_to_what_it_was(panel, admin, engine, compose_backup, monkeypatch):
    good, asked = engine.restore_volume, []

    def broken_once(volume, folder, file):
        asked.append(file)
        if len(asked) > 1:
            return good(volume, folder, file)
        engine.volumes[volume] = ""
        return False, "no space left"
    monkeypatch.setattr(engine, "restore_volume", broken_once)
    with pytest.raises(PanelError, match="Os dados de antes foram mantidos"):
        panel.restore_backup(admin, compose_backup["id"], "almox-dados")
    assert engine.volumes["tb-vol-almox-dados"] == "depois" and engine.history[-1] == ("resume", "tb-almox")


def test_a_database_that_does_not_come_back_is_an_error(panel, admin, engine, compose_backup, monkeypatch):
    panel.settle_timeout, real = 0.1, engine.status
    monkeypatch.setattr(engine, "status", lambda name: "restarting" if name == "tb-almox.mongo" else real(name))
    with pytest.raises(PanelError, match="não voltou ao ar: tb-almox.mongo"):
        panel.restore_backup(admin, compose_backup["id"], "almox-dados")


# ------------------------------------------------------------------ o banco do backup foi removido
def mongo_file(path, *names):
    def text(key, value):
        v = value.encode() + b"\0"
        return b"\x02" + key + b"\0" + struct.pack("<i", len(v)) + v
    docs = [text(b"server_version", "7.0")] + [text(b"db", n) + text(b"collection", "a") for n in names]
    path.write_bytes(gzip.compress(b"\x6d\xe2\x99\x81" + b"".join(struct.pack("<i", len(d) + 5) + d + b"\0" for d in docs) + b"\xff" * 4 + text(b"db", "nos_dados")))
    return path


def test_the_backup_says_which_databases_it_has(tmp_path):
    f = mongo_file(tmp_path / "x.archive.gz", "admin", "velho")
    assert dbengines.engine_of(f) == "mongo"
    assert dbengines.rename_for({"engine": "mongo", "db_name": "novo"}, f) == ("velho", "novo")
    assert dbengines.rename_for({"engine": "mongo", "db_name": "velho"}, f) is None
    for names, why in ((("a", "b"), "mais de um banco"), ((), "não tem dados"), (("x;y",), "não consigo trocar")):
        with pytest.raises(ValueError, match=why):
            dbengines.rename_for({"engine": "mongo", "db_name": "novo"}, mongo_file(tmp_path / "y.archive.gz", *names))
    sql = tmp_path / "x.sql.gz"
    for head, engine in (("--\n-- PostgreSQL database dump", "postgres"), ("/*M!999999 */\n-- MariaDB dump 10", "mariadb"), ("-- MySQL dump 10", "mysql"), ("outra coisa", "")):
        sql.write_bytes(gzip.compress(f"{head}\nUSE `velho`;\n".encode()))
        assert dbengines.engine_of(sql) == engine
    assert dbengines.engine_of(tmp_path / "nenhum.sql.gz") == ""


def test_the_backup_of_a_removed_database_goes_to_another(panel, admin, engine):
    def head(name, kind):
        did = panel.create_database(admin, name, kind)
        engine.db_data[f"tb-db-{name}"] = f"-- {dbengines.engine_label(kind)} database dump\n{name}"
        return did
    old = head("velho", "postgres")
    b = panel.backup_database(admin, old)
    assert "gone" not in panel.backups("database", old)[0]
    panel.delete_database(admin, old)
    row = panel.backups("database", old)[0]
    assert row["gone"] and row["engine"] == "postgres"
    with pytest.raises(PanelError, match="escolha em qual banco"):
        panel.restore_backup(admin, b["id"], "velho")
    new, other = head("novo", "postgres"), head("outro", "mysql")
    assert new != old and not panel.backups("database", new)            # não herda os backups do removido
    with pytest.raises(PanelError, match="é de PostgreSQL, e o banco outro é MySQL"):
        panel.restore_backup(admin, b["id"], "outro", other)
    with pytest.raises(PanelError, match="destino: novo"):
        panel.restore_backup(admin, b["id"], "velho", new)
    r = panel.restore_backup(admin, b["id"], "novo", new)
    assert "velho" in engine.db_data["tb-db-novo"] and panel.db.one("SELECT ref_name FROM backups WHERE id=?", (r["safety_backup"],))["ref_name"] == "novo"


def test_a_new_database_with_the_same_number_or_name_is_told_apart(panel, admin, engine):
    old = panel.create_database(admin, "velho", "mongo")
    b = panel.backup_database(admin, old)
    panel.delete_database(admin, old)
    new = panel.create_database(admin, "novo", "mysql")
    panel.db.x("UPDATE databases SET id=? WHERE id=?", (old, new))       # como o painel antigo deixava
    row = panel.backups("database", old)[0]
    assert row["gone"] and row["engine"] == "mongo"
    with pytest.raises(PanelError, match="escolha em qual banco"):
        panel.restore_backup(admin, b["id"], "velho")
    again = panel.create_database(admin, "velho", "mongo")
    assert "gone" not in panel.backups("database", old)[0]
    panel.restore_backup(admin, b["id"], "velho")
    assert again != old and engine.history[-1] == ("restore", "tb-db-velho")
