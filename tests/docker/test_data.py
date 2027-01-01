"""Dados com Docker de verdade: backup, ensaio e restauração dos bancos, volta ao minuto e pastas de um serviço do Catálogo."""
import gzip
import json
import time
from datetime import datetime

import pytest

from conftest import docker, in_box
from helpers import new_app


def ready(panel, did):
    """Espera o banco atender de vez: na primeira subida, a imagem liga, prepara os dados e liga de novo."""
    d = panel._db(did)
    for _ in range(2):
        panel._wait_db(d)
        time.sleep(1)
    return d


SHELL = {       # como gravar, contar e apagar em cada banco, pelo cliente que vem na imagem
    "postgres": ("psql -U {db_user} -d {db_name} -Atc \"create table a(x int); insert into a select generate_series(1,500)\"", "psql -U {db_user} -d {db_name} -Atc 'select count(*) from a'",
                 "psql -U {db_user} -d {db_name} -Atc 'drop table a; create table depois(y int)'", "500"),
    "mysql": ("MYSQL_PWD=$MYSQL_ROOT_PASSWORD mysql -uroot {db_name} -e 'create table a(x int); insert into a values (1),(2),(3)'", "MYSQL_PWD=$MYSQL_ROOT_PASSWORD mysql -uroot {db_name} -Ne 'select count(*) from a'",
              "MYSQL_PWD=$MYSQL_ROOT_PASSWORD mysql -uroot {db_name} -e 'drop table a'", "3"),
    "mariadb": ("MYSQL_PWD=$MARIADB_ROOT_PASSWORD mariadb -uroot {db_name} -e 'create table a(x int); insert into a values (1),(2),(3)'", "MYSQL_PWD=$MARIADB_ROOT_PASSWORD mariadb -uroot {db_name} -Ne 'select count(*) from a'",
                "MYSQL_PWD=$MARIADB_ROOT_PASSWORD mariadb -uroot {db_name} -e 'drop table a'", "3"),
    "mongo": ("mongosh --quiet -u $MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin {db_name} --eval 'db.a.insertMany([{{x:1}},{{x:2}}]).acknowledged'",
              "mongosh --quiet -u $MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin {db_name} --eval 'db.a.countDocuments()'",
              "mongosh --quiet -u $MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin {db_name} --eval 'db.a.drop()'", "2"),
    "redis": ("redis-cli set a 1; redis-cli set b 2", "redis-cli dbsize", "redis-cli del a", "2"),
}


@pytest.mark.parametrize("engine", SHELL)
def test_backup_is_rehearsed_and_brings_the_data_back(panel, admin, tag, engine):
    did = panel.create_database(admin, f"{engine}-{tag}", engine)
    d = ready(panel, did)
    write, count, spoil, want = (c if c.isdigit() else c.format(**{k: d[k] for k in ("db_user", "db_name")}) for c in SHELL[engine])
    in_box(d["container"], write)
    assert in_box(d["container"], count).splitlines()[-1] == want
    backup = panel.backup_database(admin, did)
    ok, said = panel.restore_test(backup)[:2]
    assert ok, said                                             # o ensaio mensal: outro container, sem tocar no banco do ar
    in_box(d["container"], spoil)
    panel.restore_backup(admin, backup["id"], d["name"])
    ready(panel, did)
    assert in_box(d["container"], count).splitlines()[-1] == want
    assert not docker("ps", "-aq", "--filter", "label=opsteira.trial=1", "--filter", f"name={tag}")
    panel.delete_database(admin, did)
    assert docker("volume", "ls", "-q", "--filter", f"name={tag}") == d["container"] and not docker("ps", "-aq", "--filter", f"name={tag}")      # remover o banco não apaga os dados


def test_postgres_survives_a_broken_backup(panel, admin, tag):
    did = panel.create_database(admin, f"firme-{tag}", "postgres")
    d = ready(panel, did)

    def sql(text):
        return in_box(d["container"], f"psql -U {d['db_user']} -d {d['db_name']} -Atc \"{text}\"")
    sql("create table a as select generate_series(1,100) x")
    backup = panel.backup_database(admin, did)
    f = panel.cfg.backups_dir / backup["file"]
    f.write_bytes(gzip.compress(gzip.decompress(f.read_bytes()) + b"\nselect nada_disso();\n"))
    panel.db.x("UPDATE backups SET sha256='' WHERE id=?", (backup["id"],))
    sql("insert into a values (101)")
    with pytest.raises(panel.Error):
        panel.restore_backup(admin, backup["id"], d["name"])
    assert sql("select count(*) from a") == "101" and sql("select count(*) from pg_database where not datistemplate") == "2"       # intacto e sem sobras


def test_postgres_goes_back_to_the_minute(panel, admin, tag):
    did = panel.create_database(admin, f"volta-{tag}", "postgres")
    d = ready(panel, did)

    def sql(text):
        return in_box(d["container"], f"psql -U {d['db_user']} -d {d['db_name']} -Atc \"{text}\"")

    def job():
        end = time.time() + 90
        while panel._pitr_jobs[did]["running"] and time.time() < end:
            time.sleep(0.2)
        assert not panel._pitr_jobs[did]["running"] and not panel._pitr_jobs[did]["error"], panel._pitr_jobs[did]
    sql("create table pedido as select generate_series(1,2000) x")
    panel.pitr_set(admin, did, {"days": 3})
    job()
    time.sleep(1.5)
    sql("insert into pedido values (9999)")
    time.sleep(1.5)
    moment = datetime.now(panel._tz()).isoformat(timespec="milliseconds")
    time.sleep(1.5)
    sql("delete from pedido")
    sql("create table lixo(i int)")
    panel.pitr_back(admin, did, {"at": moment, "restore": True, "confirm": d["name"]})
    job()
    assert sql("select count(*), max(x) from pedido") == "2001|9999" and sql("select to_regclass('lixo') is null") == "t"
    panel.pitr_set(admin, did, {"days": 0})
    assert sql("select count(*) from pedido") == "2001" and not panel.engine.volumes_with(f"tb-minuto-{d['name']}")


def test_service_folders_come_back_with_owner_and_permissions(panel, admin, tag, tmp_path):
    disk = tmp_path / "disco"
    disk.mkdir()
    lid = panel.db.x("INSERT INTO storage_locations(name,path) VALUES('disco',?)", (str(disk),))
    name, box, base = f"midia-{tag}", f"tb-svc-midia-{tag}", disk / "opsteira" / f"svc-midia-{tag}"
    mounts = [[str(base / "1-config"), "/config"], [str(base / "2-dados"), "/srv/meus dados"]]
    assert panel.engine.ensure_dirs(str(disk), [f"opsteira/svc-{name}/{d}" for d in ("1-config", "2-dados")], "busybox:1.36")[0]
    keep = ["sh", "-c", "trap 'exit 0' TERM; sleep 9999 & wait"]
    panel.engine.start_service(box, "busybox:1.36", {}, [], mounts, keep)
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,storage_id,data_base,mounts,status,source,item_key,created_at,command) VALUES(?,'Mídia','busybox:1.36',?,?,?,?,?,'running','x','midia',1,?)",
                     (name, box, panel.db.seal("{}"), lid, str(base), json.dumps(mounts), json.dumps(keep)))
    in_box(box, "cd /config && echo antes > a.txt && chown 1234:4321 a.txt && chmod 600 a.txt && ln -s a.txt atalho && mkdir 'com espaço' && echo x > 'com espaço/ção.txt' && echo d > '/srv/meus dados/d'")
    look = "cd /config && find . -exec stat -c '%n %a %u:%g %F' {} + | sort; cat a.txt 'com espaço/ção.txt' '/srv/meus dados/d'"
    before = in_box(box, look)
    assert "1234:4321" in before
    backup = panel.backup_service_now(admin, sid)
    assert panel.restore_test(backup)[0]
    in_box(box, "cd /config && rm -rf 'com espaço' atalho && echo depois > a.txt && echo novo > novo")
    panel.restore_backup(admin, backup["id"], name)
    assert in_box(box, look) == before and panel.engine.status(box) == "running"
    docker("run", "--rm", "-v", f"{disk}:/d", "busybox:1.36", "rm", "-rf", "/d/opsteira")        # arquivos de outro dono: o pytest não conseguiria apagar


WRITER = """FROM mongo:7
USER mongodb
ENTRYPOINT []
CMD ["mongosh", "--quiet", "--nodb", "--eval", "const d = connect(process.env.MONGODB_URI); let i = 0; while (true) { try { d.conta.updateOne({_id: 'pedido'}, {$inc: {n: 1}}, {upsert: true}); d.item.updateOne({_id: i++ % 50}, {$set: {novo: 1}}, {upsert: true}) } catch (e) { sleep(50) } }"]
"""


def mongo(d, code, db=""):
    return in_box(d["container"], f"mongosh --quiet -u $MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin {db or d['db_name']} --eval '{code}'").splitlines()[-1]


def test_mongo_is_restored_with_an_app_that_never_stops_writing(panel, admin, tag, repo):
    d = ready(panel, panel.create_database(admin, f"uso-{tag}", "mongo"))
    mongo(d, "for (let i = 0; i < 2000; i++) db.item.insertOne({_id: i})")
    backup = panel.backup_database(admin, d["id"])
    repo.commit("grava sem parar", Dockerfile=WRITER)
    aid = new_app(panel, admin, repo, name=f"grava-{tag}", kind="worker")
    panel.link_database(admin, aid, d["id"])
    panel.start_deploy("teste", aid)
    assert panel.wait_idle(120)
    box, count = f"tb-grava-{tag}", "db.conta.findOne().n"
    before = int(mongo(d, count))
    time.sleep(1)
    assert int(mongo(d, count)) > before                       # está gravando de verdade
    mongo(d, "db.item.deleteMany({_id: {$gte: 100}})")
    panel.restore_backup(admin, backup["id"], d["name"])
    assert mongo(d, "db.item.countDocuments()") == "2000" and panel.engine.status(box) == "running"


COMPOSE = """services:
  web:
    build: .
    ports: ["3000:3000"]
    depends_on: [mongo]
  mongo:
    image: mongo:7
    volumes: ["dados:/data/db"]
volumes:
  dados:
"""


def test_the_database_of_a_compose_app_comes_back_and_survives_a_restart(panel, admin, tag, repo):
    repo.commit("compose", **{"docker-compose.yml": COMPOSE})
    aid = new_app(panel, admin, repo, name=f"almox-{tag}", kind="compose")
    panel.start_deploy("teste", aid)
    assert panel.wait_idle(120)
    box = f"tb-almox-{tag}.mongo"

    def ask(code):
        return in_box(box, f"mongosh --quiet gap --eval '{code}'").splitlines()[-1]

    def up():
        end = time.time() + 40
        while ask("db.adminCommand({ping: 1}).ok") != "1" and time.time() < end:
            time.sleep(0.5)
    up()
    ask("db.item.insertMany([...Array(5000).keys()].map(n => ({n, t: \"x\".repeat(300)})))")
    backup = panel.backup_volumes(admin, aid)[0]
    ask("db.item.deleteMany({n: {$gte: 1000}}); db.nova.insertOne({a: 1})")
    panel.restore_backup(admin, backup["id"], backup["ref_name"])
    for _ in range(2):
        up()
        assert ask("print(db.item.find().toArray().length, db.getCollectionNames())") == "5000 [ 'item' ]"
        docker("restart", box)
    assert panel.engine.status(f"tb-almox-{tag}") == "running"


@pytest.mark.parametrize("engine", ["postgres", "mysql", "mariadb", "mongo", "redis"])
def test_the_backup_of_a_removed_database_goes_into_another_one(panel, admin, tag, engine):
    write, count, _, want = SHELL[engine]

    def run(d, command):
        return in_box(d["container"], command.format(**{k: d[k] for k in ("db_user", "db_name")})).splitlines()[-1:]
    old = ready(panel, panel.create_database(admin, f"velho-{tag}", engine))
    run(old, write)
    backup = panel.backup_database(admin, old["id"])
    panel.delete_database(admin, old["id"])
    new = ready(panel, panel.create_database(admin, f"novo-{tag}", engine))
    assert panel.backups("database", old["id"])[0]["engine"] == engine
    panel.restore_backup(admin, backup["id"], new["name"], new["id"])
    ready(panel, new["id"])
    assert run(new, count) == [want]
