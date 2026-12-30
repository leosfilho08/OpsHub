"""Painel de testes por aplicação: cadastro, isolamento, pipeline, agenda, histórico e testes prontos."""
import io
import json
import tarfile
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from panel import gitops, testdetect, testkinds, testreport
from panel.enginetests import read_report
from panel.errors import PanelError

from helpers import Repo, deploy, git, new_app


@pytest.fixture
def dev(panel, admin):
    panel.create_user(admin, "dev1", "Dev-Teste-1234", "dev")
    return panel.auth(panel.login("dev1", "Dev-Teste-1234")[0])


@pytest.fixture
def app(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    return aid


@pytest.fixture
def site():
    """Uma aplicação de mentira com páginas boas, lentas e quebradas."""
    pages = {"/": (200, '<a href="/ok">ok</a><a href="/some">some</a><img src="/logo.png"><a href="https://fora.example/x">fora</a>'), "/ok": (200, "<h1>Olá, João</h1>"), "/logo.png": (200, "x"), "/erro": (500, "")}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/leva":
                self.send_response(302)
                self.send_header("Location", "/ok")
                return self.end_headers()
            if self.path == "/foge":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                return self.end_headers()
            code, body = pages.get(self.path, (404, ""))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


UNIT = {"name": "Unidade", "source": "app", "image": "node:22-alpine", "command": "npm test"}
PAGE = {"name": "Início abre", "source": "ready", "kind": "page", "config": {"pages": [{"path": "/health"}]}}


def add(panel, admin, aid, base=None, **over):
    return panel.test_save(admin, aid, {**(base or UNIT), **over})


def finished(panel, aid, rid, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        r = panel.test_run_view(aid, rid)
        if r["status"] not in ("queued", "running"):
            return r
        time.sleep(0.05)
    raise AssertionError("o teste não terminou")


def last(panel, aid, tid):
    return next(t for t in panel.tests_overview(aid)["tests"] if t["id"] == tid)["last"]


def stage(dep, name):
    return next((s for s in dep["stages"] if s["name"] == name), None)


# ------------------------------------------------------------------ cadastro
@pytest.mark.parametrize("change, says", [
    ({"name": " "}, "dê um nome"), ({"image": "-v /:/x"}, "imagem"), ({"command": ""}, "comando"), ({"dir": "../fora"}, "pasta"), ({"minutes": 90}, "1 a 60"), ({"memory": "64g"}, "memória"),
    ({"env_keys": ["A B"]}, "variáveis"), ({"schedule": "toda hora"}, "agendamento"), ({"moment": "nunca"}, "momento"), ({"source": "git", "repo_url": "-x"}, "repositório"),
    ({"source": "ready", "kind": "mágico"}, "desconhecido"), ({"source": "ready", "kind": "page", "config": {"pages": [{"path": "http://169.254.169.254/"}]}}, "caminho inválido"),
    ({"source": "ready", "kind": "load", "config": {"users": 500}}, "1 a 20")])
def test_bad_fields_are_refused_with_the_reason(panel, admin, app, change, says):
    with pytest.raises(PanelError, match=says):
        add(panel, admin, app, **change)


def test_edit_keeps_what_was_not_sent_and_never_shows_the_token(panel, admin, app, repo):
    tid = add(panel, admin, app, name="Ponta a ponta", source="git", repo_url=str(repo.path), token="tk-secreto", env_keys=["B", "A"], minutes=5)
    assert panel.db.conn.execute("SELECT token FROM app_tests").fetchone()[0].startswith("enc:"), "o token fica cifrado no banco"
    panel.test_save(admin, app, {"blocking": False}, tid)
    t = panel.tests_overview(app)["tests"][0]
    assert (t["minutes"], t["env_keys"], t["blocking"], t["has_token"]) == (5, ["A", "B"], False, True) and "tk-secreto" not in json.dumps(panel.tests_overview(app))
    panel.test_save(admin, app, {"repo_url": "https://outro.example/testes.git"}, tid)
    assert not panel.tests_overview(app)["tests"][0]["has_token"], "o token de um endereço não vai para outro"


def test_names_are_unique_and_only_the_original_app_has_tests(panel, admin, app):
    add(panel, admin, app)
    with pytest.raises(PanelError, match="mesmo nome|esse nome"):
        add(panel, admin, app, name="unidade")
    child = panel.test_env_create(admin, app, {"deploy": False})["id"]
    with pytest.raises(PanelError, match="original"):
        add(panel, admin, child)


def test_locked_test_only_changes_by_an_admin(panel, admin, dev, app):
    tid = add(panel, dev, app)
    with pytest.raises(PanelError, match="administrador"):
        panel.test_save(dev, app, {"locked": True}, tid)
    panel.test_save(admin, app, {"locked": True}, tid)
    for change in ({"enabled": False}, {"command": "true"}, {"locked": False}):
        with pytest.raises(PanelError, match="administrador"):
            panel.test_save(dev, app, change, tid)
    with pytest.raises(PanelError, match="administrador"):
        panel.test_remove(dev, app, tid)
    assert finished(panel, app, panel.start_test("dev1", app, tid))["status"] == "passed", "rodar continua permitido"


def test_worker_and_compose_refuse_what_cannot_run(panel, admin, repo):
    w = new_app(panel, admin, repo, name="fila", kind="worker", run_command="node worker.js")
    with pytest.raises(PanelError, match="não abre uma página"):
        add(panel, admin, w, PAGE)
    assert add(panel, admin, w)


# ------------------------------------------------------------------ isolamento
def test_box_gets_a_copy_without_git_nor_variables(panel, admin, app, repo, engine):
    repo.commit("pasta de testes", **{".gitattributes": "n.txt export-ignore\n"})
    panel.db.x("INSERT INTO envs(app_id,key,value) VALUES(?,?,?)", (app, "SENHA_BANCO", "muito-secreta"))
    deploy(panel, app)
    tid = add(panel, admin, app, dir=".", memory="2g", minutes=3)
    run = finished(panel, app, panel.start_test("admin", app, tid))
    box = engine.shared["isolated"][-1]
    assert run["status"] == "passed" and run["trigger"] == "manual" and run["sha"]
    assert "src/Dockerfile" in box["files"] and "src/n.txt" in box["files"], "export-ignore não esconde arquivo do teste"
    assert not [f for f in box["files"] if ".git/" in f or f.endswith("/.git")]
    assert set(box["env"]) == {"CI", "COMMIT_SHA"} and box["join"] == "" and (box["memory"], box["timeout"]) == ("2g", 180)


def test_only_chosen_variables_enter_and_they_are_hidden_in_the_log(panel, admin, app, engine):
    panel.db.x("INSERT INTO envs(app_id,key,value) VALUES(?,?,?)", (app, "MOSTRA", "valor-escondido"))
    panel.db.x("INSERT INTO envs(app_id,key,value) VALUES(?,?,?)", (app, "OUTRA", "nao-vai"))
    run = finished(panel, app, panel.start_test("admin", app, add(panel, admin, app, env_keys=["MOSTRA"])))
    env = engine.shared["isolated"][-1]["env"]
    assert env["MOSTRA"] == "valor-escondido" and "OUTRA" not in env
    assert "valor-escondido" not in run["log"] and "***" in run["log"]


def test_other_repository_comes_with_the_app_code_and_its_address(panel, admin, app, tmp_path, engine):
    e2e = Repo(tmp_path / "e2e")
    e2e.commit("cenários", **{"cenario.js": "ok"})
    tid = add(panel, admin, app, name="Ponta a ponta", source="git", repo_url=str(e2e.path), branch="main", opens_app=True)
    run = finished(panel, app, panel.start_test("admin", app, tid))
    box = engine.shared["isolated"][-1]
    assert run["status"] == "passed", run["note"]
    assert {"src/cenario.js", "app/Dockerfile"} <= box["files"] and box["env"]["APP_DIR"] == "/app"
    assert box["env"]["TEST_URL"] == "http://aplicacao:3000" and box["join"] == "tb-demo-app"


def test_clone_does_not_keep_the_token(tmp_path, repo, monkeypatch):
    monkeypatch.setattr(gitops, "auth_url", lambda url, token: url.replace("file://", "file://") + ("" if not token else "/"))
    dest = tmp_path / "clone"
    for _ in range(2):          # clonar e atualizar
        gitops.sync(str(repo.path), "segredo", "main", dest)
        assert f"url = {repo.path}\n" in (dest / ".git/config").read_text()


# ------------------------------------------------------------------ pipeline
def test_blocking_test_stops_before_building(panel, admin, app, repo, engine):
    tid = add(panel, admin, app, command="npm test -- --reporter=junit")
    ok = deploy(panel, app)
    assert ok["status"] == "success" and "✔ Unidade: 2 passaram" in stage(ok, "test")["log"]
    repo.commit("quebra", TESTFAIL="1")
    built = engine.shared["build_seq"]
    bad = deploy(panel, app)
    assert bad["status"] == "failed" and stage(bad, "build")["status"] == "skipped" and engine.shared["build_seq"] == built
    assert "✘ Unidade: 1 de 3 falharam" in stage(bad, "test")["log"] and "esperado 30, veio 29" in stage(bad, "test")["log"]
    assert "aba Testes" in panel.diagnosis_for(bad["id"])["cause"]
    run = last(panel, app, tid)
    assert (run["deployment_id"], run["total"], run["failed"], run["skipped"]) == (bad["id"], 3, 1, 1)
    panel.test_save(admin, app, {"enabled": False}, tid)
    assert deploy(panel, app)["status"] == "success", "desligado não roda"


def test_warning_test_lets_the_deploy_go(panel, admin, app):
    add(panel, admin, app, command="exit 1", blocking=False)
    d = deploy(panel, app)
    assert d["status"] == "success" and stage(d, "test")["status"] == "warning" and "⚠ Unidade" in stage(d, "test")["log"]


def test_ready_test_checks_the_candidate_before_anyone_sees_it(panel, admin, app):
    add(panel, admin, app, PAGE)
    assert deploy(panel, app)["status"] == "success"
    before = panel.get_app(app)["current_deployment_id"]
    add(panel, admin, app, PAGE, name="Página nova", config={"pages": [{"path": "/nao-existe-mesmo", "text": "zzz"}]})
    d = deploy(panel, app)
    assert d["status"] == "failed" and stage(d, "candidate")["status"] == "failed" and stage(d, "deploy")["status"] == "skipped"
    assert panel.get_app(app)["current_deployment_id"] == before and "não foi alterada" in d["note"]


def test_failed_test_after_publishing_brings_the_old_version_back(panel, admin, app, repo):
    tid = add(panel, admin, app, moment="after", command="npm test")
    ok = deploy(panel, app)
    assert ok["status"] == "success" and [s["name"] for s in ok["stages"]][-1] == "verify" and stage(ok, "verify")["label"] == "Testes depois de publicar"
    good = panel.get_app(app)["current_deployment_id"]
    repo.commit("quebra", TESTFAIL="1")
    bad = deploy(panel, app)
    assert bad["status"] == "failed" and stage(bad, "smoke")["status"] == "success" and stage(bad, "verify")["status"] == "failed"
    assert "volta automática" in bad["note"] and panel.get_app(app)["current_deployment_id"] == good
    assert last(panel, app, tid)["status"] == "failed"


def test_rollback_and_validation_do_not_run_the_after_tests(panel, admin, app, repo):
    first = panel.get_app(app)["current_deployment_id"]
    add(panel, admin, app, moment="after")
    v = panel.app_view(panel.get_app(app), admin)
    assert v["tests_after"] and not v["tests_before"]                         # é o que o desenho em Configurar mostra
    repo.commit("dois")
    deploy(panel, app)
    did = panel.start_rollback(admin, app, first)
    assert panel.wait_idle(30)
    assert not stage(panel.deployment_view(did), "verify")
    check = panel.start_deploy("admin", app, "check")
    assert panel.wait_idle(30) and not stage(panel.deployment_view(check), "verify")


def test_mandatory_rule_accepts_a_registered_test(panel, admin, app):
    panel.pipeline_defaults_set(admin, {**panel.pipeline_defaults(), "locked": ["tests"]})
    d = deploy(panel, app)
    assert d["status"] == "failed" and "aba Testes" in stage(d, "test")["log"]
    tid = add(panel, admin, app)
    assert panel.tests_overview(app)["required"] and deploy(panel, app)["status"] == "success"
    panel.test_save(admin, app, {"blocking": False}, tid)
    assert deploy(panel, app)["status"] == "failed", "um teste que só avisa não cumpre a regra"


def test_test_environment_runs_the_tests_and_holds_the_promotion(panel, admin, app, repo, engine):
    env = panel.test_env_create(admin, app, {})["id"]
    assert panel.wait_idle(30)
    after = add(panel, admin, app, moment="after", opens_app=True, blocking=True)
    repo.commit("nova")
    d = deploy(panel, env)
    assert d["status"] == "success" and last(panel, app, after)["place"] == "test"
    assert engine.shared["isolated"][-1]["join"] == f"tb-{panel.get_app(env)['slug']}"
    panel.sample_once()
    assert panel.promote_plan(app)["safe"]
    run = finished(panel, app, panel.start_test("admin", app, after))
    assert run["place"] == "test", "teste escrito pela equipe que abre a aplicação não toca na produção"
    panel.test_save(admin, app, {"command": "exit 1"}, after)
    finished(panel, app, panel.start_test("admin", app, after))
    plan = panel.promote_plan(app)
    assert not plan["safe"] and any("Testes que falharam nesta versão: Unidade" in c["title"] for c in plan["checks"])
    panel.test_save(admin, app, {"blocking": False}, after)
    assert panel.promote_plan(app)["safe"]
    did = panel.start_promotion(admin, app)
    assert panel.wait_idle(30) and not stage(panel.deployment_view(did), "verify"), "a imagem já passou por eles no teste"


# ------------------------------------------------------------------ rodar, cancelar, agendar
def test_cancel_and_no_double_run(panel, admin, app):
    tid = add(panel, admin, app, command="espera")
    rid = panel.start_test("admin", app, tid)
    for _ in range(100):
        if panel.test_run_view(app, rid)["status"] == "running":
            break
        time.sleep(0.02)
    with pytest.raises(PanelError, match="já está rodando"):
        panel.start_test("admin", app, tid)
    with pytest.raises(PanelError, match="está rodando"):
        panel.test_remove(admin, app, tid)
    panel.test_cancel(admin, app, rid)
    assert finished(panel, app, rid)["status"] == "canceled"
    with pytest.raises(PanelError, match="já terminou"):
        panel.test_cancel(admin, app, rid)


def test_time_limit_and_command_not_found_explain_themselves(panel, admin, app, engine, monkeypatch):
    for code, says in ((124, "tempo máximo"), (-9, "faltou memória"), (127, "não encontrado")):
        monkeypatch.setattr(engine, "run_isolated", lambda *a, code=code, **k: (code, "saida", {}))
        r = finished(panel, app, panel.start_test("admin", app, add(panel, admin, app, name=f"t{code}")))
        assert r["status"] == "failed" and says in r["note"]
    monkeypatch.setattr(engine, "run_isolated", lambda *a, **k: (125, "x\npull access denied", {}))
    r = finished(panel, app, panel.start_test("admin", app, add(panel, admin, app, name="sem imagem")))
    assert (r["status"], r["note"]) == ("error", "pull access denied")


def test_schedule_fires_once_and_failure_becomes_an_alert(panel, admin, app):
    tid = add(panel, admin, app, moment="manual", schedule="30 3 * * *", command="exit 1")
    now = datetime(2026, 12, 25, 3, 30, 12)
    assert panel.tests_tick(now.replace(minute=29)) == []
    fired = panel.tests_tick(now)
    assert len(fired) == 1 and panel.tests_tick(now.replace(second=40)) == []
    assert finished(panel, app, fired[0])["trigger"] == "schedule"
    alert = lambda: panel.db.one("SELECT * FROM alerts WHERE key=? AND resolved_at IS NULL", (f"test.failed:{app}:{tid}",))  # noqa: E731
    for _ in range(100):
        if alert():
            break
        time.sleep(0.02)
    assert "Unidade" in alert()["title"]
    from panel.monitor import alert_link
    assert alert_link(alert()["key"]) == f"#/apps/{app}/tests"
    panel.test_save(admin, app, {"command": "true"}, tid)
    finished(panel, app, panel.start_test("admin", app, tid))
    for _ in range(100):
        if not alert():
            break
        time.sleep(0.02)
    assert not alert(), "passou de novo: o aviso se resolve"


def test_run_all_says_what_could_not_run(panel, admin, repo):
    aid = new_app(panel, admin, repo, name="nunca-publicada")
    add(panel, admin, aid)
    add(panel, admin, aid, PAGE)
    r = panel.start_tests(admin, aid)
    assert len(r["runs"]) == 1 and r["skipped"] == ["Início abre: publique a aplicação antes: este teste precisa dela no ar"]
    assert finished(panel, aid, r["runs"][0])["status"] == "passed", "sem versão no ar, usa o último commit"


def test_history_is_limited_and_removal_leaves_nothing(panel, admin, app, monkeypatch):
    monkeypatch.setattr("panel.apptests.KEEP_RUNS", 3)
    tid = add(panel, admin, app)
    for _ in range(5):
        finished(panel, app, panel.start_test("admin", app, tid))
    assert panel.db.one("SELECT COUNT(*) AS n FROM test_runs")["n"] == 3
    assert panel.wait_idle(5)
    panel.delete_app(admin, app)
    assert not panel.db.q("SELECT 1 FROM test_runs UNION SELECT 1 FROM app_tests")


def test_interrupted_run_is_closed_when_the_panel_starts(panel, admin, app, engine):
    tid = add(panel, admin, app)
    rid = panel.db.x("INSERT INTO test_runs(test_id,app_id,trigger,status,started_at) VALUES(?,?,'manual','running',?)", (tid, app, time.time()))
    panel.tests_init()
    assert panel.test_run_view(app, rid)["status"] == "error"
    for _ in range(100):
        if ("clean-tests",) in engine.history:
            break
        time.sleep(0.02)
    assert ("clean-tests",) in engine.history


# ------------------------------------------------------------------ relatórios
def test_junit_is_read_and_a_dangerous_one_is_refused():
    xml = b'<testsuites><testsuite><testcase classname="A" name="um" time="1,234.5"/><testcase name="dois"><failure message="veio 3">linha 9</failure></testcase><testcase name="tres"><skipped/></testcase></testsuite></testsuites>'
    cases = testreport.read_cases({"a.xml": xml, "copia.xml": xml}, "")
    assert [(c["name"], c["status"]) for c in cases] == [("dois", "failed"), ("A › um", "passed"), ("tres", "skipped")] and cases[0]["message"] == "veio 3\nlinha 9"
    assert testreport.totals(cases) == {"total": 3, "failed": 1, "skipped": 1}
    bomb = b'<!DOCTYPE x [<!ENTITY a "aaaa">]><testsuite><testcase name="&a;"/></testsuite>'
    assert testreport.from_junit({"b.xml": bomb, "c.xml": b"<quebrado"}) == []


@pytest.mark.parametrize("log, want", [
    ("=== RUN TestSoma\n--- PASS: TestSoma (0.01s)\n--- FAIL: TestX (0.00s)", [("TestX", "failed"), ("TestSoma", "passed")]),
    ("test soma ... ok\ntest mal ... FAILED\ntest x ... ignored", [("mal", "failed"), ("soma", "passed"), ("x", "skipped")]),
    ("TAP version 13\nok 1 - soma\nnot ok 2 - resto\nok 3 - rede # SKIP sem rede", [("resto", "failed"), ("soma", "passed"), ("rede", "skipped")]),
    ("test_soma (t.T.test_soma) ... ok\ntest_mal (t.T.test_mal) ... FAIL", [("test_mal (t.T.test_mal)", "failed"), ("test_soma (t.T.test_soma)", "passed")]),
    ("tudo certo", [])])
def test_cases_are_read_from_the_log(log, want):
    assert [(c["name"], c["status"]) for c in testreport.read_cases({}, log)] == want


def test_report_archive_only_gives_small_xml_files():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for name, size in (("tb-report/a.xml", 3), ("tb-report/b.txt", 3), ("tb-report/enorme.xml", 6 << 20)):
            info = tarfile.TarInfo(name)
            info.size = size
            t.addfile(info, io.BytesIO(b"x" * size))
        link = tarfile.TarInfo("tb-report/link.xml")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    assert read_report(out.getvalue()) == {"a.xml": b"xxx"} and read_report(b"lixo") == {}


# ------------------------------------------------------------------ prontos
def check(kind, url, **config):
    said = []
    return testkinds.run(kind, testkinds.Check(url, testkinds.clean_config(kind, config), "", said.append)), said


def test_ready_tests_against_a_real_page(site):
    cases, _ = check("page", site, pages=[{"path": "/leva", "text": "olá, joão"}, {"path": "/ok", "text": "Maria"}, {"path": "/erro"}])
    assert [c["status"] for c in cases] == ["passed", "failed", "failed"] and "Maria" in cases[1]["message"] and "500" in cases[2]["message"]
    cases, _ = check("links", site)
    assert [(c["name"], c["status"]) for c in cases] == [("Link /some", "failed")] and "está em /" in cases[0]["message"], "endereço de fora não é seguido"
    assert check("speed", site, path="/ok", max_ms=5000)[0][0]["status"] == "passed"
    assert check("speed", site, path="/some")[0][0]["status"] == "failed"
    cases, said = check("load", site, path="/ok", users=3, seconds=3, max_ms=5000)
    assert all(c["status"] == "passed" for c in cases) and "3 pessoas" in said[0]
    assert check("https", site)[0][0]["status"] == "skipped", "sem domínio não há o que conferir"


def test_redirect_out_of_the_app_is_not_followed(site):
    status, body, _, err, final = testkinds.fetch(site + "/foge")
    assert (status, body, err) == (302, b"", "") and final.startswith(site)


# ------------------------------------------------------------------ procurar no repositório
def test_repository_tests_are_found(tmp_path, panel, admin, app, repo):
    files = {"package.json": json.dumps({"scripts": {"test": "vitest run"}, "devDependencies": {"@playwright/test": "^1.50.1"}}), "package-lock.json": json.dumps({"packages": {"node_modules/@playwright/test": {"version": "1.52.0"}}}),
             "api/requirements.txt": "flask", "api/tests/test_a.py": "", "svc/go.mod": "module x\ngo 1.22\n", "svc/a_test.go": "", "java/pom.xml": "<project/>", "java/src/test/T.java": "", "node_modules/x/package.json": json.dumps({"scripts": {"test": "node --test"}})}
    root = tmp_path / "mono"
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(body)
    found = {(s["dir"], s["name"]): s for s in testdetect.detect(root)}
    assert set(found) == {(".", "Playwright"), (".", "Testes do Node.js"), ("api", "pytest"), ("svc", "Testes do Go"), ("java", "Testes do Maven")}
    assert found[(".", "Playwright")]["image"] == "mcr.microsoft.com/playwright:v1.52.0-noble" and found[(".", "Playwright")]["opens_app"]
    assert "npx vitest run" in found[(".", "Testes do Node.js")]["command"] and "golang:1.22" in found[("svc", "Testes do Go")]["image"]
    repo.commit("com testes", **{"package.json": json.dumps({"scripts": {"test": "node --test"}})})
    deploy(panel, app)
    assert [s["name"] for s in panel.tests_found(admin, app, {})["found"]] == ["Testes do Node.js"]
    git(repo.path, "branch", "outra")
    r = panel.tests_found(admin, app, {"repo_url": str(repo.path), "branch": "sumiu"})
    assert r["branch"] == "main" and r["branches"] == ["main", "outra"] and r["found"]
    with pytest.raises(PanelError, match="não foi possível ler"):
        panel.tests_found(admin, app, {"repo_url": str(tmp_path / "nada")})


# ------------------------------------------------------------------ testes que o código tem e ninguém ligou
def test_tests_in_the_code_that_nobody_turned_on_are_said_and_turned_on_at_once(panel, admin, app, repo):
    focus = lambda: panel.overview(admin)["focus"]
    assert focus()["idle_tests"] == {"names": []}, "sem teste no código também não é defeito"
    unit = json.dumps({"scripts": {"test": "node --test"}})
    for folder in ("backend", "frontend", "e2e"):
        (repo.path / folder).mkdir()
    repo.commit("com testes", **{"backend/package.json": unit, "frontend/package.json": unit, "e2e/package.json": json.dumps({"devDependencies": {"@playwright/test": "1.52.0"}})})
    dep = deploy(panel, app)
    names = ["Testes do Node.js (backend)", "Testes do Node.js (frontend)"]        # o que abre a aplicação fica para a pessoa decidir
    assert focus()["idle_tests"] == {"names": names} and panel.tests_overview(app, admin)["idle"] == names
    view = panel.deployment_view(dep["id"])
    log = next(s["log"] for s in view["stages"] if s["name"] == "test")
    assert view["idle_tests"] == {"names": names} and "o código tem testes que esta publicação não rodou" in log
    r = panel.adopt_tests(admin, app)
    assert r["added"] == 2 and len(r["runs"]) == 2 and not r["skipped"]
    for rid in r["runs"]:
        finished(panel, app, rid)
    saved = panel.tests_overview(app, admin)
    assert {(t["name"], t["dir"], t["moment"], t["blocking"]) for t in saved["tests"]} == {(names[0], "backend", "before", False), (names[1], "frontend", "before", False)} and saved["idle"] == []
    with pytest.raises(PanelError, match="não há testes para ligar"):
        panel.adopt_tests(admin, app)
    done = deploy(panel, app)
    assert next(s["status"] for s in panel.deployment_view(done["id"])["stages"] if s["name"] == "test") == "success" and focus()["idle_tests"] is None


def test_idle_tests_are_not_offered_where_they_were_chosen_or_not_expected(panel, admin, dev, app, repo):
    repo.commit("com testes", **{"package.json": json.dumps({"scripts": {"test": "node --test"}})})
    first = deploy(panel, app)
    deploy(panel, app)
    assert panel.overview({**admin, "client_id": 999})["focus"] is None
    back = panel.start_rollback(admin, app, first["id"])
    assert panel.wait_idle(30)
    assert panel.deployment_view(back)["idle_tests"] is None, "voltar versão nunca roda testes"
    tid = add(panel, dev, app, enabled=False)
    assert panel.idle_tests(panel.get_app(app)) is None, "desligado de propósito"
    panel.test_remove(dev, app, tid)
    panel.update_app(admin, app, {"test_image": "node:22-alpine", "test_command": "npm test"})
    assert panel.idle_tests(panel.get_app(app)) is None
