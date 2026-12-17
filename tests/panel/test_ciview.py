"""CI da própria aplicação dentro do painel (GitHub Actions / GitLab CI): execuções, jobs, passo que falhou e aviso."""
import json
import time

import pytest

from helpers import new_app
from panel.service import PanelError

GH_TOKEN = "ghp_" + "a" * 36
GL_TOKEN = "glpat-" + "b" * 24


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class FakeGH:
    def __init__(self):
        self.runs, self.jobs, self.calls, self.status = [], {}, [], 200

    def __call__(self, method, url, headers, body, timeout=15):
        assert method == "GET"
        assert GH_TOKEN not in url
        self.calls.append(url)
        path = url.split("api.github.com", 1)[1]
        if "/actions/runs?" in path:
            return self.status, json.dumps({"workflow_runs": self.runs}), {}
        if "/actions/runs/" in path and "/jobs" in path:
            rid = path.split("/actions/runs/")[1].split("/")[0]
            return (200, json.dumps({"jobs": self.jobs[rid]}), {}) if rid in self.jobs else (404, "{}", {})
        return 404, "{}", {}


def run(i, status="completed", concl="success", sha="a" * 40, name="CI", t0=1_700_000_000):
    return {"id": i, "name": name, "status": status, "conclusion": concl, "head_sha": sha, "head_branch": "main", "event": "push", "display_title": "mensagem do commit",
            "run_started_at": iso(t0), "created_at": iso(t0), "updated_at": iso(t0 + 95), "run_attempt": 1, "html_url": f"https://github.com/acme/loja/actions/runs/{i}"}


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


def test_run_id_is_validated_and_scoped_to_the_apps_repo(panel, gh):
    for bad in ["../../user", "1;2", "", "abc", "1" * 30]:
        with pytest.raises(PanelError):
            panel.ci_run(gh.app_id, bad)
    with pytest.raises(PanelError) as e:
        panel.ci_run(gh.app_id, "999")
    assert e.value.status == 404
    assert all("/repos/acme/loja/" in c for c in gh.calls)


def test_provider_error_is_friendly(panel, gh):
    gh.status = 403
    r = panel.ci_runs(gh.app_id)
    assert not r["available"] and "permissão" in r["reason"]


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
        path = url.split("/api/v4", 1)[1]
        if "/pipelines?" in path:
            return 200, json.dumps([{"id": 7, "iid": 3, "status": "failed", "source": "push", "ref": "main", "sha": "c" * 40, "web_url": "https://gitlab.com/acme/loja/-/pipelines/7",
                                     "created_at": iso(1000), "updated_at": iso(1120)},
                                    {"id": 8, "iid": 4, "status": "success", "source": "external", "ref": "main", "sha": "d" * 40, "web_url": "https://gitlab.com/x", "created_at": iso(1), "updated_at": iso(2)}]), {}
        if path.endswith("/pipelines/7/jobs?per_page=100"):
            return 200, json.dumps([{"name": "rspec", "stage": "test", "status": "failed", "duration": 41.2, "web_url": "https://gitlab.com/acme/loja/-/jobs/9", "allow_failure": False, "failure_reason": "script_failure"},
                                    {"name": "optional", "stage": "test", "status": "failed", "allow_failure": True, "web_url": "https://gitlab.com/acme/loja/-/jobs/10"}]), {}
        return 404, "{}", {}
    panel.github_transport = tr
    panel.github_configure(admin, {"gitlab_token": GL_TOKEN})
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://gitlab.com/acme/loja.git', branch='main' WHERE id=?", (app,))
    r = panel.ci_runs(app)
    assert r["provider"] == "gitlab" and [x["id"] for x in r["runs"]] == ["7"]          # o status externo do próprio painel não conta
    assert r["runs"][0]["status"] == "failed" and r["runs"][0]["duration_s"] == 120
    d = panel.ci_run(app, "7")
    assert d["failed_job"] == "rspec" and "script_failure" in d["summary"] and d["jobs"][1]["allow_failure"]
