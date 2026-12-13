import subprocess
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
