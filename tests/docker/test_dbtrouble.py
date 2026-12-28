"""Bancos de verdade que não ligam, e o MongoDB 4.4, que atende os servidores sem AVX."""
import time

import pytest

from conftest import docker
from panel import dbengines, dbquery


@pytest.fixture
def admin(panel):
    return dict(panel.db.one("SELECT * FROM users WHERE username='admin'"))


def trouble(panel, did, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        found = panel.database_now(panel._db(did))["trouble"]
        if found:
            return found
        time.sleep(1)
    raise AssertionError("o banco ficou no ar")


def test_data_from_another_version(panel, admin, tag):
    did = panel.create_database(admin, tag, "postgres", version="14")
    panel._wait_db(panel._db(did), 120)
    panel.db.x("UPDATE databases SET image='postgres:16-alpine' WHERE id=?", (did,))
    assert panel._recreate_database(panel._db(did))[0]
    t = trouble(panel, did)
    assert t["title"] == "Dados de outra versão" and "incompatible" in t["evidence"]


def test_without_avx(panel, admin, tag, monkeypatch):
    """O `mongod` é trocado por um que morre como em um processador sem AVX; a troca de versão recria o container com a imagem 4.4 de verdade."""
    did = panel.create_database(admin, tag, "mongo", version="7")
    d = panel._db(did)
    docker("rm", "-f", d["container"])
    docker("volume", "rm", "-f", d["volume"])
    docker("run", "-d", "--name", d["container"], "--network", panel.cfg.network, "--restart", "unless-stopped", "-v", f"{d['volume']}:/data/db", "--entrypoint", "sh", "mongo:7", "-c",
           "echo 'WARNING: MongoDB 5.0+ requires a CPU with AVX support'; exit 132")
    assert trouble(panel, did)["switch_to"] == "4.4"
    monkeypatch.setattr(panel.engine, "no_avx", lambda: True)
    panel.database_switch(admin, did, "4.4")
    d = panel._db(did)
    panel._wait_db(d, 120)
    assert panel.database_page(admin, did)["usage"]["version"].startswith("4.4")
    script = dbquery.MONGO_LOGIN + f"const b = db.getSiblingDB('{d['db_name']}'); b.clientes.insertMany([{{_id: ObjectId('65a100000000000000000001'), nome: 'João'}}, {{_id: 2, nome: 'Zoé', n: NumberLong(5)}}])"
    ok, out = panel.engine.exec(d["container"], dbquery._mongosh(script))
    assert ok, out
    assert len(panel.database_rows(admin, did, "clientes")["rows"]) == 2
    assert len(panel.database_query(admin, did, '{"_id": {"$oid": "65a100000000000000000001"}}', "clientes")["rows"]) == 1
    copy = panel.backup_database(admin, did)
    assert panel._db_content(d) == 1
    panel.database_password(admin, did)
    d = panel._db(did)
    panel._wait_db(d, 120)
    assert panel.engine.exec(d["container"], dbquery._mongosh(dbquery.MONGO_LOGIN + f"db.getSiblingDB('{d['db_name']}').clientes.drop()"))[0]
    panel.restore_backup(admin, copy["id"], d["name"])
    assert len(panel.database_rows(admin, did, "clientes")["rows"]) == 2
    assert dbengines.needs_avx("mongo:7") and panel.database_now(panel._db(did))["trouble"] is None
