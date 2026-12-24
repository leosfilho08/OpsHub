"""Fase 6: previews por PR e templates de um clique."""
import json
import re

import pytest

from helpers import deploy, new_app
from panel import github, templates


class FakeGH:
    def __init__(self):
        self.pulls, self.comments, self.calls, self.files, self.repos = [], {}, [], {}, []
        self.next_id = 100

    def __call__(self, method, url, headers, body, timeout=15):
        path = url.replace(github.API, "")
        self.calls.append((method, path))
        b = json.loads(body) if body else None
        if path.startswith("/user/repos") and method == "POST":
            self.repos.append(b["name"])
            return 201, "{}", {}
        if path.startswith("/user"):
            return 200, json.dumps({"login": "leo"}), {"X-OAuth-Scopes": "repo"}
        if "/pulls" in path:
            return 200, json.dumps(self.pulls), {}
        m = re.match(r"/repos/[^/]+/[^/]+/issues/(\d+)/comments", path)
        if m and method == "POST":
            self.next_id += 1
            self.comments[self.next_id] = b["body"]
            return 201, json.dumps({"id": self.next_id}), {}
        m = re.match(r"/repos/[^/]+/[^/]+/issues/comments/(\d+)", path)
        if m and method == "PATCH":
            self.comments[int(m.group(1))] = b["body"]
            return 200, "{}", {}
        m = re.match(r"/repos/[^/]+/[^/]+/contents/(.+)", path)
        if m and method == "PUT":
            self.files[m.group(1)] = b["content"]
            return 201, "{}", {}
        return 404, "{}", {}


def pr(n, ref, sha, fork=False, title="Minha feature"):
    return {"number": n, "title": title, "head": {"ref": ref, "sha": sha, "repo": {"full_name": "outro/repo" if fork else "org/repo"}}, "base": {"repo": {"full_name": "org/repo"}}}


@pytest.fixture
def gh(panel, admin, monkeypatch):
    f = FakeGH()
    panel.github_transport = f
    monkeypatch.setattr(github, "parse_repo", lambda u: ("org", "repo"))
    panel.github_configure(admin, {"token": "ghp_" + "a" * 36})
    return f


def branch(repo, name):
    from helpers import git
    git(repo.path, "checkout", "-q", "-b", name)
    sha = repo.commit(f"trabalho em {name}")
    git(repo.path, "checkout", "-q", "main")
    return sha


# ------------------------------------------------------------------ previews
def test_preview_lifecycle(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    s1 = branch(repo, "feat-a")
    panel.previews_configure(admin, aid, {"enabled": True})
    gh.pulls = [pr(7, "feat-a", s1)]
    r = panel.previews_sync(aid)
    assert r["created"] == [7]
    assert panel.wait_idle(30)
    lst = panel.previews_list(aid)
    assert len(lst) == 1 and lst[0]["pr"] == 7 and lst[0]["published"] and lst[0]["url"].startswith("http")
    assert lst[0]["name"].endswith("-pr7")
    # comentário no PR com URL
    import time
    for _ in range(50):
        if gh.comments:
            break
        time.sleep(0.1)
    assert any("Preview do Terabits" in c for c in gh.comments.values())
    # novo commit no PR → redeploy e comentário atualizado
    from helpers import git
    git(repo.path, "checkout", "-q", "feat-a")
    s2 = repo.commit("mais um")
    git(repo.path, "checkout", "-q", "main")
    gh.pulls = [pr(7, "feat-a", s2)]
    assert panel.previews_sync(aid)["updated"] == [7]
    assert panel.wait_idle(30)
    time.sleep(0.5)
    assert len(gh.comments) == 1
    # PR fechou → preview some (app e container)
    gh.pulls = []
    assert panel.previews_sync(aid)["removed"] == [7]
    assert panel.previews_list(aid) == []
    assert panel.db.q("SELECT id FROM apps WHERE preview_of IS NOT NULL") == []


def test_preview_skips_forks_and_limits(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    for n in (1, 2, 3):
        branch(repo, f"b{n}")
    panel.previews_configure(admin, aid, {"enabled": True, "max": 2})
    gh.pulls = [pr(1, "b1", "x"), pr(2, "b2", "x"), pr(3, "b3", "x"), pr(9, "evil", "x", fork=True), pr(10, "--upload-pack=x", "x")]
    r = panel.previews_sync(aid)
    assert r["created"] == [1, 2]
    whys = {s["pr"]: s["why"] for s in r["skipped"]}
    assert "fork" in whys[9] and "limite" in whys[3] and 10 in whys
    panel.wait_idle(30)


def test_preview_env_does_not_copy_database_urls(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "DATABASE_URL", "value": "postgres://app:pw@db:5432/prod", "secret": True}, {"key": "FEATURE", "value": "on"}])
    s = branch(repo, "feat-env")
    panel.previews_configure(admin, aid, {"enabled": True})
    gh.pulls = [pr(4, "feat-env", s)]
    panel.previews_sync(aid)
    panel.wait_idle(30)
    pid = panel.previews_list(aid)[0]["id"]
    got = {e["key"] for e in panel.db.q("SELECT key FROM envs WHERE app_id=?", (pid,))}
    assert "FEATURE" in got and "DATABASE_URL" not in got


def test_preview_needs_enable_and_rbac(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    assert panel.previews_sync(aid)["created"] == []
    panel.create_user(admin, "visitante", "Visitante-123456", "viewer")
    v = panel.auth(panel.login("visitante", "Visitante-123456")[0])
    with pytest.raises(Exception):
        panel.previews_configure(v, aid, {"enabled": True})
    with pytest.raises(Exception):
        panel.previews_configure(admin, aid, {"max": "abc"})
    with pytest.raises(Exception):
        panel.previews_configure(admin, aid, {"base_domain": "x y;z"})


def test_preview_webhook_event_syncs(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    s = branch(repo, "feat-w")
    panel.previews_configure(admin, aid, {"enabled": True})
    gh.pulls = [pr(5, "feat-w", s)]
    out = panel.github_webhook_event(panel.get_app(aid), "pull_request", {"action": "opened"})
    assert out["ok"]
    panel.wait_idle(30)
    assert len(panel.previews_list(aid)) == 1


def test_preview_with_database(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    s = branch(repo, "feat-db")
    panel.previews_configure(admin, aid, {"enabled": True, "db": "postgres"})
    gh.pulls = [pr(8, "feat-db", s)]
    panel.previews_sync(aid)
    panel.wait_idle(30)
    assert any("pr8" in d["name"] for d in panel.databases(admin))
    gh.pulls = []
    panel.previews_sync(aid)
    assert not any("pr8" in d["name"] for d in panel.databases(admin))


# ------------------------------------------------------------------ templates
def test_catalog_and_files():
    cat = {t["id"]: t for t in templates.catalog()}
    assert {"nestjs", "spring-boot", "nextjs-postgres", "node-worker", "python-cron", "static-nginx"} <= set(cat)
    for tid in cat:
        f = templates.files_of(tid)
        assert ("Dockerfile" in f or "compose.yaml" in f) and "terabits.toml" in f and "README.md" in f
        docker = next(text for name, text in f.items() if name.endswith("Dockerfile"))
        assert "USER" in docker and "HEALTHCHECK" in docker
    assert cat["nextjs-postgres"]["needs_db"] == "postgres"
    assert cat["python-cron"]["kind"] == "cron" and cat["python-cron"]["schedule"] == "0 3 * * *"
    json.loads(templates.files_of("nestjs")["package.json"])


def test_templates_toml_parses():
    from panel import repoconfig
    for tid in templates.TEMPLATES:
        cfg = repoconfig.parse_text(templates.files_of(tid)["terabits.toml"])
        assert not cfg.get("errors"), (tid, cfg)


def test_template_zip():
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(templates.make_zip("spring-boot")))
    names = z.namelist()
    assert "spring-boot/pom.xml" in names and "spring-boot/Dockerfile" in names


def test_starter_create_local_repo_and_deploy(panel, admin):
    r = panel.starter_create(admin, "static-nginx", {"name": "meu-site"})
    assert panel.wait_idle(60)
    app = panel.get_app(r["app_id"])
    assert app["container_port"] == 8080 and app["health_path"] == "/health"
    d = panel.deployment_view(r["deployment"])
    assert d["status"] in ("success", "failed")  # imagem simulada; o importante é o pipeline ter rodado com o repo gerado
    assert [s for s in d["stages"] if s["name"] == "source"][0]["status"] == "success"
    with pytest.raises(Exception):
        panel.starter_create(admin, "static-nginx", {"name": "meu-site"})
    with pytest.raises(Exception):
        panel.starter_create(admin, "static-nginx", {"name": "Nome Inválido!"})
    with pytest.raises(Exception):
        panel.starter_create(admin, "inexistente", {"name": "xx-yy"})


def test_template_nextjs_creates_and_links_database(panel, admin):
    r = panel.starter_create(admin, "nextjs-postgres", {"name": "loja-web", "deploy": False})
    assert r["database_id"]
    assert any(d["id"] == r["database_id"] for d in panel.databases(admin))


def test_template_cron_and_worker_types(panel, admin):
    c = panel.starter_create(admin, "python-cron", {"name": "limpeza", "deploy": False})
    a = panel.get_app(c["app_id"])
    assert a["kind"] == "cron" and a["schedule"] == "0 3 * * *" and a["run_command"]
    w = panel.starter_create(admin, "node-worker", {"name": "fila-worker", "deploy": False})
    assert panel.get_app(w["app_id"])["kind"] == "worker"


def test_template_push_to_github(panel, admin, gh):
    r = panel.starter_create(admin, "nestjs", {"name": "api-nest", "github_repo": "leo/api-nest", "create_repo": True, "deploy": False})
    assert "api-nest" in gh.repos
    assert {"Dockerfile", "terabits.toml", "package.json"} <= set(gh.files)
    assert r["repo_url"].startswith("https://github.com/leo/api-nest")
    with pytest.raises(Exception):
        panel.starter_create(admin, "nestjs", {"name": "api-nest2", "github_repo": "../x", "deploy": False})


def test_template_requires_role(panel, admin):
    panel.create_user(admin, "visitante", "Visitante-123456", "viewer")
    v = panel.auth(panel.login("visitante", "Visitante-123456")[0])
    with pytest.raises(Exception):
        panel.starter_create(v, "nestjs", {"name": "nao-pode"})


# ------------------------------------------------------------------ clientes, status público e uso
import time as _t


def client_with_app(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    c = panel.client_create(admin, {"name": "Padaria Alfa", "price_cpu_h": 0.1, "price_gb_h": 0.05, "price_backup_gb": 0.2})
    panel.client_update(admin, c["id"], {"apps": [aid]})
    return aid, panel.clients(admin)[0]


def test_client_crud_and_validation(panel, admin, repo):
    c = panel.client_create(admin, {"name": "Cliente Um"})
    assert c["slug"] == "cliente-um" and c["status_path"].startswith("/status/cliente-um-")
    with pytest.raises(Exception):
        panel.client_create(admin, {"name": "Cliente Um"})
    with pytest.raises(Exception):
        panel.client_update(admin, c["id"], {"price_cpu_h": -1})
    with pytest.raises(Exception):
        panel.client_update(admin, c["id"], {"slug": "x"})
    panel.create_user(admin, "dev1", "Devs-Teste-12345", "dev")
    d = panel.auth(panel.login("dev1", "Devs-Teste-12345")[0])
    with pytest.raises(Exception):
        panel.client_create(d, {"name": "Outro"})
    assert panel.client_delete(admin, c["id"])["ok"]


def test_public_status_page_is_safe(panel, admin, repo):
    aid, c = client_with_app(panel, admin, repo)
    panel.sample_once()
    key = c["status_path"].split("/status/")[1]
    d = panel.public_status(key)
    assert d["client"] == "Padaria Alfa" and d["apps"][0]["name"] == "demo-app" and d["apps"][0]["status"] == "up"
    assert len(d["apps"][0]["days"]) == 30
    page = panel.public_status_html(key)
    assert "Operacional" in page and "Padaria Alfa" in page
    for secret in ("repo_url", str(repo.path), "git_token", "container", "127.0.0.1", "branch"):
        assert secret not in page and secret not in json.dumps(d)
    # token errado, slug errado, desligada
    for bad in (key[:-1] + ("A" if key[-1] != "A" else "B"), "padaria-alfa-" + "x" * 12, "lixo", "../../etc/passwd"):
        with pytest.raises(Exception):
            panel.public_status(bad)
    panel.client_update(admin, c["id"], {"status_public": False})
    with pytest.raises(Exception):
        panel.public_status(key)
    panel.client_update(admin, c["id"], {"status_public": True})
    new = panel.client_rotate_token(admin, c["id"])
    with pytest.raises(Exception):
        panel.public_status(key)
    assert panel.public_status(new["status_path"].split("/status/")[1])


def test_public_status_html_escapes(panel, admin, repo):
    c = panel.client_create(admin, {"name": "X Corp", "title": "<script>alert(1)</script>"})
    out = panel.public_status_html(c["status_path"].split("/status/")[1])
    assert "<script>alert" not in out and "&lt;script&gt;" in out


def test_status_down_when_unhealthy_and_incident(panel, admin, repo, engine):
    aid, c = client_with_app(panel, admin, repo)
    panel.sample_once()
    key = c["status_path"].split("/status/")[1]
    assert panel.public_status(key)["overall"] == "up"
    for p in panel.db.q("SELECT name FROM ctr_samples WHERE kind='app' LIMIT 1"):
        pass
    now = _t.time()
    panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,?,?,?,?,?)", (now + 1, aid, 0, 0, 0, 0, 0, 1))
    panel.db.x("INSERT INTO alerts(key,severity,title,detail,since,resolved_at) VALUES(?,?,?,?,?,?)", (f"app.down:{aid}", "critical", "x", "y", now - 600, now - 60))
    d = panel.public_status(key)
    assert d["overall"] == "down" and d["apps"][0]["status"] == "down"
    assert d["incidents"] and d["incidents"][0]["minutes"] == 9.0
    assert "fora do ar" in panel.public_status_html(key)


def test_usage_report_and_csv(panel, admin, repo):
    aid, c = client_with_app(panel, admin, repo)
    app = panel.get_app(aid)
    now = _t.time()
    sh = panel.cfg.sample_seconds / 3600.0
    # 100 amostras com 50% de CPU e 512 MB, 90 saudáveis
    for i in range(100):
        panel._usage_add(app, now - 3600, 50.0, 512.0, 1 if i < 90 else 0, 1, 20.0)
    r = panel.usage_report(admin, c["id"], now - 7200, now)
    a = r["apps"][0]
    assert a["uptime_pct"] == 90.0 and a["avg_cpu_pct"] == 50.0 and a["avg_mem_mb"] == 512.0 and a["avg_latency_ms"] == 20.0
    assert a["cpu_hours"] == pytest.approx(100 * 0.5 * sh, abs=1e-3)
    assert a["gb_hours"] == pytest.approx(100 * 0.5 * sh, abs=1e-3)
    assert r["cost"]["cpu"] == pytest.approx(r["totals"]["cpu_h"] * 0.1, abs=0.01)
    csv_text = panel.usage_csv(admin, c["id"], now - 7200, now)
    assert "Padaria Alfa" in csv_text and "custo_total" in csv_text and "demo-app" in csv_text
    with pytest.raises(Exception):
        panel.usage_report(admin, c["id"], now, now - 5)
    with pytest.raises(Exception):
        panel.usage_report(admin, c["id"], now - 500 * 86400, now)


def test_csv_formula_injection_guard():
    from panel.clients import _csv_safe
    assert _csv_safe("=1+1").startswith("'") and _csv_safe("normal") == "normal"


def test_http_public_status_and_new_routes(panel, admin, repo):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from panel import api
    aid, c = client_with_app(panel, admin, repo)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        r = urllib.request.urlopen(base + c["status_path"])
        body = r.read().decode()
        assert r.status == 200 and "Padaria Alfa" in body
        assert r.headers["X-Frame-Options"] == "DENY" and "default-src 'self'" in r.headers["Content-Security-Policy"]
        j = json.loads(urllib.request.urlopen(base + "/api/public/status/" + c["status_path"].split("/status/")[1]).read())
        assert j["client"] == "Padaria Alfa"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/status/padaria-alfa-" + "z" * 12)
        assert e.value.code == 404
        # rotas autenticadas exigem token
        for path in ("/api/clients", "/api/starters", f"/api/apps/{aid}/previews", f"/api/apps/{aid}/jobs"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + path)
            assert e.value.code == 401
        tok = panel.login("admin", "Admin-Teste-123")[0]
        req = urllib.request.Request(base + "/api/starters", headers={"Authorization": f"Bearer {tok}"})
        assert len(json.loads(urllib.request.urlopen(req).read())) >= 6
        req = urllib.request.Request(base + "/api/starters/nestjs/zip", headers={"Authorization": f"Bearer {tok}"})
        assert urllib.request.urlopen(req).read()[:2] == b"PK"
    finally:
        srv.shutdown()


def test_status_key_parsing_with_hyphenated_slug_and_lowercase_token(panel, admin):
    c = panel.client_create(admin, {"name": "Colégio Açaí Grande"})
    assert c["slug"] == "colegio-acai-grande"
    for tok in ("abcdefghijklmnop", "ab-cdefghijklmno", "0123456789-abcde"):
        panel.db.x("UPDATE clients SET status_token=? WHERE id=?", (tok, c["id"]))
        assert panel.public_status(f"colegio-acai-grande-{tok}")["client"] == "Colégio Açaí Grande"
    with pytest.raises(Exception):
        panel.public_status("colegio-acai-grande-abcdefghijklmnoq")


def test_manual_job_run_via_api_records_audit_and_finishes(panel, admin):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from panel import api
    c = panel.starter_create(admin, "python-cron", {"name": "limpeza-api"})
    assert panel.wait_idle(60)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tok = panel.login("admin", "Admin-Teste-123")[0]
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/apps/{c['app_id']}/jobs/run", method="POST", data=b"{}", headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
        rid = json.loads(urllib.request.urlopen(req).read())["run_id"]
    finally:
        srv.shutdown()
    import time
    for _ in range(50):
        if panel.job_run_log(rid)["status"] != "running":
            break
        time.sleep(0.1)
    assert panel.job_run_log(rid)["status"] == "success"
    assert ("job", c["app_id"]) not in panel._running
    assert any(r["action"] == "job.executado" for r in panel.db.q("SELECT action FROM audit"))
