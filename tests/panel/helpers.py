import json
import os
import subprocess
import time
from pathlib import Path

ADMIN_PW = "Admin-Teste-123"


def git(cwd, *args):
    env = {"GIT_AUTHOR_NAME": "Ana", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "Ana", "GIT_COMMITTER_EMAIL": "a@x", "PATH": __import__("os").environ["PATH"], "HOME": str(cwd)}
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=env)


class Repo:
    def __init__(self, path):
        self.path = path
        path.mkdir(parents=True)
        git(path, "init", "-q", "-b", "main")
        (path / "Dockerfile").write_text("FROM node:22-alpine\nHEALTHCHECK CMD true\nUSER node\nCMD [\"node\"]\n")
        self.commit("primeiro commit")

    def commit(self, msg, **files):
        for name, content in files.items():
            p = self.path / name
            if content is None:
                p.unlink(missing_ok=True)
            else:
                p.write_text(content)
        (self.path / "n.txt").write_text(msg)
        git(self.path, "add", "-A")
        git(self.path, "commit", "-q", "-m", msg)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.path, capture_output=True, text=True).stdout.strip()


def new_app(panel, admin, repo, **over):
    d = {"name": "demo-app", "repo_url": str(repo.path), "container_port": 3000, "health_path": "/health"}
    d.update(over)
    return panel.create_app(admin, d)


def deploy(panel, app_id):
    did = panel.start_deploy("teste", app_id)
    assert panel.wait_idle(30)
    return panel.deployment_view(did)


def wait_until(ready, what="a tarefa", seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        if ready():
            return
        time.sleep(0.02)
    raise AssertionError(f"{what} não terminou")


def catalog_service(panel, disk, name="midia", dsts=("/config", "/cache", "/media")):
    """Um serviço do catálogo no ar, com uma pasta de verdade para cada lugar de dados: (id, {lugar no container: pasta})."""
    base = Path(disk["path"]) / "opsteira" / f"svc-{name}"
    mounts = [(str(base / f"{i}-{dst.strip('/').replace('/', '-')}"), dst) for i, dst in enumerate(dsts, 1)]
    for src, _ in mounts:
        os.makedirs(src)
    panel.engine.start_service(f"tb-svc-{name}", "jellyfin/jellyfin:10", {}, [(16001, 8096, "tcp")], mounts, None)
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,storage_id,data_base,mounts,status,source,item_key,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (name, name.title(), "jellyfin/jellyfin:10", f"tb-svc-{name}", panel.db.seal("{}"), disk["id"], str(base), json.dumps(mounts), "running", "embutido", name, 1.0))
    return sid, {dst: Path(src) for src, dst in mounts}
