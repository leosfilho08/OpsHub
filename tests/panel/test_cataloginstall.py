"""Instalações do catálogo em segundo plano, página dos serviços e mudança de local dos dados."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from panel import storage
from panel.errors import PanelError
from panel.imagepull import PullProgress, friendly
from panel.service import Panel
from panel.services import http_scheme

from test_catalog import disk  # noqa: F401  (fixture)

STACK = {"compose": "services:\n  web:\n    image: \"nginx:1.27\"\n    ports:\n      - \"80\"\n", "files": {}, "main": "web", "port": 80,
         "services": [{"name": "web", "image": "nginx:1.27"}, {"name": "db", "image": "redis:7"}], "volumes": []}


@pytest.fixture
def loc(panel, admin, disk):  # noqa: F811
    panel.install_watch = 0.05
    return panel.storage_add(admin, {"name": "ssd1", "path": disk})


def item_id(panel, title):
    return next(i["id"] for i in panel.catalog_search(title) if i["title"] == title and i["source"] == "embutido")


def wait(panel, admin, iid, *status, limit=15):
    end = time.time() + limit
    while time.time() < end:
        d = panel.install_get(admin, iid)
        if d["status"] in status:
            return d
        time.sleep(0.02)
    raise AssertionError(f"não chegou em {status}: {d}")


# ------------------------------------------------------------------ leitura do docker pull
def test_pull_lines_become_a_fraction_that_never_goes_back():
    p, seen = PullProgress(), []
    a, b, c = "a" * 12, "b" * 12, "c" * 12
    for ln in ("latest: Pulling from library/x", f"{a}: Pulling fs layer", f"{b}: Already exists", f"\x1b[1A\x1b[2K\r{a}: Downloading [==>   ]  10MB/100MB", f"{a}: Downloading [=====>]  90MB/100MB",
               f"{c}: Pulling fs layer", f"{a}: Download complete", f"{c}: Downloading  2.5kB/5kB", f"{c}: Download complete", f"{a}: Extracting 3 s", f"{a}: Pull complete", f"{c}: Pull complete"):
        p.feed(ln)
        seen.append(p.snapshot()["fraction"])
    assert seen == sorted(seen) and seen[-1] == 1.0
    end = p.snapshot()
    assert end["layers"] == 2 and end["layers_done"] == 2 and end["total"] == 100_005_000 and end["phase"] == "extract"
    assert not p.feed("Status: Downloaded newer image for x")


def test_pull_errors_are_explained_in_portuguese():
    assert "disco do Docker está cheio" in friendly("write /var/lib: no space left on device")
    assert "limitou" in friendly("toomanyrequests: You have reached your unauthenticated pull rate limit")
    assert "internet" in friendly("dial tcp: lookup registry-1.docker.io: i/o timeout")
    assert friendly("algo novo") == "algo novo"


# ------------------------------------------------------------------ instalação
def test_install_runs_in_background_and_can_be_followed(panel, admin, loc, engine):
    engine.shared["pull_delay"] = 0.03
    begin = time.time()
    iid = panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    assert time.time() - begin < 0.5                                            # quem clicou não espera o download
    seen = set()
    while (d := panel.install_get(admin, iid))["status"] in ("queued", "running"):
        seen.add(d["percent"])
        time.sleep(0.02)
    assert len(seen) > 3 and d["status"] == "done" and d["percent"] == 100
    assert [s["state"] for s in d["steps"]] == ["done"] * 3
    assert d["ref_kind"] == "service" and d["result"]["ports"] and "Baixando memcached" in d["log"]
    assert any(m["title"] == "Memcached instalado" for m in panel.inbox_list(admin)["items"])


def test_form_errors_come_back_at_once_and_nothing_is_created(panel, admin, loc):
    vid = item_id(panel, "Valkey")
    for bad in ({"name": "x"}, {"name": "valkey1"}, {"name": "valkey1", "storage_id": 999}, {"name": "valkey1", "storage_id": loc, "env": {"NADA": "1"}}):
        with pytest.raises(PanelError):
            panel.install_start(admin, vid, bad)
    assert panel.installs_list(admin) == []


def test_same_name_twice_is_refused_while_the_first_downloads(panel, admin, loc, engine):
    engine.shared["pull_delay"] = 0.1
    iid = panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    with pytest.raises(PanelError) as e:
        panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    assert e.value.status == 409
    panel.install_cancel(admin, iid)
    wait(panel, admin, iid, "cancelled")


def test_cancel_stops_the_download_and_retry_finishes(panel, admin, loc, engine):
    engine.shared["pull_delay"] = 0.1
    iid = panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    panel.install_cancel(admin, iid)
    assert wait(panel, admin, iid, "cancelled") and panel.services_list() == []
    engine.shared["pull_delay"] = 0
    panel.install_retry(admin, iid)
    assert wait(panel, admin, iid, "done")["ref_id"] == panel.services_list()[0]["id"]


def test_failed_download_explains_and_creates_nothing(panel, admin, loc, engine):
    engine.shared["missing_images"] = {"memcached:1.6-alpine"}
    iid = panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    d = wait(panel, admin, iid, "failed")
    assert "imagem que não existe mais" in d["error"] and "manifest unknown" in d["log"]
    assert d["steps"][0]["state"] == "failed" and panel.services_list() == []


def test_container_that_does_not_stay_up_is_not_reported_as_installed(panel, admin, loc, engine, monkeypatch):
    panel.install_watch = 0.2
    monkeypatch.setattr(type(engine), "status", lambda self, name: "restarting")
    iid = panel.install_start(admin, item_id(panel, "Memcached"), {"name": "mem1"})
    d = wait(panel, admin, iid, "failed")
    assert "não fica ligado" in d["error"] and d["steps"][2]["state"] == "failed" and "logs de tb-svc-mem1" in d["log"]


def test_retry_after_the_service_exists_keeps_the_passwords(panel, admin, loc, engine, monkeypatch):
    good = type(engine).start_service
    monkeypatch.setattr(type(engine), "start_service", lambda self, *a, **k: (False, "port is already allocated"))
    iid = panel.install_start(admin, item_id(panel, "Valkey"), {"name": "cache1", "storage_id": loc})
    d = wait(panel, admin, iid, "failed")
    before = panel.service_reveal(admin, d["ref_id"])["env"]
    monkeypatch.setattr(type(engine), "start_service", good)
    panel.install_retry(admin, iid)
    wait(panel, admin, iid, "done")
    assert panel.service_reveal(admin, d["ref_id"])["env"] == before and engine.dbs["tb-svc-cache1"]["env"] == before


def test_generated_passwords_only_go_to_who_installed_and_stay_sealed(panel, admin, loc):
    iid = panel.install_start(admin, item_id(panel, "Valkey"), {"name": "cache1", "storage_id": loc})
    pw = wait(panel, admin, iid, "done")["result"]["generated"]["VALKEY_PASSWORD"]
    raw = dict(panel.db.conn.execute("SELECT * FROM catalog_installs WHERE id=?", (iid,)).fetchone())
    assert len(pw) >= 20 and pw not in json.dumps(raw) and raw["payload"] == ""
    assert pw not in json.dumps(panel.installs_list(admin))
    other = panel.install_get({"username": "outra", "role": "admin"}, iid)["result"]
    assert other["generated"] == {} and other["hidden_passwords"]
    with pytest.raises(PanelError):
        panel.installs_list({"username": "dev", "role": "dev"})
    panel.install_dismiss(admin, iid)
    assert panel.installs_list(admin) == [] and panel.services_list()


def test_integrated_database_goes_to_the_databases_page(panel, admin, loc):
    iid = panel.install_start(admin, item_id(panel, "PostgreSQL"), {"name": "pg1", "storage_id": loc})
    d = wait(panel, admin, iid, "done")
    assert d["ref_kind"] == "database" and d["ref_id"] == panel.databases(admin)[0]["id"]


def test_app_with_many_services_downloads_every_image_and_follows_the_deploy(panel, admin, loc, engine, monkeypatch):
    sid = panel.db.one("SELECT id FROM catalog_sources WHERE builtin=1")["id"]
    spec = dict(title="Loja", description="", image="nginx:1.27", env=[], ports=[], volumes=[], command=None, warnings=[], unsupported="", engine=None, is_db=False, stack=STACK)
    iid = panel.db.x("INSERT INTO catalog_items(source_id,key,title,image,spec) VALUES(?,?,?,?,?)", (sid, "loja", "Loja", "nginx:1.27", json.dumps(spec)))
    made = {}

    def fake_install(actor, item, name, env, generated, discard=False):
        aid = panel.db.x("INSERT INTO apps(name,slug,repo_url) VALUES(?,?,'x')", (name, name))
        made["dep"] = panel.db.x("INSERT INTO deployments(app_id,status) VALUES(?,'running')", (aid,))
        return {"kind": "app", "id": aid, "deployment": made["dep"], "generated": generated, "ports": []}
    monkeypatch.setattr(panel, "stack_install", fake_install)
    job = panel.install_start(admin, iid, {"name": "loja"})
    end = time.time() + 10
    while not made and time.time() < end:
        time.sleep(0.02)
    assert [r for r in engine.shared["pull_attempts"]] == ["nginx:1.27", "redis:7"]
    assert panel.install_get(admin, job)["status"] == "running"
    panel.db.x("UPDATE deployments SET status='failed', note='sem porta' WHERE id=?", (made["dep"],))
    d = wait(panel, admin, job, "failed")
    assert "sem porta" in d["error"] and d["ref_kind"] == "app"


def test_panel_restart_marks_the_install_as_interrupted(panel, engine, admin):
    iid = panel.db.x("INSERT INTO catalog_installs(name,title,kind,status,step,created_at) VALUES('mem1','Memcached','service','running','image',?)", (time.time(),))
    p2 = Panel(panel.cfg, engine)
    d = p2.install_get(admin, iid)
    assert d["status"] == "failed" and "reiniciado" in d["error"]


# ------------------------------------------------------------------ valores que a loja sugere
def test_example_address_and_erased_fields_do_not_become_variables(panel, admin, loc, engine):
    sid = panel.db.one("SELECT id FROM catalog_sources WHERE builtin=1")["id"]
    env = [dict(name=n, label=n, default=v, preset=False, secret=False) for n, v in (("URL", "http://192.168.0.5"), ("TZ", "Etc/UTC"), ("COR", "azul"))]
    spec = dict(title="Tela", description="[Tela](https://x.y) é **boa**", image="tela:1", env=env, ports=[{"container": 8096, "proto": "tcp"}], volumes=[], command=None, warnings=[], unsupported="", engine=None, is_db=False)
    iid = panel.db.x("INSERT INTO catalog_items(source_id,key,title,image,spec) VALUES(?,?,?,?,?)", (sid, "tela", "Tela", "tela:1", json.dumps(spec)))
    d = panel.catalog_item(iid)
    assert d["description"] == "Tela é boa" and d["env"][0]["default"] == "" and d["env"][0]["example"] == "http://192.168.0.5"
    panel.catalog_install(admin, iid, {"name": "tela", "env": {"COR": ""}})
    assert engine.dbs["tb-svc-tela"]["env"] == {"TZ": "Etc/UTC"}


# ------------------------------------------------------------------ página, acesso e local dos dados
class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_service_page_is_the_port_that_answers_http(panel, admin, loc):
    srv = HTTPServer(("127.0.0.1", 0), Hello)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        assert http_scheme(port) == "http"
        panel.catalog_install(admin, item_id(panel, "Memcached"), {"name": "mem1"})
        sid = panel.services_list()[0]["id"]
        panel.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,8096,'tcp')", (sid, port))
        panel._svc_web.clear()
        assert panel.services_list()[0]["web"] == {"port": port, "scheme": "http", "ready": True}
    finally:
        srv.shutdown()
        srv.server_close()
    assert http_scheme(port, 0.2) == ""


def test_expose_recreates_with_the_same_ports_and_data(panel, admin, loc, engine):
    sid = panel.catalog_install(admin, item_id(panel, "Valkey"), {"name": "cache1", "storage_id": loc})["id"]
    before = dict(engine.dbs["tb-svc-cache1"])
    panel.service_expose(admin, sid, True)
    now = engine.dbs["tb-svc-cache1"]
    assert now["bind"] == "0.0.0.0" and all(now[k] == before[k] for k in ("env", "ports", "mounts", "image", "cmd"))
    assert panel.services_list()[0]["expose"]
    with pytest.raises(PanelError):
        panel.service_expose({"username": "dev", "role": "dev"}, sid, False)


def test_temporary_folder_is_refused_for_new_locations():
    for path in ("/var/tmp", "/var/tmp/dados"):
        with pytest.raises(ValueError, match="temporária"):
            storage.validate_path(path)
    assert storage.is_temporary("/var/tmp/opsteira/svc-x") and not storage.is_temporary("/var/tmpdados")


def test_move_copies_keeps_the_old_data_and_restarts_there(panel, admin, loc, disk, tmp_path, engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(storage, "TEMPORARY", ("/var/tmp",))                    # a pasta dos testes fica em /tmp
    other = tmp_path / "outro"
    other.mkdir()
    new = panel.storage_add(admin, {"name": "outro", "path": str(other), "allow_system_disk": True})
    sid = panel.catalog_install(admin, item_id(panel, "Valkey"), {"name": "cache1", "storage_id": loc})["id"]
    folder = next(iter(os.listdir(f"{disk}/opsteira/svc-cache1")))
    with open(f"{disk}/opsteira/svc-cache1/{folder}/dump.rdb", "w") as f:
        f.write("dados")
    engine.shared["fail_copy"] = True
    bad = wait(panel, admin, panel.service_move_start(admin, sid, new), "failed")
    assert "voltou para onde estava" in bad["error"] and engine.dbs["tb-svc-cache1"]["mounts"][0][0].startswith(disk)
    engine.shared["fail_copy"] = False
    panel.install_retry(admin, bad["id"])
    done = wait(panel, admin, bad["id"], "done")
    svc = panel.services_list()[0]
    assert svc["data_base"] == f"{other}/opsteira/svc-cache1" == done["result"]["moved_to"] and svc["storage"]["name"] == "outro"
    assert engine.dbs["tb-svc-cache1"]["mounts"][0][0] == f"{other}/opsteira/svc-cache1/{folder}"
    for base in (disk, other):
        assert open(f"{base}/opsteira/svc-cache1/{folder}/dump.rdb").read() == "dados"
    with pytest.raises(PanelError):
        panel.service_move_start(admin, sid, new)                               # já está lá
