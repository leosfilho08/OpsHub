"""Várias publicações ao mesmo tempo, com Docker de verdade. Cada build gasta 5 segundos de processador e 400 MB, como um projeto comum."""
import json
import os
import subprocess
import threading
import time
import urllib.request
import uuid

from .process import PanelProcess
from .screens import percentile
from .seed import PASSWORD

DOCKERFILE = """FROM node:22-alpine
RUN node -e "const b=Buffer.alloc(400e6,1),t=process.cpuUsage();let u;do{for(let i=0;i<b.length;i+=4096)b[i]^=1;u=process.cpuUsage(t)}while(u.user+u.system<5e6)" && echo %s
HEALTHCHECK CMD true
USER node
CMD ["node", "-e", "process.on('SIGTERM',()=>process.exit());require('http').createServer((q,r)=>r.end('ok')).listen(3000)"]
"""


def _available_mb():
    return int(next(x for x in open("/proc/meminfo") if x.startswith("MemAvailable")).split()[1]) / 1024


def _busy():
    v = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    return sum(v) - v[3] - v[4], sum(v)


class Lab:
    """Um painel de verdade com `apps` aplicações prontas para publicar. Tudo leva um código no nome e é apagado no fim."""

    def __init__(self, folder, apps):
        self.code = "c" + uuid.uuid4().hex[:7]
        self.folder = folder
        folder.mkdir(parents=True)
        self.proc = PanelProcess(folder / "dados", PANEL_ADMIN_PASSWORD=PASSWORD, PANEL_ALLOW_LOCAL_REPOS="1", PANEL_NETWORK=f"rede-{self.code}",
                                 PANEL_PORT_BASE="27000", PANEL_TEMP_PORT_BASE="28000")
        self.token = ""
        self.token = self.ask("POST", "/api/login", {"username": "admin", "password": PASSWORD})["token"]
        self.apps = [self._app(i) for i in range(apps)]

    def ask(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.proc.port}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    def _app(self, i):
        repo = self.folder / f"repo{i}"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        self._commit(repo)
        return self.ask("POST", "/api/apps", {"name": f"{self.code}-{i}", "repo_url": str(repo), "container_port": 3000, "health_path": "/", "trivy": False, "auto_deploy": False})["id"], repo

    @staticmethod
    def _commit(repo):
        (repo / "Dockerfile").write_text(DOCKERFILE % uuid.uuid4().hex)       # texto novo: o build não sai do cache
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run("git add -A && git commit -qm nova", shell=True, cwd=repo, check=True, env=env)

    def round(self, limit=None):
        """Publica todas juntas (ou no máximo `limit` por vez) e mede até a última terminar."""
        for _, repo in self.apps:
            self._commit(repo)
        slots, times, bad, lat = threading.Semaphore(limit or len(self.apps)), [], [], []
        begin, busy, low, stop = time.monotonic(), _busy(), [_available_mb()], threading.Event()

        def publish(aid):
            with slots:
                self.ask("POST", f"/api/apps/{aid}/deploy", {})
                while (d := self.ask("GET", f"/api/apps/{aid}/deployments")[0])["status"] in ("queued", "running"):
                    time.sleep(0.5)
            times.append(time.monotonic() - begin)
            if d["status"] != "success":
                bad.append(d["note"])

        def watch():
            while not stop.is_set():
                t0 = time.monotonic()
                self.ask("GET", "/api/apps")
                lat.append(time.monotonic() - t0)
                low.append(_available_mb())
                time.sleep(0.2)
        ts = [threading.Thread(target=publish, args=(a,)) for a, _ in self.apps]
        eye = threading.Thread(target=watch)
        for t in (eye, *ts):
            t.start()
        for t in ts:
            t.join()
        stop.set()
        eye.join()
        now = _busy()
        return {"apps": len(self.apps), "limit": limit, "first_s": min(times), "median_s": percentile(times, .5), "last_s": max(times), "failed": bad, "panel_p95_ms": percentile(lat, .95) * 1000,
                "cpu_pct": 100 * (now[0] - busy[0]) / (now[1] - busy[1]), "memory_mb": low[0] - min(low)}

    def close(self):
        self.proc.stop()
        for find, drop in ((["ps", "-aq", "--filter", f"name={self.code}"], ["rm", "-f"]), (["images", "-q", "--filter", f"reference=*/*{self.code}*"], ["rmi", "-f"]),
                           (["network", "ls", "-q", "--filter", f"name={self.code}"], ["network", "rm"])):
            found = sorted(set(subprocess.run(["docker", *find], capture_output=True, text=True).stdout.split()))
            if found:
                subprocess.run(["docker", *drop, *found], capture_output=True)
