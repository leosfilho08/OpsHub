"""MariaDB e MongoDB como bancos do painel: criação, backup, restauração e os que já estavam instalados pelo catálogo."""
import json
import os
import re

import pytest
from helpers import ADMIN_PW

from panel import dbengines, storage
from panel.config import Config
from panel.service import Panel

DAY = 86400


@pytest.fixture
def disk(panel, admin, tmp_path, monkeypatch):
    path, mounts = tmp_path / "ssd", tmp_path / "mounts"
    path.mkdir()
    mounts.write_text(f"/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 {path} ext4 rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(mounts))
    monkeypatch.setattr(storage, "FORBIDDEN", tuple(f for f in storage.FORBIDDEN if f != "/tmp"))
    return {"path": str(path), "id": panel.storage_add(admin, {"name": "ssd1", "path": str(path)})}


def old_install(panel, disk, name, image, env, mount, port, expose=0, command=None):
    """Deixa o banco de dados como o painel antigo deixava: um serviço genérico, com o container no ar."""
    src = f"{disk['path']}/terabits/svc-{name}/1-dados"
    os.makedirs(src)
    panel.engine.start_service(f"tb-svc-{name}", image, env, [(16001, port, "tcp")], [(src, mount)], command)
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,command,storage_id,data_base,mounts,status,source,item_key,expose,is_db,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (name, name, image, f"tb-svc-{name}", panel.db.seal(json.dumps(env)), json.dumps(command) if command else None, disk["id"], f"{disk['path']}/terabits/svc-{name}",
                      json.dumps([[src, mount]]), "running", "embutido", name, expose, 1, 1.0))
    panel.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,?,?)", (sid, 16001, port, "tcp"))
    return sid


def reopen(panel, engine):
    return Panel(Config(data_dir=panel.cfg.data_dir, allow_local_repos=True, port_base=panel.cfg.port_base, temp_port_base=panel.cfg.temp_port_base, background=False), engine)


@pytest.mark.parametrize("name,ext,variable,scheme", [("mariadb", ".sql.gz", "DATABASE_URL", "mysql://app:"), ("mongo", ".archive.gz", "MONGODB_URI", "mongodb://app:")])
def test_install_from_catalog_has_automatic_backup_and_restore(panel, admin, engine, disk, name, ext, variable, scheme):
    item = next(i for i in panel.catalog_search("") if i["source"] == "embutido" and i["key"] == name)
    res = panel.catalog_install(admin, item["id"], {"name": "loja", "storage_id": disk["id"]})
    assert res["kind"] == "database" and not panel.services_list()
    assert panel.database_reveal(admin, res["id"])["url_internal"].startswith(scheme)
    engine.db_data["tb-db-loja"] = "CLIENTES"
    panel.backup_tick()                                                              # ninguém pediu: é o agendamento padrão
    b = panel.backups("database", res["id"])[0]
    assert b["trigger"] == "schedule" and b["status"] == "ok" and b["file"].endswith(ext)
    engine.db_data["tb-db-loja"] = "ESTRAGADO"
    panel.restore_backup(admin, b["id"], "loja")
    assert engine.db_data["tb-db-loja"] == "CLIENTES"
    app = panel.create_app(admin, {"name": "vitrine", "repo_url": "https://example.com/x.git", "container_port": 3000})
    panel.link_database(admin, app, res["id"])
    assert panel.effective_env(app)[variable].startswith(scheme)


def test_databases_installed_before_are_adopted_without_touching_the_container(panel, admin, engine, disk):
    env = {"MARIADB_ROOT_PASSWORD": "raiz-secreta", "MARIADB_DATABASE": "app", "MARIADB_USER": "app", "MARIADB_PASSWORD": "senha@do/app"}
    old_install(panel, disk, "maria", "mariadb:11", env, "/var/lib/mysql", 3306, expose=1, command=["--max-connections=50"])
    before = engine.dbs["tb-svc-maria"]
    p = reopen(panel, engine)
    adm = p.auth(p.login("admin", ADMIN_PW)[0])
    d = p.databases(adm)[0]
    assert (d["name"], d["engine"], d["host"], d["port"], d["exposed"]) == ("maria", "mariadb", "tb-svc-maria", 16001, True)
    assert engine.dbs["tb-svc-maria"] is before and not p.services_list()
    assert p.database_reveal(adm, d["id"])["url_local"] == "mysql://app:senha%40do%2Fapp@127.0.0.1:16001/app"
    raw = p.db.conn.execute("SELECT origin FROM databases").fetchone()[0]
    assert "raiz-secreta" not in raw                                                 # guardado cifrado
    p.backup_tick()
    assert p.backups("database", d["id"])[0]["status"] == "ok"
    # se o container sumir, volta igual: mesma senha do administrador, mesma pasta, mesmo comando e mesma exposição
    engine.stop("tb-svc-maria")
    p.database_action(adm, d["id"], "start")
    again = engine.dbs["tb-svc-maria"]
    assert again["env"] == env and again["cmd"] == ["--max-connections=50"] and again["bind"] == "0.0.0.0" and [tuple(m) for m in again["mounts"]] == [tuple(m) for m in before["mounts"]]
    assert len(reopen(p, engine).databases(adm)) == 1                                # abrir de novo não repete nada
    p.delete_database(adm, d["id"], delete_data=True)
    assert not os.path.exists(f"{disk['path']}/terabits/svc-maria")


def test_what_cannot_be_recognized_stays_as_a_service(panel, admin, engine, disk):
    old_install(panel, disk, "semsenha", "mariadb:11", {"MARIADB_RANDOM_ROOT_PASSWORD": "1"}, "/var/lib/mysql", 3306)
    old_install(panel, disk, "chaves", "valkey/valkey:8-alpine", {"VALKEY_PASSWORD": "x"}, "/data", 6379)
    p = reopen(panel, engine)
    assert {s["name"] for s in p.services_list()} == {"semsenha", "chaves"}


def test_recognizes_the_variables_of_each_image():
    r = dbengines.recognize("lscr.io/linuxserver/mariadb:10.11", {"MYSQL_ROOT_PASSWORD": "a", "MYSQL_DATABASE": "wp"})
    assert (r["engine"], r["db_user"], r["db_password"], r["db_name"]) == ("mariadb", "root", "a", "wp")
    r = dbengines.recognize("bitnami/mongodb:7.0", {"MONGODB_ROOT_PASSWORD": "b"})
    assert (r["engine"], r["db_user"], r["db_password"]) == ("mongo", "root", "b")
    assert dbengines.recognize("mongo:7", {})["db_user"] == ""                       # sem senha: aberto, mas ainda dá para salvar
    assert dbengines.recognize("mongo-express:1", {"MONGO_INITDB_ROOT_PASSWORD": "x"}) is None


def test_passwords_never_go_on_the_command_line():
    for engine in dbengines.DB_ENGINES:
        d = {"engine": engine, "db_user": "app", "db_password": "SENHA-SECRETA", "db_name": "loja", "container": "c"}
        commands = [dbengines.ready_command(d)] + ([] if engine == "redis" else [dbengines.dump_command(d), dbengines.restore_command(d)])
        assert not any("SENHA-SECRETA" in part for c in commands for part in c)


def test_builtin_catalog_items_follow_the_panel_version(panel, engine):
    panel.db.x("UPDATE catalog_items SET description='antiga' WHERE key='mariadb'")
    panel.db.set_setting("catalog_builtin", "")
    p = reopen(panel, engine)
    item = next(i for i in p.catalog_search("") if i["source"] == "embutido" and i["key"] == "mariadb")
    assert re.search("Integrado", item["description"])
