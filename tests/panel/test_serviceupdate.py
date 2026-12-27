"""Atualizar um aplicativo do Catálogo: achar a versão nova, copiar antes e voltar a anterior quando a nova não funciona."""
import hashlib
import time

import pytest
from helpers import catalog_service

from panel.errors import PanelError
from panel.serviceupdate import newer

ACTOR = {"username": "dev", "role": "dev"}


def wait(panel, admin, iid):
    for _ in range(400):
        d = panel.install_get(admin, iid)
        if d["status"] not in ("queued", "running"):
            return d
        time.sleep(0.02)
    raise AssertionError("a atualização não terminou")


@pytest.fixture
def app(panel, admin, engine, disk):
    sid, at = catalog_service(panel, disk)
    panel.install_watch_seconds = 0
    row = panel._svc(sid)
    engine.pull(row["image"])
    engine.start_service(row["container"], row["image"], {}, [], panel._svc_mounts(row) if hasattr(panel, "_svc_mounts") else [])
    engine.dbs[row["container"]]["image_id"] = engine.image_id(row["image"])
    return sid, at, row


def test_only_a_bigger_number_of_the_same_image_counts():
    assert newer("nginx:1.25", "nginx:1.27") and newer("ghcr.io/a/b:v2.9.1", "ghcr.io/a/b:v2.10.0") and newer("localhost:5000/x:1", "localhost:5000/x:2")
    for old, new in (("nginx:1.27", "nginx:1.25"), ("nginx:1.25", "outra:9"), ("nginx:latest", "nginx:1.2"), ("nginx:1", "nginx:1"), ("a:1", "a:2@sha256:00")):
        assert not newer(old, new)


def test_it_finds_new_content_and_says_when_it_could_not_ask(panel, admin, engine, app):
    sid, _, row = app
    assert panel.services_check_updates(admin) == {"found": 0, "unknown": 0} and not panel.services_list()[0]["update"]
    engine.shared["registry_now"] = {row["image"]: "sha256:" + "9" * 64}
    panel.service_updates_tick()
    assert not panel.services_list()[0]["update"]                    # já conferido hoje
    panel.service_updates_tick(time.time() + 90000)
    assert panel.services_list()[0]["update"] == row["image"]
    engine.remote_digest = lambda ref: ""
    assert panel.services_check_updates(admin) == {"found": 0, "unknown": 1} and panel.services_list()[0]["update"]


def new_content(engine, image):
    """O próximo download traz outro conteúdo com o mesmo nome."""
    fresh, pull = "sha256:" + hashlib.sha256(b"novo").hexdigest(), engine.pull

    def again(ref, config=None):
        ok = pull(ref, config)
        engine.images[image] = dict(engine.images[image], id=fresh)
        return ok
    engine.pull = again
    return fresh


def test_update_copies_the_data_first(panel, admin, engine, app):
    sid, at, row = app
    (at["/config"] / "a.txt").write_text("dados")
    assert wait(panel, admin, panel.service_update_start(admin, sid))["result"]["same"] and not panel.backups("service", sid)
    new = new_content(engine, row["image"])
    done = wait(panel, admin, panel.service_update_start(admin, sid))
    assert done["status"] == "done" and done["result"]["updated_to"] == row["image"], done["error"]
    assert engine.image_id(row["image"]) == new and [b["trigger"] for b in panel.backups("service", sid)] == ["pre-update"]
    with pytest.raises(PanelError):
        panel.service_update_start(ACTOR, sid)


def test_a_version_that_does_not_stay_up_gives_way_to_the_old_one(panel, admin, engine, app):
    sid, at, row = app
    (at["/config"] / "a.txt").write_text("dados")
    old = engine.image_id(row["image"])
    new_content(engine, row["image"])
    begin, starts = engine.start_service, []

    def start(name, image, *a, **k):
        starts.append(engine.image_id(image))
        if engine.image_id(image) != old:
            (at["/config"] / "a.txt").write_text("convertido pela versão nova")
            return False, "formato desconhecido"
        return begin(name, image, *a, **k)
    engine.start_service = start
    bad = wait(panel, admin, panel.service_update_start(admin, sid))
    assert bad["status"] == "failed" and "A anterior voltou, com os dados de antes" in bad["error"] and "formato desconhecido" in bad["error"]
    assert starts[-1] == old == engine.image_id(row["image"]) and (at["/config"] / "a.txt").read_text() == "dados"
    assert engine.status(row["container"]) == "running" and panel._svc(sid)["status"] == "running"


def test_without_the_copy_nothing_changes(panel, admin, engine, app, monkeypatch):
    sid, _, row = app
    old = engine.image_id(row["image"])
    new_content(engine, row["image"])
    monkeypatch.setattr(panel, "backup_service", lambda *a: {"status": "failed", "note": "disco cheio"})
    bad = wait(panel, admin, panel.service_update_start(admin, sid))
    assert "nada mudou: disco cheio" in bad["error"] and engine.image_id(row["image"]) == old
    engine.halt(row["container"])
    assert "ligue o serviço" in wait(panel, admin, panel.service_update_start(admin, sid))["error"]
