"""Organizações: membros cuidados pelo Responsável, cadastro de aplicações com limite e rede do Docker separada."""
import json

import pytest

from helpers import deploy, new_app
from panel.gitops import repo_host
from panel.service import PanelError
from test_clientaccess import PW, http, req, token  # noqa: F401  (http é uma fixture)

COMMON = "opsteira"


def user(panel, name):
    return panel.auth(panel.login(name, PW)[0])


@pytest.fixture
def orgs(panel, admin):
    """Duas organizações, com Responsável, dev e leitura na primeira."""
    a = panel.client_create(admin, {"name": "Alfa", "max_apps": 2})["id"]
    b = panel.client_create(admin, {"name": "Beta"})["id"]
    panel.create_user(admin, "chefe", PW, "dev", client_id=a, org_admin=True)
    panel.create_user(admin, "dev-a", PW, "dev", client_id=a)
    panel.create_user(admin, "le-a", PW, "viewer", client_id=a)
    panel.create_user(admin, "chefe-b", PW, "dev", client_id=b, org_admin=True)
    return a, b


@pytest.fixture
def internet(monkeypatch):
    """example.com é público; interno.test aponta para a rede local."""
    table = {"example.com": "93.184.216.34", "interno.test": "10.0.0.5"}

    def look(host, port, *a, **k):
        if host in table or host[0].isdigit():
            return [(2, 1, 6, "", (table.get(host, host), port or 0))]
        raise OSError("não existe")
    monkeypatch.setattr("panel.gitops.socket.getaddrinfo", look)


def nets(engine, name):
    return engine.container_networks(name)


def test_app_list_says_the_organization(panel, admin, orgs, repo):
    mine, theirs = new_app(panel, admin, repo, name="da-equipe"), new_app(panel, admin, repo, name="da-alfa")
    panel.client_update(admin, orgs[0], {"apps": [theirs]})
    panel.test_env_create(admin, theirs, {"branch": "main"})
    test = panel.db.one("SELECT id FROM apps WHERE preview_of=?", (theirs,))["id"]
    seen = {a["id"]: a["org"] for a in panel.app_views(panel.visible_apps(admin), admin)}
    assert seen[mine] is None and seen[theirs] == seen[test] == {"id": orgs[0], "name": "Alfa"}
    boss = user(panel, "chefe")
    assert [a["org"]["name"] for a in panel.app_views(panel.visible_apps(boss), boss)] == ["Alfa", "Alfa"]


# ------------------------------------------------------------------ membros
def test_manager_takes_care_of_own_members(panel, orgs, http):  # noqa: F811
    t = token(panel, "chefe")
    r = req(http, "POST", "/api/org/members", {"username": "nova", "email": "nova@example.com", "role": "dev"}, tok=t)[1]
    assert "reset?token=" in r["link"]
    row = panel.db.one("SELECT * FROM users WHERE username='nova'")
    assert (row["client_id"], row["role"], row["org_admin"], row["email_verified"]) == (orgs[0], "dev", 0, 0)
    panel.reset_password(r["link"].split("token=")[1], PW)
    nova = token(panel, "nova")
    assert req(http, "PATCH", "/api/org/members/nova", {"role": "manager"}, tok=t)[0] == 200
    assert req(http, "GET", "/api/me", tok=nova)[1]["org"]["manager"] is True            # vale na hora, sem entrar de novo
    assert req(http, "PATCH", "/api/org/members/nova", {"disabled": True}, tok=t)[0] == 200
    assert req(http, "GET", "/api/me", tok=nova)[0] == 401
    assert req(http, "POST", "/api/org/members/nova/link", {}, tok=t)[0] == 409


def test_manager_cannot_leave_the_own_organization(panel, admin, orgs, http):  # noqa: F811
    t = token(panel, "chefe")
    for name in ("chefe-b", "admin", "ninguem"):
        assert req(http, "PATCH", f"/api/org/members/{name}", {"disabled": True}, tok=t)[0] == 404
        assert req(http, "POST", f"/api/org/members/{name}/link", {}, tok=t)[0] == 404
    assert req(http, "PATCH", "/api/org/members/chefe", {"role": "viewer"}, tok=t)[0] == 400
    assert req(http, "POST", "/api/org/members", {"username": "xerife", "role": "admin"}, tok=t)[0] == 400
    assert req(http, "POST", f"/api/clients/{orgs[1]}/members", {"username": "intruso", "role": "dev"}, tok=t)[0] == 403
    assert req(http, "GET", "/api/users", tok=t)[0] == 403
    with pytest.raises(PanelError):
        panel.member_add(user(panel, "chefe"), orgs[1], {"username": "intruso", "role": "dev"})


def test_other_roles_only_look(panel, orgs, http):  # noqa: F811
    for name in ("dev-a", "le-a"):
        t = token(panel, name)
        home = req(http, "GET", "/api/org", tok=t)[1]
        assert home["name"] == "Alfa" and {m["username"] for m in home["members"]} == {"chefe", "dev-a", "le-a"} and "email" not in home["members"][0]
        assert req(http, "POST", "/api/org/members", {"username": "outra", "role": "dev"}, tok=t)[0] == 403
        assert req(http, "PATCH", "/api/org/members/le-a", {"role": "manager"}, tok=t)[0] == 403
        assert req(http, "POST", "/api/org/apps", {"name": "x-app", "repo_url": "https://example.com/r.git"}, tok=t)[0] == 403
    assert req(http, "GET", "/api/org", tok=panel.login("admin", "Admin-Teste-123")[0])[0] == 404


def test_responsible_flag_never_survives_a_change_of_organization(panel, admin, orgs):
    flag = lambda: panel.db.one("SELECT org_admin FROM users WHERE username='chefe'")["org_admin"]  # noqa: E731
    panel.set_user(admin, "chefe", email="")
    assert flag() == 1
    panel.set_user(admin, "chefe", client_id=orgs[1])
    assert flag() == 0
    panel.set_user(admin, "chefe", org_admin=True)
    panel.set_user(admin, "chefe", client_id=None)
    assert flag() == 0
    for bad in ({"role": "viewer", "client_id": orgs[0]}, {"role": "dev"}):
        with pytest.raises(PanelError):
            panel.create_user(admin, "errado", PW, org_admin=True, **bad)


# ------------------------------------------------------------------ aplicações da própria organização
def test_manager_creates_apps_up_to_the_limit(panel, admin, orgs, http, internet):  # noqa: F811
    t, body = token(panel, "chefe"), {"repo_url": "https://example.com/r.git", "container_port": 8080}
    aid = req(http, "POST", "/api/org/apps", {**body, "name": "loja", "domain": "banco.com.br", "server_ids": [9], "client_id": orgs[1], "memory": "64g", "kind": "compose"}, tok=t)[1]["id"]
    a = panel.get_app(aid)
    assert (a["client_id"], a["domain"], a["server_ids"], a["memory"], a["kind"], a["container_port"]) == (orgs[0], "", "", "512m", "web", 8080)
    assert req(http, "POST", "/api/org/apps", {**body, "name": "loja-2"}, tok=t)[0] == 200
    assert req(http, "GET", "/api/me", tok=t)[1]["org"] == {"id": orgs[0], "name": "Alfa", "manager": True, "apps": 2, "max_apps": 2, "can_create": False}
    assert req(http, "POST", "/api/org/apps", {**body, "name": "loja-3"}, tok=t)[0] == 403
    assert req(http, "POST", "/api/org/apps", {**body, "name": "loja-b"}, tok=token(panel, "chefe-b"))[0] == 403          # limite 0: só a equipe cria
    assert req(http, "PATCH", f"/api/apps/{aid}", {"container_port": 3001}, tok=t)[0] == 200
    assert req(http, "PATCH", f"/api/apps/{aid}", {"domain": "x.com.br"}, tok=t)[0] == 403
    assert req(http, "PATCH", f"/api/apps/{aid}", {"client_id": None}, tok=t)[0] == 403
    assert req(http, "PATCH", f"/api/apps/{aid}", {"container_port": 1}, tok=token(panel, "dev-a"))[0] == 403
    assert req(http, "PATCH", f"/api/apps/{aid}", {"container_port": 1}, tok=token(panel, "chefe-b"))[0] == 404


@pytest.mark.parametrize("url", ["/etc", "file:///etc", "https://interno.test/r.git", "http://127.0.0.1:8080/r.git", "git@10.0.0.5:x/y.git", "http://169.254.169.254/r", "https://nao-existe.test/r"])
def test_manager_cannot_point_to_the_inside(panel, orgs, internet, url):
    boss = user(panel, "chefe")
    with pytest.raises(PanelError):
        panel.org_app_create(boss, {"name": "espia", "repo_url": url})
    panel.org_app_create(boss, {"name": "certa", "repo_url": "https://example.com/r.git"})
    with pytest.raises(PanelError):
        panel.org_app_update(boss, panel.db.one("SELECT id FROM apps WHERE slug='certa'")["id"], {"repo_url": url})


def test_guide_reads_the_repository_only_for_who_can_create(panel, orgs, http, internet, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr("panel.gitops.remote_branches", lambda url, tok="": seen.append(url) or ("main", []))
    ask = lambda name, url: req(http, "POST", "/api/repo/inspect", {"repo_url": url}, tok=token(panel, name))[0]  # noqa: E731
    assert [ask(n, "https://example.com/r.git") for n in ("dev-a", "chefe-b")] == [403, 403]
    assert ask("chefe", "https://interno.test/r.git") == 400 and seen == []
    assert ask("chefe", "https://example.com/r.git") == 409 and seen == ["https://example.com/r.git"]       # chegou ao Git: repositório vazio
    aid = panel.org_app_create(user(panel, "chefe"), {"name": "guiada", "repo_url": "https://example.com/r.git"})
    fix = {"name": "guiada", "repo_url": "https://example.com/r.git", "container_port": 5000}
    assert req(http, "PATCH", f"/api/apps/{aid}", fix, tok=token(panel, "chefe"))[0] == 200                   # o guia repete o nome
    assert req(http, "PATCH", f"/api/apps/{aid}", {**fix, "name": "outro"}, tok=token(panel, "chefe"))[0] == 403


def test_repo_host():
    assert [repo_host(u) for u in ("https://github.com/a/b.git", "ssh://git@h.com:22/a", "git@gitlab.com:a/b.git", "/tmp/x", "https://u:p@h.com/x")] == ["github.com", "h.com", "gitlab.com", "", "h.com"]


# ------------------------------------------------------------------ rede
def test_new_organizations_are_born_separated(panel, admin, repo, engine, orgs):
    a, b = orgs
    x, y = new_app(panel, admin, repo, name="site-a", client_id=a), new_app(panel, admin, repo, name="site-b", client_id=b)
    casa = new_app(panel, admin, repo, name="site-casa")
    db = panel.create_database(admin, "dados-a", "postgres")
    panel.link_database(admin, x, db)
    for i in (x, y, casa):
        assert deploy(panel, i)["status"] == "success"
    assert (nets(engine, "tb-site-a"), nets(engine, "tb-site-b"), nets(engine, "tb-site-casa")) == ({f"tb-org-{a}"}, {f"tb-org-{b}"}, {COMMON})
    assert nets(engine, "tb-db-dados-a") == {f"tb-org-{a}"}                       # o banco sai da rede comum junto
    with pytest.raises(PanelError) as e:
        panel.link_database(admin, y, db)
    assert e.value.status == 409
    engine.dbs.pop("tb-db-dados-a")
    panel.database_action(admin, db, "start")                                      # recriado: volta para a rede certa
    assert nets(engine, "tb-db-dados-a") == {f"tb-org-{a}"}
    panel.unlink_database(admin, x, db)
    assert nets(engine, "tb-db-dados-a") == {COMMON}


@pytest.fixture
def old(panel, admin, repo, engine):
    """Como em quem já usava o painel: cliente na rede comum, com aplicação, preview, banco e serviço no ar."""
    cid = panel.client_create(admin, {"name": "Antiga", "separated": False})["id"]
    aid, casa = new_app(panel, admin, repo, name="site-velho", client_id=cid), new_app(panel, admin, repo, name="site-casa")
    db = panel.create_database(admin, "velho", "postgres")
    panel.link_database(admin, aid, db)
    engine.start_service("tb-svc-cache", "redis:7", {}, [(0, 6379, "tcp")], [])
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,mounts,status) VALUES('cache','Cache','redis:7','tb-svc-cache','{}','[]','running')")
    panel.set_env(admin, aid, [{"key": "REDIS_URL", "value": "redis://tb-svc-cache:6379/0"}])
    for i in (aid, casa):
        deploy(panel, i)
    panel.net_check_seconds = 1
    return {"cid": cid, "app": aid, "casa": casa, "db": db, "sid": sid}


OLD = ("tb-site-velho", "tb-db-velho", "tb-svc-cache")


def test_existing_organization_moves_without_restart(panel, admin, engine, old):
    assert all(nets(engine, n) == {COMMON} for n in OLD)
    panel.db.set_setting("proxy_enabled", "1")
    panel.db.x("UPDATE apps SET domain='velho.localhost' WHERE id=?", (old["app"],))
    panel.sync_proxy()
    plan = panel.org_network_plan(old["cid"])
    assert not plan["separated"] and not plan["problems"] and plan["services"] == ["cache"] and plan["databases"] == ["velho"]
    mark = len(engine.history)
    after = panel.org_separate(admin, old["cid"])
    net = f"tb-org-{old['cid']}"
    assert after["separated"] and after["wrong"] == [] and after["pending_services"] == []
    assert all(nets(engine, n) == {net} for n in OLD) and nets(engine, "tb-site-casa") == {COMMON}
    assert net in nets(engine, "tb-proxy")
    done = engine.history[mark:]
    assert not [h for h in done if h[0] in ("start", "stop", "restart", "service")]
    assert max(i for i, h in enumerate(done) if h[0] == "net-connect") < min(i for i, h in enumerate(done) if h[0] == "net-disconnect")
    panel._service_start(panel._svc(old["sid"]))
    assert nets(engine, "tb-svc-cache") == {net}
    panel.org_separate(admin, old["cid"], on=False)
    assert all(nets(engine, n) == {COMMON} for n in OLD) and net not in nets(engine, "tb-proxy")
    assert panel._svc(old["sid"])["client_id"] is None


def test_what_would_break_is_said_before(panel, admin, engine, old):
    panel.set_env(admin, old["casa"], [{"key": "CACHE", "value": "tb-svc-cache:6379"}, {"key": "API", "value": "http://tb-site-velho:3000"}])
    plan = panel.org_network_plan(old["cid"])
    assert plan["services"] == [] and {(p["from"], p["to"]) for p in plan["problems"]} == {("site-velho", "cache"), ("site-casa", "site-velho")}
    with pytest.raises(PanelError) as e:
        panel.org_separate(admin, old["cid"])
    assert e.value.status == 409 and len(e.value.extra["problems"]) == 2 and nets(engine, "tb-site-velho") == {COMMON}
    panel.org_separate(admin, old["cid"], force=True)
    assert nets(engine, "tb-site-velho") == {f"tb-org-{old['cid']}"} and nets(engine, "tb-svc-cache") == {COMMON}


@pytest.mark.parametrize("fail", [{"fail_connect": {("tb-org-1", "tb-db-velho")}}, {"fail_disconnect": {(COMMON, "tb-db-velho")}}])
def test_failure_in_the_middle_undoes_everything(panel, admin, engine, old, fail):
    engine.shared.update(fail)
    with pytest.raises(PanelError):
        panel.org_separate(admin, old["cid"])
    assert all(nets(engine, n) == {COMMON} for n in OLD) and not panel.org_network_plan(old["cid"])["separated"]
    assert old["app"] not in panel._running


def test_app_that_stops_answering_brings_the_network_back(panel, admin, engine, old, monkeypatch):
    real, seen = panel._healthy, []
    monkeypatch.setattr(panel, "_healthy", lambda ids: seen.append(1) or (real(ids) if len(seen) == 1 else set()))
    with pytest.raises(PanelError) as e:
        panel.org_separate(admin, old["cid"])
    assert "site-velho" in str(e.value) and all(nets(engine, n) == {COMMON} for n in OLD)


def test_moving_an_app_between_organizations_moves_its_containers(panel, admin, engine, old, orgs):
    panel.client_update(admin, orgs[0], {"apps": [old["app"]]})
    assert all(nets(engine, n) == {f"tb-org-{orgs[0]}"} for n in OLD)                 # banco e serviço que só ela usa vão junto
    panel.update_app(admin, old["app"], {"client_id": orgs[1]})
    assert all(nets(engine, n) == {f"tb-org-{orgs[1]}"} for n in OLD) and panel.get_app(old["app"])["client_id"] == orgs[1]
    panel._claim(old["app"])
    with pytest.raises(PanelError):
        panel.client_update(admin, orgs[1], {"apps": []})
    panel.release(old["app"])
    panel.db.x("DELETE FROM users WHERE client_id=?", (orgs[1],))
    panel.client_delete(admin, orgs[1])
    assert all(nets(engine, n) == {COMMON} for n in OLD) and panel.get_app(old["app"])["client_id"] is None


def test_assigning_an_app_warns_about_what_it_uses(panel, admin, engine, old, orgs):
    panel.set_env(admin, old["casa"], [{"key": "CACHE", "value": "tb-svc-cache:6379"}])       # agora o serviço é de mais gente e não pode ir junto
    with pytest.raises(PanelError) as e:
        panel.client_update(admin, orgs[0], {"apps": [old["app"]]})
    assert e.value.extra["problems"][0]["to"] == "cache" and panel.get_app(old["app"])["client_id"] == old["cid"]
    panel.client_update(admin, orgs[0], {"apps": [old["app"]], "force": True})
    assert panel.get_app(old["app"])["client_id"] == orgs[0]


def test_without_the_network_the_app_does_not_start_in_the_common_one(panel, admin, repo, engine, orgs, monkeypatch):
    aid = new_app(panel, admin, repo, name="site-a", client_id=orgs[0])
    monkeypatch.setattr(engine, "ensure_net", lambda n: (False, "all predefined address pools have been fully subnetted"))
    d = deploy(panel, aid)
    assert d["status"] == "failed" and "address pools" in json.dumps(d["stages"], ensure_ascii=False) and engine.status("tb-site-a") == "absent"


def test_release_command_and_jobs_run_inside(panel, admin, repo, engine, orgs):
    aid = new_app(panel, admin, repo, name="site-a", client_id=orgs[0], release_command="migrar")
    assert deploy(panel, aid)["status"] == "success" and engine.shared["release_network"] == f"tb-org-{orgs[0]}"
    cron = new_app(panel, admin, repo, name="tarefa-b", client_id=orgs[1], kind="cron", schedule="0 3 * * *", run_command="rodar")
    deploy(panel, cron)
    panel.run_job(cron, "manual", admin, wait=True)
    assert engine.shared["release_network"] == f"tb-org-{orgs[1]}"


def test_preview_follows_the_network_of_its_origin(panel, admin, repo, engine, old):
    pid = new_app(panel, admin, repo, name="site-velho-pr1")
    panel.db.x("UPDATE apps SET preview_of=? WHERE id=?", (old["app"], pid))
    deploy(panel, pid)
    panel.org_separate(admin, old["cid"])
    assert nets(engine, "tb-site-velho-pr1") == {f"tb-org-{old['cid']}"}


def test_drift_becomes_a_finding(panel, admin, engine, old):
    panel.org_separate(admin, old["cid"])
    assert not [f for f in panel.runtime_audit() if f["kind"] == "org-net"]
    engine.connect_net(COMMON, "tb-site-velho")
    assert [f["ref"] for f in panel.runtime_audit() if f["kind"] == "org-net"] == ["tb-site-velho"]
    assert panel.org_network_plan(old["cid"])["wrong"] == ["tb-site-velho"]
    panel.org_separate(admin, old["cid"])                                          # separar de novo conserta
    assert panel.org_network_plan(old["cid"])["wrong"] == []


def test_database_from_before_the_update(tmp_path, monkeypatch):
    """Colunas novas entram num banco antigo com os valores que mantêm tudo como estava."""
    import sqlite3
    from panel import db as dbm
    f = tmp_path / "velho.db"
    monkeypatch.setattr(dbm, "MIGRATIONS", [m for m in dbm.MIGRATIONS if not any(k in m for k in ("org_admin", "net_isolated", "max_apps", "services ADD COLUMN client_id"))])
    dbm.DB(f)
    c = sqlite3.connect(f)
    c.execute("INSERT INTO clients(name,slug,status_token) VALUES('Velho','velho','t')")
    c.execute("INSERT INTO users(username,pass_hash,role,client_id) VALUES('ana','h','dev',1)")
    c.execute("DROP TABLE schema_migrations")          # as versões de antes não numeravam as mudanças
    c.commit()
    c.close()
    monkeypatch.undo()
    d = dbm.DB(f)
    assert (d.one("SELECT * FROM clients")["net_isolated"], d.one("SELECT * FROM clients")["max_apps"], d.one("SELECT * FROM users")["org_admin"]) == (0, 0, 0)
