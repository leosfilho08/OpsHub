"""A página de um servidor e a correção do cadastro."""
import pytest
from helpers import deploy, new_app

from panel.errors import PanelError
from panel.hostusage import parse_usage, read_command

ANSWER = """cpu  100 0 100 800 0 0 0 0 0 0
cpu  150 0 150 850 50 0 0 0 0 0

MemTotal:        8192000 kB
MemFree:          100000 kB
MemAvailable:    4096000 kB

0.52 0.40 0.30 1/234 5678
90061.25 350000.00

4

Filesystem 1024-blocks Used Available Capacity Mounted on
/dev/mapper/um nome com espaco 104857600 52428800 47185920 53% /
"""


def test_reading_the_answer_of_another_machine():
    u = parse_usage(ANSWER)
    assert u == {"cpu": 50.0, "load1": 0.52, "uptime": 90061, "cores": 4, "mem_total_mb": 8000.0, "mem_used_mb": 4000.0, "disk_total_gb": 95.0, "disk_used_gb": 50.0}      # os 5 GB reservados ao sistema não contam: ninguém pode usá-los
    for bad in ("", "sh: head: not found", ANSWER.replace("MemTotal", "x"), ANSWER.split("\n\n4")[0]):
        assert parse_usage(bad) is None
    assert "/var/lib/docker " in read_command("/var/lib/docker") and "rm" not in read_command("/; rm -rf /") and "df -Pk / " in read_command("/$(x)")


def test_page_shows_usage_and_whose_each_container_is(panel, admin, engine, repo):
    sid = panel.add_server(admin, "natal", "127.0.0.1", "deploy")
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET server_ids=? WHERE id=?", (str(sid), app))
    deploy(panel, app)
    other = engine.for_server(panel._server(sid))
    other.ext["alheio"] = {"image": "nginx:1", "state": "exited", "ports": ""}
    p = panel.server_page(admin, sid)
    assert p["status"] == "online" and p["usage"]["cores"] == 4 and [a["id"] for a in p["apps"]] == [app]
    assert [(c["owner"] or {}).get("id") for c in p["containers"]] == [app, None]
    here = panel.server_page(admin, 0)
    assert here["name"] == "Este computador" and here["apps"] == []
    other.docker_ok = False
    down = panel.server_page(admin, sid)
    assert down["status"] == "offline" and down["usage"] is None and panel.servers()[0]["status"] == "offline"
    with pytest.raises(PanelError):
        panel.server_page({"username": "x", "role": "viewer"}, sid)
    with pytest.raises(PanelError, match="não encontrado"):
        panel.server_page(admin, 999)


def test_editing_only_keeps_an_address_that_answers_and_is_the_same_machine(panel, admin, engine, repo, monkeypatch):
    sid = panel.add_server(admin, "natal", "127.0.0.1", "deploy")
    panel.add_server(admin, "recife", "10.0.0.6", "deploy")
    now = {"name": "natal", "host": "127.0.0.1", "ssh_user": "deploy", "ssh_port": 22}
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET server_ids=? WHERE id=?", (str(sid), app))
    deploy(panel, app)
    for bad, why in (({"host": "-oProxy"}, "endereço"), ({"ssh_port": "x"}, "porta"), ({"name": "recife"}, "já existe"), ({"ssh_user": "a b"}, "usuário")):
        with pytest.raises(PanelError, match=why):
            panel.server_edit(admin, sid, {**now, **bad})
    panel.server_edit(admin, sid, {**now, "ssh_port": 2222})
    assert panel._server(sid)["ssh_port"] == 2222

    place, original = engine.for_server(panel._server(sid)), type(engine).for_server
    empty = type(engine)("outra", engine.shared)
    monkeypatch.setattr(type(engine), "for_server", lambda self, srv: empty if srv and srv["host"] == "10.0.0.9" else original(self, srv))
    with pytest.raises(PanelError, match="outra máquina"):
        panel.server_edit(admin, sid, {**now, "host": "10.0.0.9"})
    empty.docker_ok = False
    with pytest.raises(PanelError, match="não respondeu"):
        panel.server_edit(admin, sid, {**now, "host": "10.0.0.9"})
    assert panel._server(sid)["host"] == "127.0.0.1" and place.docker_ok


def test_cluster_is_edited_with_its_own_fields(panel, admin):
    sid = panel.add_cluster(admin, {"name": "k8s-lab", "context": "kind-opsteira"})
    panel.server_edit(admin, sid, {"name": "k8s-casa", "context": "kind-opsteira", "namespace": "opsteira", "ingress_class": "nginx"})
    row = panel._server(sid)
    assert (row["name"], row["kube_ingress_class"], row["kind"]) == ("k8s-casa", "nginx", "kubernetes")
    page = panel.server_page(admin, sid)
    assert page["usage"] is None and page["docker"] is None
