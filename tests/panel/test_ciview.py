"""CI da própria aplicação dentro do painel (GitHub Actions / GitLab CI): execuções, jobs, passo que falhou e aviso."""
import base64
import http.server
import json
import threading
import time

import pytest

from helpers import new_app
from panel import ciflow, github
from panel.service import PanelError

GH_TOKEN = "ghp_" + "a" * 36
GL_TOKEN = "glpat-" + "b" * 24


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class FakeGH:
    def __init__(self):
        self.runs, self.jobs, self.calls, self.status, self.logs, self.workflow, self.old = [], {}, [], 200, {}, "", []

    def __call__(self, method, url, headers, body, timeout=15):
        assert method == "GET"
        assert GH_TOKEN not in url
        self.calls.append(url)
        path = url.split("api.github.com", 1)[1]
        if "/actions/runs?head_sha=" in path:
            return 200, json.dumps({"workflow_runs": self.old}), {}
        if "/actions/runs?" in path:
            return self.status, json.dumps({"workflow_runs": self.runs}), {}
        if "/actions/runs/" in path and "/jobs" in path:
            rid = path.split("/actions/runs/")[1].split("/")[0]
            return (200, json.dumps({"jobs": self.jobs[rid]}), {}) if rid in self.jobs else (404, "{}", {})
        if path.startswith("/repos/acme/loja/actions/jobs/"):
            return self.logs.get(path.split("/jobs/")[1].split("/")[0], (404, "{}", {}))
        if "/actions/runs/" in path:
            rid = path.rsplit("/", 1)[1]
            return next(((200, json.dumps(r), {}) for r in self.runs if str(r["id"]) == rid), (404, "{}", {}))
        if "/contents/.github/workflows/ci.yml?ref=" in path and self.workflow:
            return 200, json.dumps({"content": base64.b64encode(self.workflow.encode()).decode()}), {}
        return 404, "{}", {}


def run(i, status="completed", concl="success", sha="a" * 40, name="CI", t0=1_700_000_000):
    return {"id": i, "name": name, "status": status, "conclusion": concl, "head_sha": sha, "head_branch": "main", "event": "push", "display_title": "mensagem do commit",
            "run_started_at": iso(t0), "created_at": iso(t0), "updated_at": iso(t0 + 95), "run_attempt": 1, "html_url": f"https://github.com/acme/loja/actions/runs/{i}", "path": ".github/workflows/ci.yml"}


@pytest.fixture
def gh(panel, admin, repo):
    f = FakeGH()
    panel.github_transport = f
    panel.github_configure(admin, {"token": GH_TOKEN})
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://github.com/acme/loja.git', branch='main' WHERE id=?", (app,))
    f.app_id = app
    return f


def test_runs_are_normalized_and_texts_are_safe(panel, gh):
    gh.runs = [run(11, "in_progress", None), run(10, "completed", "failure", name="Build " + GH_TOKEN), run(9)]
    r = panel.ci_runs(gh.app_id)
    assert r["available"] and r["provider"] == "github" and r["repo"] == "acme/loja" and r["running"] == 1
    assert [x["status"] for x in r["runs"]] == ["running", "failed", "success"]
    assert r["runs"][1]["duration_s"] == 95 and r["runs"][0]["duration_s"] is None and r["runs"][2]["sha"] == "aaaaaaa"
    assert GH_TOKEN not in json.dumps(r)           # segredos no nome da execução são removidos
    assert r["runs"][0]["url"] == "https://github.com/acme/loja/actions/runs/11"


def test_foreign_links_are_dropped(panel, gh):
    bad = run(5)
    bad["html_url"] = "https://evil.example.com/x"
    gh.runs = [bad, dict(run(6), html_url="javascript:alert(1)")]
    assert [x["url"] for x in panel.ci_runs(gh.app_id)["runs"]] == ["", ""]


def test_runs_are_cached_briefly_and_filter_by_commit(panel, gh):
    gh.runs = [run(1, sha="1" * 40), run(2, sha="2" * 40)]
    panel.ci_runs(gh.app_id)
    panel.ci_runs(gh.app_id)
    assert len([c for c in gh.calls if "/actions/runs?" in c]) == 1        # respeita o limite de requisições do provedor
    assert [x["id"] for x in panel.ci_runs(gh.app_id, "2222222")["runs"]] == ["2"]
    with pytest.raises(PanelError):
        panel.ci_runs(gh.app_id, "zz; rm")


def test_job_detail_finds_failed_job_and_step_with_hint(panel, gh):
    gh.jobs["10"] = [{"name": "lint", "status": "completed", "conclusion": "success", "started_at": iso(1), "completed_at": iso(31), "html_url": "https://github.com/acme/loja/actions/runs/10/job/1", "steps": []},
                     {"name": "test", "status": "completed", "conclusion": "failure", "started_at": iso(1), "completed_at": iso(61), "html_url": "https://github.com/acme/loja/actions/runs/10/job/2",
                      "steps": [{"number": 1, "name": "Checkout", "status": "completed", "conclusion": "success"}, {"number": 2, "name": "Run npm test", "status": "completed", "conclusion": "failure"}]}]
    d = panel.ci_run(gh.app_id, "10")
    assert d["failed_job"] == "test" and d["failed_step"] == "Run npm test" and "«test»" in d["summary"] and "testes" in d["hint"]
    assert d["jobs"][1]["duration_s"] == 60 and d["log_url"].endswith("/job/2")


WORKFLOW = """
name: CI
on: [push]
jobs:
  lint:
    runs-on: ubuntu-latest
    steps: [{run: make lint}]
  test:
    name: Testes (${{ matrix.py }})
    needs: lint
    strategy: {matrix: {py: ["3.11", "3.12"]}}
    steps:
      - run: |
          pytest
  imagem:
    name: Imagem
    needs: [lint, test]
    uses: ./.github/workflows/imagem.yml
  publicar:
    name: Publicar
    needs: imagem
    steps: []
"""


def job(i, name, status="completed", concl="success"):
    return {"id": i, "name": name, "status": status, "conclusion": concl, "started_at": iso(1), "completed_at": iso(31) if concl else None, "html_url": "", "steps": []}


def test_whole_drawing_comes_from_the_workflow_file(panel, gh):
    gh.workflow, gh.runs = WORKFLOW, [run(10, "in_progress", None)]
    gh.jobs["10"] = [job(1, "lint"), job(2, "Testes (3.12)", "in_progress", None), job(3, "Testes (3.11)")]
    d = panel.ci_run(gh.app_id, "10")
    assert d["order_known"] and d["columns"] == ["Etapa 1", "Etapa 2", "Etapa 3", "Etapa 4"]
    assert [(j["name"], j["col"], j["status"]) for j in d["jobs"]] == [
        ("lint", 0, "success"), ("Testes (3.12)", 1, "running"), ("Testes (3.11)", 1, "success"), ("Imagem", 2, "pending"), ("Publicar", 3, "pending")]
    assert d["jobs"][3]["needs"] == ["lint", "test"] and d["jobs"][3]["id"] == "" and d["jobs"][1]["needs"] == ["lint"]


def test_finished_run_has_no_pending_jobs_and_groups_reusable_workflow(panel, gh):
    gh.workflow, gh.runs = WORKFLOW, [run(10, "completed", "failure")]
    gh.jobs["10"] = [job(1, "lint"), job(4, "Imagem / construir", concl="failure")]
    d = panel.ci_run(gh.app_id, "10")
    assert [(j["name"], j["col"]) for j in d["jobs"]] == [("lint", 0), ("Imagem / construir", 1)] and d["columns"] == ["Etapa 1", "Etapa 2"]


@pytest.mark.parametrize("text", ["", "jobs: [", "jobs:\n  a: 1\n", "jobs:\n  a: !x {}\n"])
def test_without_a_readable_workflow_the_order_is_not_invented(panel, gh, text):
    gh.workflow, gh.runs = text, [run(10)]
    gh.jobs["10"] = [job(1, "lint"), job(2, "test")]
    d = panel.ci_run(gh.app_id, "10")
    assert not d["order_known"] and {j["col"] for j in d["jobs"]} == {0} and len(d["jobs"]) == 2


def test_circular_needs_do_not_hang():
    spec = ciflow.workflow_jobs("jobs:\n  a:\n    needs: b\n  b:\n    needs: a\n")
    assert ciflow.arrange_github([], spec, False)["jobs"]


def test_old_commit_is_searched_by_itself(panel, gh):
    gh.runs, gh.old = [run(1, sha="1" * 40)], [run(77, sha="7" * 40)]
    assert [x["id"] for x in panel.ci_runs(gh.app_id, "7" * 40)["runs"]] == ["77"]


def test_job_log_is_clean_and_without_secrets(panel, gh):
    gh.logs["5"] = (200, "\ufeff2026-12-25T15:51:46.0710528Z ##[group]Instalar\n2026-12-25T15:51:46.1Z ok " + GH_TOKEN + "\n2026-12-25T15:51:46.2Z ##[endgroup]\n2026-12-25T15:51:47Z ##[error]quebrou", {})
    r = panel.ci_job_log(gh.app_id, "5")
    assert r["available"] and r["log"].startswith("▸ Instalar\nok ") and r["log"].endswith("\n✘ quebrou") and GH_TOKEN not in r["log"]
    r = panel.ci_job_log(gh.app_id, "6")
    assert not r["available"] and "termina" in r["reason"]
    for bad in ["../1", "", "a", "1?x"]:
        with pytest.raises(PanelError):
            panel.ci_job_log(gh.app_id, bad)


def test_token_does_not_follow_the_redirect_to_another_server():
    """O log do GitHub vem de outro endereço; o token não pode ir junto."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization"), self.headers.get("PRIVATE-TOKEN")))
            hop = {"/a": f"http://127.0.0.1:{one.server_port}/b", "/b": f"http://127.0.0.1:{two.server_port}/c"}.get(self.path)
            self.send_response(302 if hop else 200)
            if hop:
                self.send_header("Location", hop)
            self.end_headers()
            self.wfile.write(b"" if hop else b"log")

        def log_message(self, *a):
            pass
    one, two = (http.server.ThreadingHTTPServer(("127.0.0.1", 0), H) for _ in range(2))
    for s in (one, two):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        st, text, _ = github.urllib_transport("GET", f"http://127.0.0.1:{one.server_port}/a", {"Authorization": "Bearer x", "PRIVATE-TOKEN": "y"}, None)
    finally:
        one.shutdown()
        two.shutdown()
    assert (st, text) == (200, "log") and seen == [("/a", "Bearer x", "y"), ("/b", "Bearer x", "y"), ("/c", None, None)]


def test_run_id_is_validated_and_scoped_to_the_apps_repo(panel, gh):
    for bad in ["../../user", "1;2", "", "abc", "1" * 30]:
        with pytest.raises(PanelError):
            panel.ci_run(gh.app_id, bad)
    with pytest.raises(PanelError) as e:
        panel.ci_run(gh.app_id, "999")
    assert e.value.status == 404
    assert all("/repos/acme/loja/" in c for c in gh.calls)


def test_provider_error_is_friendly(panel, gh):
    for status, said in ((403, "não tem permissão"), (401, "recusou o token"), (404, "não achou este repositório"), (429, "limite de consultas"), (503, "fora do ar"), (0, "se conectar"), (418, "resposta 418")):
        gh.status = status                                   # cada motivo tem a sua frase, e a falha não fica guardada
        r = panel.ci_runs(gh.app_id)
        assert not r["available"] and said in r["reason"] and r["provider"] == "github", status
    gh.status = 200
    assert panel.ci_runs(gh.app_id)["available"]


def test_rate_limit_that_comes_as_403_is_not_blamed_on_the_token(panel, gh):
    panel.github_transport = lambda *a, **k: (403, json.dumps({"message": "API rate limit exceeded"}), {"X-RateLimit-Remaining": "0"})
    assert "limite de consultas" in panel.ci_runs(gh.app_id)["reason"]


def test_refused_token_points_to_where_it_is_saved(panel, admin, gh):
    gh.status = 401
    assert "Integrações, GitHub e GitLab" in panel.ci_runs(gh.app_id)["reason"]
    panel.github_configure(admin, {"token": ""})
    panel.update_app(admin, gh.app_id, {"git_token": GH_TOKEN})
    assert "aba Configurar desta aplicação" in panel.ci_runs(gh.app_id)["reason"]


@pytest.mark.parametrize("url,said", [("https://git.empresa.com/time/loja.git", "não conhece o servidor git.empresa.com"), ("git@git.empresa.com:time/loja.git", "não conhece o servidor git.empresa.com"),
                                      ("https://gitlab.empresa.com/time/loja.git", "gitlab.empresa.com ainda não está cadastrado")])
def test_unknown_gitlab_server_says_how_to_register_it(panel, admin, repo, url, said):
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url=? WHERE id=?", (url, app))
    r = panel.ci_runs(app)
    assert not r["available"] and said in r["reason"] and "Integrações, GitHub e GitLab" in r["reason"] and "nem do GitLab" not in r["reason"]


def test_duration_counts_only_the_time_with_a_job_running():
    from panel.ciview import worked

    def job(a, b, status="success"):
        return {"status": status, "started_at": a, "finished_at": b}
    assert worked([job(100, 140), job(140, 170), job(140, 180), job(670_000, 670_034)]) == 114        # dias de espera até o job manual não contam
    assert worked([job(100, 140), job(150, None, "running")]) is None and worked([job(None, None, "skipped")]) is None


def test_without_token_or_non_git_repo_explains_instead_of_failing(panel, admin, repo):
    app = new_app(panel, admin, repo)                       # repositório local, não é GitHub/GitLab
    r = panel.ci_runs(app)
    assert not r["available"] and "GitHub nem do GitLab" in r["reason"]
    panel.db.x("UPDATE apps SET repo_url='https://github.com/acme/loja.git' WHERE id=?", (app,))
    assert "token" in panel.ci_runs(app)["reason"].lower()
    with pytest.raises(PanelError):
        panel.ci_run(app, "1")


def test_failure_notifies_once_and_never_for_the_past(panel, gh):
    app = panel.get_app(gh.app_id)
    gh.runs = [run(20, "completed", "failure")]
    panel.github_refresh(app)                                # primeira leitura: só registra o marco
    assert not panel.db.q("SELECT 1 FROM inbox WHERE event='ci.failed'")
    gh.runs = [run(21, "completed", "failure"), run(20, "completed", "failure")]
    panel.github_refresh(app)
    panel.github_refresh(app)                                # mesma execução: não repete
    rows = panel.db.q("SELECT * FROM inbox WHERE event='ci.failed'")
    assert len(rows) == 1 and rows[0]["link"] == f"#/apps/{gh.app_id}" and rows[0]["count"] == 1
    gh.runs = [run(22, "completed", "success"), run(21, "completed", "failure")]
    panel.github_refresh(app)
    assert len(panel.db.q("SELECT 1 FROM inbox WHERE event='ci.failed'")) == 1


# ------------------------------------------------------------------ GitLab
def test_gitlab_pipelines_and_jobs(panel, admin, repo):
    calls = []

    def tr(method, url, headers, body, timeout=15):
        calls.append(url)
        assert headers["PRIVATE-TOKEN"] and GL_TOKEN not in url
        if url.endswith("/api/graphql"):
            assert method == "POST" and json.loads(body)["variables"] == {"path": "acme/loja", "id": "gid://gitlab/Ci::Pipeline/7"} and b"mutation" not in body
            return 200, json.dumps({"data": {"project": {"pipeline": {"stages": {"nodes": [{"name": "build"}, {"name": "test"}, {"name": "deploy"}]},
                                                                      "jobs": {"nodes": [{"name": "rspec", "needs": {"nodes": [{"name": "compilar"}]}}, {"name": "optional", "needs": {"nodes": []}}]}}}}}), {}
        path = url.split("/api/v4", 1)[1]
        if "/pipelines?" in path:
            return 200, json.dumps([{"id": 7, "iid": 3, "status": "failed", "source": "push", "ref": "main", "sha": "c" * 40, "web_url": "https://gitlab.com/acme/loja/-/pipelines/7",
                                     "created_at": iso(1000), "updated_at": iso(1120)},
                                    {"id": 8, "iid": 4, "status": "success", "source": "external", "ref": "main", "sha": "d" * 40, "web_url": "https://gitlab.com/x", "created_at": iso(1), "updated_at": iso(2)}]), {}
        if path.endswith("/pipelines/7/jobs?per_page=100"):
            return 200, json.dumps([{"name": "rspec", "stage": "test", "status": "failed", "duration": 41.2, "web_url": "https://gitlab.com/acme/loja/-/jobs/9", "allow_failure": False, "failure_reason": "script_failure", "id": 9},
                                    {"name": "optional", "stage": "test", "status": "failed", "allow_failure": True, "web_url": "https://gitlab.com/acme/loja/-/jobs/10", "id": 10},
                                    {"name": "compilar", "stage": "build", "status": "success", "id": 30}, {"name": "publicar", "stage": "deploy", "status": "created", "id": 12}]), {}
        if path.endswith("/jobs/9/trace"):
            return 200, "section_start:1:a\r\x1b[0K\x1b[32m$ rspec\x1b[0m\nerro " + GL_TOKEN, {}
        return 404, "{}", {}
    panel.github_transport = tr
    panel.github_configure(admin, {"gitlab_token": GL_TOKEN})
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://gitlab.com/acme/loja.git', branch='main' WHERE id=?", (app,))
    r = panel.ci_runs(app)
    assert r["provider"] == "gitlab" and [x["id"] for x in r["runs"]] == ["7"]          # o status externo do próprio painel não conta
    assert r["runs"][0]["status"] == "failed" and r["runs"][0]["duration_s"] is None
    d = panel.ci_run(app, "7")
    assert d["failed_job"] == "rspec" and "script_failure" in d["summary"] and d["jobs"][2]["allow_failure"]
    # colunas na ordem dos estágios (e não do número do job, que muda quando ele é refeito); job que ainda não começou não é falha
    assert d["columns"] == ["build", "test", "deploy"] and [(j["name"], j["col"], j["status"]) for j in d["jobs"]] == [
        ("compilar", 0, "success"), ("rspec", 1, "failed"), ("optional", 1, "failed"), ("publicar", 2, "queued")]
    assert d["jobs"][1]["needs"] == ["compilar"]
    log = panel.ci_job_log(app, "9")
    assert log["available"] and log["log"].startswith("$ rspec\nerro") and GL_TOKEN not in log["log"] and "\x1b" not in log["log"]
