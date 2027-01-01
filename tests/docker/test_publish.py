"""Publicar com Docker de verdade: build, troca sem queda, versão ruim barrada, volta, variáveis, volumes, limites, tarefa e Compose."""
import http.client
import socket
import ssl
import threading
import time
from contextlib import contextmanager

import pytest

from conftest import docker, in_box, page
from helpers import new_app


def publish(panel, app_id):
    did = panel.start_deploy("teste", app_id)
    assert panel.wait_idle(120)
    return panel.deployment_view(did)


def log_of(dep):
    return "\n".join(f"[{s['name']}: {s['status']}] {s.get('log', '')}" for s in dep["stages"])


def get(port, path="/", domain="", trust=None):
    """A página, direto na porta. Com `domain`, por HTTPS e conferindo o certificado contra `trust`, como um navegador faria."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        if domain:
            c.sock = trust.wrap_socket(socket.create_connection(("127.0.0.1", port), 5), server_hostname=domain)
        c.request("GET", path, headers={"Host": domain or f"127.0.0.1:{port}", "Connection": "close"})
        r = c.getresponse()
        body = r.read().decode()
        if r.status != 200:
            raise OSError(f"HTTP {r.status}")
        return body
    finally:
        c.close()


def wait_for(ready, seconds=20):
    """Espera `ready` devolver algo, tolerando a recusa de quem ainda está subindo."""
    end, why = time.time() + seconds, "nada"
    while time.time() < end:
        try:
            got = ready()
            if got:
                return got
        except OSError as e:
            why = e
        time.sleep(0.2)
    raise AssertionError(f"não ficou pronto em {seconds} s: {why}")


@contextmanager
def visitors(visit, people=3):
    """Gente abrindo a página sem parar enquanto o corpo do `with` roda. → (o que viram, o que falhou)"""
    seen, failed, stop = [], [], threading.Event()

    def person():
        while not stop.is_set():
            try:
                seen.append(visit())
            except (OSError, http.client.HTTPException) as e:
                failed.append(f"{type(e).__name__}: {e}")
            time.sleep(0.01)
    crowd = [threading.Thread(target=person) for _ in range(people)]
    for t in crowd:
        t.start()
    try:
        yield seen, failed
    finally:
        stop.set()
        for t in crowd:
            t.join()


def port_of(panel, app_id):
    return panel.placements(panel.get_app(app_id), persist=False)[0][0]["port"]


def box_of(panel, app_id):
    return panel.placements(panel.get_app(app_id), persist=False)[0][0]["name"]


@pytest.fixture
def app(panel, admin, repo, tag):
    aid = new_app(panel, admin, repo, name=f"site-{tag}", trivy=False)
    dep = publish(panel, aid)
    assert dep["status"] == "success", log_of(dep)
    return aid


def test_new_version_bad_version_and_rollback(panel, admin, app, repo):
    assert get(port_of(panel, app)) == "v1"
    page(repo, "v2")
    assert publish(panel, app)["status"] == "success" and get(port_of(panel, app)) == "v2"

    page(repo, "v3", health="")
    panel.health_timeout = 4
    bad = publish(panel, app)
    assert bad["status"] == "failed" and get(port_of(panel, app)) == "v2", log_of(bad)      # a versão ruim nunca atendeu ninguém
    panel.health_timeout = 20

    panel.start_rollback(admin, app)
    assert panel.wait_idle(120) and get(port_of(panel, app)) == "v1"
    names = docker("ps", "-a", "--format", "{{.Names}}", "--filter", f"name={panel.get_app(app)['slug']}").split()
    assert names == [box_of(panel, app)]                                                     # nenhum candidato ficou para trás


def test_variables_limits_volume_logs_and_hardening(panel, admin, app, repo):
    panel.set_env(admin, app, [{"key": "SAUDACAO", "value": "olá, \"João\" $HOME", "secret": True}])
    panel.set_volumes(admin, app, [{"name": "dados", "path": "/tmp/dados"}])
    panel.update_app(admin, app, {"memory": "96m", "cpus": "0.5"})
    assert publish(panel, app)["status"] == "success"
    box = box_of(panel, app)
    assert in_box(box, 'printf %s "$SAUDACAO"') == 'olá, "João" $HOME'
    limits = docker("inspect", "-f", "{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}", box)
    assert limits == f"{96 * 1024 * 1024} 500000000 [ALL] [no-new-privileges]"
    docker("exec", "-u", "0", box, "sh", "-c", "echo guardado > /tmp/dados/a")
    page(repo, "v2")
    assert publish(panel, app)["status"] == "success"
    assert in_box(box_of(panel, app), "cat /tmp/dados/a") == "guardado"                       # o volume atravessa a troca de versão
    panel.restart_app(admin, app)
    panel.wait_idle(60)
    stats = {s["name"]: s for s in panel.engine.list_containers()}
    assert box_of(panel, app) in stats and isinstance(panel.app_logs(app), str)


def test_domain_changes_version_without_dropping_a_request(panel, admin, app, repo, ports):
    if "tb-proxy" in docker("ps", "-a", "--format", "{{.Names}}").split():
        pytest.skip("este computador já tem o proxy da Opsteira no ar, e o teste não mexe nele")
    domain, web = "site.opsteira.internal", ports + 1301
    panel.update_app(admin, app, {"domain": domain})
    try:
        panel.proxy_configure(admin, True, web - 1, web)
        root = wait_for(lambda: (lambda text: text if "BEGIN CERTIFICATE" in text else None)(in_box("tb-proxy", "cat /data/caddy/pki/authorities/local/root.crt")))
        trust = ssl.create_default_context(cadata=root)       # a autoridade que o próprio proxy criou para domínios internos
        wait_for(lambda: get(web, domain=domain, trust=trust) == "v1")
        with visitors(lambda: get(web, domain=domain, trust=trust)) as (seen, failed):
            page(repo, "v2")
            dep = publish(panel, app)
            time.sleep(1)
        assert dep["status"] == "success" and set(seen) == {"v1", "v2"} and failed == [], (len(seen), failed[:3], log_of(dep))
    finally:
        panel.proxy_configure(admin, False, web - 1, web)
    assert "tb-proxy" not in docker("ps", "-a", "--format", "{{.Names}}").split()


def test_tests_run_isolated_and_stop_a_bad_version(panel, admin, app, repo):
    box = box_of(panel, app)
    test = panel.test_save(admin, app, {"name": "Isolado", "source": "app", "image": "busybox:1.36", "moment": "before",
                                        "command": f"test ! -d .git && test -f www/index.html && test -z \"$SAUDACAO\" && ! wget -T 2 -qO- http://{box}:3000/ && grep -q v www/index.html"})
    page(repo, "v2")
    dep = publish(panel, app)
    assert dep["status"] == "success", log_of(dep)
    page(repo, "sem numero")
    dep = publish(panel, app)
    assert dep["status"] == "failed" and get(port_of(panel, app)) == "v2"
    assert [r["status"] for r in panel.tests_overview(app)["tests"][0]["history"]] == ["failed", "passed"] and test
    assert not docker("ps", "-aq", "--filter", "label=opsteira.test=1", "--filter", f"name={panel.get_app(app)['slug']}")


def test_scheduled_job_runs_once_and_keeps_its_output(panel, admin, repo, tag):
    aid = new_app(panel, admin, repo, name=f"tarefa-{tag}", kind="cron", schedule="0 3 * * *", run_command="cat /www/index.html", trivy=False)
    dep = publish(panel, aid)
    assert dep["status"] == "success", log_of(dep)
    run = panel.job_run_log(panel.run_job(aid, "manual", admin, wait=True))
    assert run["status"] == "success" and "v1" in run["log"]


COMPOSE = """services:
  web:
    build: .
    ports: ["8080:3000"]
    depends_on: [cache]
  cache:
    image: busybox:1.36
    command: ["httpd", "-f", "-p", "6000", "-h", "/tmp"]
    volumes: ["guardado:/tmp"]
    stop_grace_period: 1s
volumes:
  guardado:
"""


def test_compose_services_talk_and_keep_their_data(panel, admin, repo, tag):
    repo.commit("compose", **{"docker-compose.yml": COMPOSE})
    aid = new_app(panel, admin, repo, name=f"junto-{tag}", kind="compose", trivy=False)
    dep = publish(panel, aid)
    assert dep["status"] == "success", log_of(dep)
    assert get(port_of(panel, aid)) == "v1"
    cache = next(n for n in docker("ps", "--format", "{{.Names}}", "--filter", f"name={tag}").split() if "cache" in n)
    in_box(cache, "echo salvo > /tmp/a")
    assert in_box(box_of(panel, aid), "wget -T 3 -qO- http://cache:6000/a") == "salvo"
    page(repo, "v2")
    assert publish(panel, aid)["status"] == "success" and get(port_of(panel, aid)) == "v2"
    assert in_box(box_of(panel, aid), "wget -T 3 -qO- http://cache:6000/a") == "salvo"
    panel.delete_app(admin, aid)
    assert not docker("ps", "-aq", "--filter", f"name={tag}")


def test_organizations_do_not_reach_each_other(panel, admin, repo, tag):
    boxes = []
    orgs = [panel.client_create(admin, {"name": f"{n} {tag}"})["id"] for n in ("Alfa", "Beta")]
    for i, cid in enumerate(orgs):
        aid = new_app(panel, admin, repo, name=f"org{i}-{tag}", client_id=cid, trivy=False)
        assert publish(panel, aid)["status"] == "success"
        panel.org_separate(admin, cid, True)
        boxes.append(box_of(panel, aid))
    try:
        ip = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", boxes[1])
        for target in (boxes[1], ip):
            assert "v1" not in in_box(boxes[0], f"wget -T 2 -qO- http://{target}:3000/")
        assert in_box(boxes[0], f"wget -T 2 -qO- http://{boxes[0]}:3000/") == "v1"
    finally:
        for b in boxes:
            docker("rm", "-f", b)
        for cid in orgs:
            docker("network", "rm", f"tb-org-{cid}")
