"""O painel morre de repente (kill -9), com Docker de verdade: a versão anterior continua ou volta ao ar, e o banco abre inteiro."""
import json
import sqlite3
import time
import urllib.request

import pytest

from conftest import ADMIN_PW, docker, page
from test_publish import get, wait_for
from tests.load.process import PanelProcess


class Remote:
    def __init__(self, proc):
        self.proc, self.token = proc, ""
        self.token = self("POST", "/api/login", {"username": "admin", "password": ADMIN_PW})["token"]

    def __call__(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.proc.port}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    def last(self, app_id):
        return self("GET", f"/api/apps/{app_id}/deployments")[0]

    def finished(self, app_id, seconds=90):
        return wait_for(lambda: (d := self.last(app_id))["status"] not in ("queued", "running") and d, seconds)


@pytest.fixture
def served(tmp_path, tag, ports):
    env = {"PANEL_ADMIN_PASSWORD": ADMIN_PW, "PANEL_ALLOW_LOCAL_REPOS": "1", "PANEL_NETWORK": f"rede-{tag}", "PANEL_PORT_BASE": str(ports + 1200), "PANEL_TEMP_PORT_BASE": str(ports + 1500)}
    with PanelProcess(tmp_path / "data", **env) as proc:
        yield proc


@pytest.mark.parametrize("stage", ["build", "deploy"])
def test_killed_while_publishing(served, repo, tag, stage):
    ask = Remote(served)
    aid = ask("POST", "/api/apps", {"name": f"site-{tag}", "repo_url": str(repo.path), "container_port": 3000, "health_path": "/health", "trivy": False, "auto_deploy": False})["id"]
    ask("POST", f"/api/apps/{aid}/deploy", {})
    assert ask.finished(aid)["status"] == "success"
    port = ask("GET", f"/api/apps/{aid}")["replica_list"][0]["port"]
    if stage == "build":
        # o código do teste entra no comando: repetido, o Docker o tiraria do cache e o build não demoraria
        text = (repo.path / "Dockerfile").read_text().replace("HEALTHCHECK", f"RUN sleep 8 && echo {tag}\nHEALTHCHECK", 1)
        repo.commit("build demorado", Dockerfile=text)
    page(repo, "v2")
    ask("POST", f"/api/apps/{aid}/deploy", {})
    name = f"tb-site-{tag}"
    before = docker("inspect", "-f", "{{.Id}}", name)
    if stage == "build":
        wait_for(lambda: any(s["name"] == "build" and s["status"] == "running" for s in ask.last(aid)["stages"]), 60)
        time.sleep(1)
    else:
        end = time.time() + 60                    # o instante em que a versão antiga já saiu
        while docker("inspect", "-f", "{{.Id}}", name) == before:
            assert time.time() < end
            time.sleep(0.02)
    served.kill()
    db = sqlite3.connect(served.folder / "panel.db")
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert db.execute("SELECT status FROM deployments ORDER BY id DESC").fetchone()[0] == "running"
    db.close()

    served.start()
    dep = ask.finished(aid)
    assert dep["status"] == "failed" and "o painel parou no meio" in dep["note"]
    assert wait_for(lambda: get(port)) == "v1"
    if stage == "build":
        assert docker("inspect", "-f", "{{.Id}}", name) == before            # quem estava no ar nem percebeu
    assert docker("ps", "-a", "--format", "{{.Names}}", "--filter", f"name={tag}").split() == [name]
    ask("POST", f"/api/apps/{aid}/deploy", {})
    assert ask.finished(aid)["status"] == "success" and get(port) == "v2"


def test_screens_restart_while_publishing(served, repo, tag):
    """Reiniciar o painel no meio de uma publicação: ela termina sozinha, com o processo das telas fora do ar."""
    ask = Remote(served)
    aid = ask("POST", "/api/apps", {"name": f"site-{tag}", "repo_url": str(repo.path), "container_port": 3000, "health_path": "/health", "trivy": False, "auto_deploy": False})["id"]
    repo.commit("build demorado", Dockerfile=(repo.path / "Dockerfile").read_text().replace("HEALTHCHECK", f"RUN sleep 8 && echo {tag}\nHEALTHCHECK", 1))
    ask("POST", f"/api/apps/{aid}/deploy", {})
    wait_for(lambda: any(s["name"] == "build" and s["status"] == "running" for s in ask.last(aid)["stages"]), 60)
    worker = served.routines()
    served.kill_screens()
    db = sqlite3.connect(served.folder / "panel.db")
    assert wait_for(lambda: db.execute("SELECT status FROM deployments").fetchone()[0] == "success", 90)
    db.close()
    served.start()
    assert ask.last(aid)["status"] == "success" and served.routines() == worker
    ask("POST", f"/api/apps/{aid}/restart", {})
    served.stop()
    assert wait_for(lambda: not served.routines(), 5)      # parar o painel para os dois: a trava é solta um instante antes de o processo sumir
