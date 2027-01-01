"""Gerenciador de containers da máquina e edição/ações de bancos."""
import threading

import pytest

from helpers import deploy, new_app
from panel.api import serve
from panel.service import PanelError
from test_phase4 import call, login


@pytest.fixture
def http(panel):
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def by_name(panel):
    return {c["name"]: c for c in panel.docker_overview()["containers"]}


def test_lists_managed_and_external(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    engine.ext["nginx-teste"] = {"image": "nginx:1.27", "state": "running", "ports": "0.0.0.0:8080->80/tcp"}
    engine.ext["velho"] = {"image": "redis", "state": "exited"}
    o = panel.docker_overview()
    c = by_name(panel)
    assert o["available"] and o["counts"]["external"] == 2 and o["counts"]["stopped"] == 1
    assert c["tb-db-loja"]["managed"] == {"kind": "database", "id": 1, "name": "loja"}
    assert any(x["managed"] and x["managed"]["kind"] == "app" for x in c.values())
    assert c["nginx-teste"]["managed"] is None
    names = [x["name"] for x in o["containers"]]
    assert names.index("nginx-teste") > names.index("tb-db-loja")        # do painel primeiro, externos depois


def test_actions_cycle_and_audit(panel, admin, engine):
    engine.ext["web"] = {"image": "nginx", "state": "running"}
    for act, st in (("pause", "paused"), ("unpause", "running"), ("stop", "exited"), ("start", "running"), ("restart", "running")):
        assert panel.docker_action(admin, "web", act)["ok"]
        assert by_name(panel)["web"]["state"] == st
    panel.docker_action(admin, "web", "remove")
    assert "web" not in by_name(panel)
    assert [a["action"] for a in panel.audit_log() if a["target"] == "web"][0] == "docker.remove"


def test_action_validation_and_permissions(panel, admin, engine):
    engine.ext["web"] = {"image": "nginx", "state": "running"}
    dev = admin | {"role": "dev"}
    viewer = admin | {"role": "viewer"}
    with pytest.raises(PanelError):
        panel.docker_action(viewer, "web", "stop")
    with pytest.raises(PanelError):
        panel.docker_action(dev, "web", "remove")                        # remover só admin
    with pytest.raises(PanelError, match="não foi criado pela Opsteira"):
        panel.docker_action(dev, "web", "stop")                          # é de fora do painel
    for bad in ("--all", "-f", "../x", "a b", "", "x;rm"):
        with pytest.raises(PanelError):
            panel.docker_action(admin, bad, "stop")
    with pytest.raises(PanelError, match="não encontrado"):
        panel.docker_action(admin, "inexistente", "stop")
    with pytest.raises(PanelError, match="ação inválida"):
        panel.docker_action(admin, "web", "exec")


def test_limits_update(panel, admin, engine):
    engine.ext["web"] = {"image": "nginx", "state": "running"}
    r = panel.docker_update(admin, "web", {"memory_mb": 256, "cpus": "0.5", "restart": "always"})
    assert r == {"memory_mb": 256, "cpus": 0.5, "restart": "always"} and panel.docker_limits(admin, "web") == r
    for bad in ({}, {"memory_mb": 8}, {"cpus": 100}, {"cpus": "x"}, {"restart": "sempre"}):
        with pytest.raises(PanelError):
            panel.docker_update(admin, "web", bad)
    with pytest.raises(PanelError):
        panel.docker_update(admin | {"role": "dev"}, "web", {"memory_mb": 128})


def test_docker_unavailable(panel, engine):
    engine.docker_ok = False
    o = panel.docker_overview()
    assert o["available"] is False and o["containers"] == []


def test_database_actions_edit_reveal_logs(panel, admin, engine):
    did = panel.create_database(admin, "loja", "postgres")
    assert panel.databases(admin)[0]["status"] == "running"
    panel.database_action(admin, did, "stop")
    assert panel.databases(admin)[0]["status"] == "exited"
    panel.database_action(admin, did, "start")
    assert panel.databases(admin)[0]["status"] == "running"
    with pytest.raises(PanelError):
        panel.database_action(admin, did, "rm")
    assert panel.database_update(admin, did, {"memory_mb": 512})["memory_mb"] == 512
    assert panel.database_detail(admin, did)["limits"]["memory_mb"] == 512
    assert "logs" in panel.database_logs(admin, did)
    r = panel.database_reveal(admin, did)
    assert r["url_internal"].startswith("postgres://app:") and "@tb-db-loja:5432/loja" in r["url_internal"]
    assert "@127.0.0.1:" in r["url_local"] and f":{panel.databases(admin)[0]['port']}/" in r["url_local"] and r["password"] in r["url_local"]
    assert any(a["action"] == "banco.senha_revelada" for a in panel.audit_log())
    with pytest.raises(PanelError):
        panel.database_reveal(admin | {"role": "dev"}, did)
    with pytest.raises(PanelError):
        panel.database_update(admin | {"role": "dev"}, did, {"memory_mb": 512})


def test_redis_reveal_local_url(panel, admin, engine):
    did = panel.create_database(admin, "cache", "redis")
    r = panel.database_reveal(admin, did)
    assert r["url_internal"].startswith("redis://:") and "@127.0.0.1:" in r["url_local"] and "@tb-db-cache" not in r["url_local"]


def test_http_routes(panel, admin, http, engine):
    engine.ext["web"] = {"image": "nginx", "state": "running"}
    tok = login(http)
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    vt = login(http, "ana", "Ana-Senha-12345")
    assert call(http, "GET", "/api/docker")[0] == 401
    assert call(http, "GET", "/api/docker", token=vt)[1]["counts"]["total"] >= 1
    assert call(http, "POST", "/api/docker/web/action", {"action": "pause"}, vt)[0] == 403
    assert call(http, "POST", "/api/docker/web/action", {"action": "pause"}, tok)[0] == 200
    assert call(http, "GET", "/api/docker/web/logs", token=vt)[0] == 403
    assert "logs" in call(http, "GET", "/api/docker/web/logs?tail=50", token=tok)[1]
    assert call(http, "PUT", "/api/docker/web/limits", {"memory_mb": 300}, tok)[1]["memory_mb"] == 300
    assert call(http, "PUT", "/api/docker/web/limits", {"memory_mb": 300}, vt)[0] == 403
    assert call(http, "POST", "/api/docker/nao-existe/action", {"action": "stop"}, tok)[0] == 404
    did = call(http, "POST", "/api/databases", {"name": "loja", "engine": "mysql"}, tok)[1]["id"]
    assert call(http, "POST", f"/api/databases/{did}/action", {"action": "stop"}, tok)[0] == 200
    assert call(http, "PUT", f"/api/databases/{did}", {"cpus": 1}, tok)[0] == 200
    assert call(http, "POST", f"/api/databases/{did}/reveal", token=vt)[0] == 403


def test_database_start_recreates_missing_container(panel, admin, engine):
    did = panel.create_database(admin, "loja", "postgres")
    engine.dbs.pop("tb-db-loja")                      # container sumiu (ex.: falhou ao criar)
    assert panel.databases(admin)[0]["status"] == "absent"
    panel.database_action(admin, did, "start")
    assert panel.databases(admin)[0]["status"] == "running" and "tb-db-loja" in engine.dbs


def test_custom_stages_from_ui(panel, admin, repo, engine):
    from helpers import deploy, new_app
    aid = new_app(panel, admin, repo)
    panel.update_app(admin, aid, {"custom_stages": [{"name": "lint", "image": "node:22-alpine", "command": "echo lint-ok"}]})
    assert panel.get_app(aid)["custom_stages"] and panel.app_view(panel.get_app(aid))["custom_stages"][0]["name"] == "lint"
    d = deploy(panel, aid)
    names = [s["name"] for s in d["stages"]]
    assert d["status"] == "success" and names.index("test") < names.index("lint") < names.index("build")
    for bad in ([{"name": "build", "image": "x", "command": "y"}], [{"name": "ok", "image": "!!", "command": "y"}], "nao-json", [{"name": f"s{i}", "image": "alpine", "command": "true"} for i in range(11)]):
        with pytest.raises(PanelError):
            panel.update_app(admin, aid, {"custom_stages": bad})
    panel.update_app(admin, aid, {"custom_stages": []})
    assert "lint" not in [s["name"] for s in deploy(panel, aid)["stages"]]


def test_diagram_nodes_edges_and_layout(panel, admin, repo, engine):
    from helpers import deploy, new_app
    aid = new_app(panel, admin, repo, domain="app.exemplo.com.br")
    deploy(panel, aid)
    did = panel.create_database(admin, "loja", "postgres")
    panel.link_database(admin, aid, did)
    engine.ext["nginx-teste"] = {"image": "nginx", "state": "running"}
    g = panel.diagram()
    n = {x["id"]: x for x in g["nodes"]}
    assert {f"app:{aid}", f"db:{did}", "proxy", "server:local", "ext:nginx-teste"} <= set(n)
    ed = {e["id"]: e for e in g["edges"]}
    assert ed[f"app:{aid}>db:{did}"]["removable"] and ed[f"app:{aid}>db:{did}"]["label"] == "DATABASE_URL"
    assert f"proxy>app:{aid}" in ed and f"app:{aid}>server:local" in ed
    assert all(e["from"] in n and e["to"] in n for e in g["edges"])
    app = n[f"app:{aid}"]
    assert app["status"] == panel.app_view(panel.get_app(aid), admin)["state"]          # o mesmo estado das outras telas
    assert app["servers"] == [{"id": "server:local", "label": "Este computador", "count": 1}] and "/" not in app["repo"]
    assert {ln["id"] for ln in n[f"db:{did}"]["links"]} == {f"app:{aid}"}
    panel.unlink_database(admin, aid, did)                       # desligar a ligação some com a aresta
    assert f"app:{aid}>db:{did}" not in {e["id"] for e in panel.diagram()["edges"]}


def test_parar_um_container_pede_para_encerrar_antes_de_remover(monkeypatch):
    """SIGKILL direto cortava os pedidos em andamento na troca de versão."""
    from panel import engine as eng
    e, calls = eng.DockerEngine(), []
    monkeypatch.setattr(e, "_run", lambda a, **k: calls.append(a[0]) or (0, ""))
    e.stop("tb-loja")
    assert calls == ["stop", "rm"]


def test_cem_aplicacoes_custam_um_pedido_ao_docker(panel, admin, repo, engine, monkeypatch):
    """Backups, Verificações e a lista de versões perguntavam ao Docker uma vez por container ou imagem."""
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)

    def one_by_one(*a):
        raise AssertionError("um pedido por item")
    for name in ("status", "image_exists", "inspect_runtime"):
        monkeypatch.setattr(engine, name, one_by_one)
    monkeypatch.setattr(engine, "statuses", lambda: {n: "running" for n in engine.containers})
    monkeypatch.setattr(engine, "images_present", lambda images: set(images))
    asked = []
    monkeypatch.setattr(engine, "inspect_runtimes", lambda names: asked.append(names) or {})
    assert panel.rebuild_plan() == [] and panel.rollback_overview(aid)["versions"][0]["image_present"]
    panel.runtime_audit(apply_response=False)
    assert len(asked) == 1


def test_docker_sem_resposta_nao_vira_tudo_sumiu(panel, engine, monkeypatch):
    monkeypatch.setattr(engine, "statuses", lambda: None)
    with pytest.raises(PanelError):
        panel.rebuild_plan()
