"""Aplicativo do Catálogo com vários serviços, em containers de verdade: depois de instalar, aparece em Instalados e marcado na loja."""
import time
import urllib.request

from panel import catalogspec, miniyaml

STACK = """
services:
  cache: {image: "redis:7-alpine"}
  web: {image: "nginx:alpine", depends_on: [cache], ports: ["8080:80"]}
"""


def test_stack_from_the_store_is_listed_as_installed(panel, admin, tag):
    panel._catalog_store(panel.db.one("SELECT id FROM catalog_sources WHERE kind='casaos' LIMIT 1")["id"], [("duplo", catalogspec.normalize_compose(miniyaml.load(STACK)))])
    item = panel.db.one("SELECT id FROM catalog_items WHERE key='duplo'")["id"]
    iid = panel.install_start(admin, item, {"name": f"d-{tag}"})
    end = time.time() + 240
    while time.time() < end and panel.install_get(admin, iid)["status"] in ("queued", "running"):
        time.sleep(1)
    done = panel.install_get(admin, iid)
    assert done["status"] == "done", done["error"] + done["log"]
    mine, = next(i for i in panel.catalog_page()["items"] if i["id"] == item)["installed"]
    assert mine == {"kind": "app", "id": done["ref_id"], "name": f"d-{tag}", "ok": True}
    row, = panel.installed_elsewhere(admin)
    assert (row["id"], row["services"]) == (done["ref_id"], 2) and row["state"] in ("live", "checking")
    assert urllib.request.urlopen(row["url"], timeout=10).status == 200
    panel.delete_app(admin, done["ref_id"])
    assert panel.installed_elsewhere(admin) == []
