"""Atualizar um aplicativo do Catálogo com Docker e um registry de verdade: a mesma versão ganha conteúdo novo, um bom e um quebrado."""
import json
import time
import urllib.request

import pytest

from conftest import docker, in_box

PAGE = 'FROM busybox:1.36\nCMD ["sh","-c","%s"]\n'
SERVE = "echo %s > /data/versao; httpd -f -p 8080 -h /data"


@pytest.fixture
def shelf(tag, tmp_path):
    """Um registry só deste teste; devolve uma função que publica nele um conteúdo novo com o mesmo nome."""
    name, port = f"{tag}-registry", docker_port()
    docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5000", "registry:2")
    ref = f"localhost:{port}/{tag}/app:1"

    def publish(command):
        (tmp_path / "Dockerfile").write_text(PAGE % command)
        docker("build", "--provenance=false", "-t", f"{ref}-obra", str(tmp_path))
        docker("tag", f"{ref}-obra", ref)
        for _ in range(20):
            if "digest:" in docker("push", ref):
                break
            time.sleep(0.5)
        else:
            raise AssertionError(docker("push", ref))
        docker("rmi", ref, f"{ref}-obra")
        return ref
    yield publish


def docker_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def finish(panel, admin, iid):
    for _ in range(300):
        d = panel.install_get(admin, iid)
        if d["status"] not in ("queued", "running"):
            return d
        time.sleep(0.3)
    raise AssertionError("não terminou")


def test_update_and_return_with_a_real_registry(panel, tag, shelf, tmp_path):
    admin = dict(panel.db.one("SELECT * FROM users WHERE username='admin'"))
    panel.update_web_seconds = 15
    ref = shelf(SERVE % "um")
    data, port = tmp_path / "opshub" / "dados", docker_port()
    data.mkdir(parents=True)
    docker("pull", ref)
    box = f"tb-svc-{tag}"
    mounts = [(str(data), "/data")]
    assert panel.engine.start_service(box, ref, {}, [(port, 8080, "tcp")], mounts)[0]
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,data_base,mounts,status,source,item_key,created_at) VALUES(?,?,?,?,?,?,?,'running','embutido','x',1)",
                     (tag, "Página", ref, box, panel.db.seal("{}"), str(data), json.dumps(mounts)))
    panel.db.x("INSERT INTO service_ports(service_id,host_port,container_port,proto) VALUES(?,?,8080,'tcp')", (sid, port))
    in_box(box, "echo meus dados > /data/index.html")

    def page():
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=5) as r:
            return r.read().decode().strip()
    assert page() == "meus dados" and panel.services_check_updates(admin) == {"found": 0, "unknown": 0}

    shelf(SERVE % "dois")
    assert panel.services_check_updates(admin) == {"found": 1, "unknown": 0}
    done = finish(panel, admin, panel.service_update_start(admin, sid))
    assert done["status"] == "done", done["error"] + done["log"]
    assert in_box(box, "cat /data/versao") == "dois" and page() == "meus dados"
    assert panel.services_check_updates(admin) == {"found": 0, "unknown": 0}

    works = panel.engine.container_image(box)
    for broken in ("echo estragado > /data/index.html; exit 1", "echo estragado > /data/index.html; sleep 600"):   # cai, e fica ligado sem página
        shelf(broken)
        bad = finish(panel, admin, panel.service_update_start(admin, sid))
        assert bad["status"] == "failed" and "A anterior voltou, com os dados de antes" in bad["error"], bad["error"] + bad["log"]
        for _ in range(20):
            if "opshub" not in docker("inspect", box, "-f", "{{.State.Running}}") and docker("inspect", box, "-f", "{{.State.Running}}") == "true":
                break
            time.sleep(0.5)
        time.sleep(1)
        assert panel.engine.container_image(box) == works and page() == "meus dados" and in_box(box, "cat /data/versao") == "dois"
    assert f"{box}:anterior" not in docker("images", "--format", "{{.Repository}}:{{.Tag}}")
