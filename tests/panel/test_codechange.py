"""Pull requests que o painel propõe: dependências atualizadas e a correção escrita pela IA."""
import json
import re

import pytest

from helpers import Repo, wait_until
from panel import aifix, codechange, depfix
from panel.codechange import ChangeError
from panel.service import PanelError

URL = "https://github.com/ana/loja"
DEV = {"username": "d", "role": "dev", "client_id": None}


class FakeGitHub:
    """O bastante da API do GitHub: refs, árvores, commits e pull requests, guardados na memória."""
    def __init__(self, base_sha):
        self.refs, self.trees, self.pulls, self.calls, self.deny, self.n = {"main": base_sha}, {}, [], [], False, 0

    def __call__(self, method, url, headers, body, timeout=15):
        path, d = url.split("api.github.com", 1)[1], json.loads(body or b"{}")
        self.calls.append((method, path))
        if self.deny and method != "GET":
            return 403, '{"message":"Resource not accessible"}', {}
        out = self.answer(method, path, d)
        return (404, '{"message":"Not Found"}', {}) if out is None else (200 if method == "GET" else 201, json.dumps(out), {})

    def answer(self, method, path, d):
        self.n += 1
        if m := re.search(r"/git/refs?/heads/(.+)$", path):
            if method == "PATCH":
                self.refs[m[1]] = d["sha"]
            return {"object": {"sha": self.refs[m[1]]}} if m[1] in self.refs else None
        if path.endswith("/git/refs"):
            self.refs[d["ref"].removeprefix("refs/heads/")] = d["sha"]
            return {}
        if "/git/commits/" in path:
            return {"tree": {"sha": "t0"}}
        if path.endswith("/git/trees"):
            self.trees[f"t{self.n}"] = {e["path"]: e for e in d["tree"]}
            return {"sha": f"t{self.n}"}
        if path.endswith("/git/commits"):
            self.trees[f"c{self.n}"] = self.trees[d["tree"]]
            return {"sha": f"c{self.n}"}
        if "/pulls" in path and method == "GET":
            head = re.search(r"head=ana%3A(.+)$", path)
            return [p for p in self.pulls if not head or p["head"].replace("/", "%2F") == head[1] or p["head"] == head[1]]
        if method == "PATCH":
            return self.pulls[-1] | d
        if path.endswith("/pulls"):
            self.pulls.append({"number": len(self.pulls) + 1, "html_url": f"{URL}/pull/{len(self.pulls) + 1}", **d})
            return self.pulls[-1]
        return {}

    def files(self, branch):
        return {p: e["content"] for p, e in self.trees[self.refs[branch]].items()}


VULNS = {"flask": ("GHSA-1", "2.2.5", "HIGH"), "jinja2": ("GHSA-2", "4.0.0", "LOW")}


def osv(method, url, body=None):
    if url.endswith("querybatch"):
        return {"results": [{"vulns": [{"id": VULNS[q["package"]["name"].lower()][0]}]} if q["package"]["name"].lower() in VULNS and q["version"] < VULNS[q["package"]["name"].lower()][1] else {} for q in body["queries"]]}
    name, (vid, fixed, sev) = next((k, v) for k, v in VULNS.items() if v[0] in url)
    return {"id": vid, "summary": "falha", "database_specific": {"severity": sev}, "affected": [{"package": {"name": name}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": fixed}]}]}]}


@pytest.fixture
def shop(panel, admin, tmp_path, monkeypatch):
    """Uma aplicação do GitHub cujo código, na verdade, vem de um repositório local."""
    repo = Repo(tmp_path / "origem")
    sha = repo.commit("deps", **{"requirements.txt": "# web\nFlask[async]==2.0.1 ; python_version > '3'  # fixo\njinja2==3.1.0\nrequests>=2\n"})
    panel.db.set_setting("github_token", "ghp_" + "a" * 36)
    aid = panel.create_app(admin, {"name": "loja", "repo_url": URL})
    for name in ("remote_head", "ensure_commit", "sync"):
        real = getattr(codechange.gitops, name)
        monkeypatch.setattr(codechange.gitops, name, lambda url, *a, real=real, **k: real(str(repo.path), *a, **k))
    gh = panel.github_transport = FakeGitHub(sha)
    monkeypatch.setattr(panel, "_osv_transport", osv)
    return {"id": aid, "repo": repo, "gh": gh}


def finished(panel, cid):
    wait_until(lambda: panel.db.one("SELECT status FROM code_changes WHERE id=?", (cid,))["status"] != "working", "o pull request")
    return next(c for c in panel.changes(panel.db.one("SELECT app_id FROM code_changes WHERE id=?", (cid,))["app_id"])["changes"] if c["id"] == cid)


# ------------------------------------------------------------------ escolher a versão
@pytest.mark.parametrize("now,fixes,want,whole", [
    ("1.2.0", [["1.2.5"]], "1.2.5", True),
    ("1.2.0", [["1.2.5"], ["1.10.0", "2.0.0"]], "1.10.0", True),
    ("1.2.0", [["1.2.5"], ["2.0.0"]], "1.2.5", False),
    ("1.2.0", [["2.0.0"]], None, False),
    ("1.2.0", [["1.3.0-rc1", "1.3.0"]], "1.3.0", True),
    ("1.2.0", [["1.3.0rc1"]], None, False),
    ("v1.2.0", [["1.2.1"]], "1.2.1", True),
    ("1.2.0", [[]], None, False),
])
def test_smallest_version_that_fixes_without_a_major_change(now, fixes, want, whole):
    assert depfix.next_safe(now, fixes) == (want, whole)


def test_requirements_keep_extras_markers_and_comments():
    text = "Flask[async]==2.0.1 ; python_version > '3'  # fixo\nflask-login==0.5\nFlask_Login==9\n"
    new = depfix.edit_requirements(text, [{"name": "flask", "before": "2.0.1", "after": "2.2.5"}, {"name": "Flask.Login", "before": "0.5", "after": "0.6"}])
    assert new == "Flask[async]==2.2.5 ; python_version > '3'  # fixo\nflask-login==0.6\nFlask_Login==9\n"


def test_tool_command_refuses_names_that_are_not_names():
    evil = {"name": "x; curl mal", "before": "1.0", "after": "1.1"}
    assert depfix.tool_command("cargo", [evil]) == "" and depfix.tool_command("go", [{"name": "a", "before": "1.0", "after": "1.1$(id)"}]) == ""
    good = {"name": "github.com/a/b", "before": "v1.0.0", "after": "1.1.0"}
    assert depfix.tool_command("go", [evil, good]).startswith("go get github.com/a/b@v1.1.0 && go mod tidy;")


# ------------------------------------------------------------------ pull request de dependências
def test_pull_request_with_updated_requirements(panel, admin, shop):
    c = finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert c["status"] == "open" and c["url"] == f"{URL}/pull/1", c
    files = shop["gh"].files("opsteira/dependencias-loja")
    assert files == {"requirements.txt": "# web\nFlask[async]==2.2.5 ; python_version > '3'  # fixo\njinja2==3.1.0\nrequests>=2\n"}
    pr = shop["gh"].pulls[0]
    assert pr["base"] == "main" and "`Flask`" in pr["body"] and "jinja2" in pr["body"].split("Ficaram de fora")[1]
    assert c["detail"]["left"][0]["major"] and shop["gh"].refs["main"] not in ("", pr["head"])
    again = finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert again["status"] == "open" and len(shop["gh"].pulls) == 1             # atualiza o que já está aberto


def test_branch_touched_by_someone_is_left_alone(panel, admin, shop):
    finished(panel, panel.deps_start(admin, shop["id"])["id"])
    shop["gh"].refs["opsteira/dependencias-loja"] = "commit-da-ana"
    finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert shop["gh"].refs["opsteira/dependencias-loja"] == "commit-da-ana" and len(shop["gh"].pulls) == 2


def test_token_without_write_permission_is_explained(panel, admin, shop):
    shop["gh"].deny = True
    c = finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert c["status"] == "failed" and "escrita em Contents" in c["detail"]["note"]


def test_nothing_to_update(panel, admin, shop, monkeypatch):
    monkeypatch.setattr(panel, "_osv_transport", lambda m, u, b=None: {"results": []})
    c = finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert c["status"] == "nothing" and not shop["gh"].pulls


def test_lockfile_comes_from_the_tool(panel, admin, shop, engine, monkeypatch):
    lock = {"lockfileVersion": 3, "packages": {"": {}, "node_modules/flask": {"version": "2.0.1"}}}
    shop["gh"].refs["main"] = shop["repo"].commit("npm", **{"requirements.txt": None, "package.json": "{}", "package-lock.json": json.dumps(lock)})
    seen = {}

    def run(name, image, command, env, code=(), **k):
        seen.update(image=image, command=command, env=env)
        lock["packages"]["node_modules/flask"]["version"] = "2.3.0"
        return 0, "", {"package-lock.json.xml": json.dumps(lock).encode(), "package.json.xml": b"{}"}
    monkeypatch.setattr(engine, "run_isolated", run)
    c = finished(panel, panel.deps_start(admin, shop["id"])["id"])
    assert "--ignore-scripts" in seen["command"] and seen["env"] == {} and c["detail"]["changed"][0]["after"] == "2.3.0"
    assert list(shop["gh"].files("opsteira/dependencias-loja")) == ["package-lock.json"]            # o package.json não mudou


def test_who_may_ask_and_the_weekly_check(panel, admin, shop):
    did = panel.create_app(DEV, {"name": "outra", "repo_url": URL})
    with pytest.raises(PanelError, match="token"):
        panel.deps_start(DEV, did)                                   # sem a conta liberada, o token da plataforma não escreve por ele
    with pytest.raises(PanelError):
        panel.deps_auto({**DEV, "role": "viewer"}, shop["id"], True)
    panel.deps_tick()
    assert not panel.db.one("SELECT 1 FROM code_changes")
    panel.deps_auto(admin, shop["id"], True)
    panel.deps_tick()
    row = panel.db.one("SELECT id,created_by FROM code_changes")
    assert row["created_by"] == "sistema" and finished(panel, row["id"])["status"] == "open"
    panel.deps_tick()
    assert panel.db.one("SELECT COUNT(*) n FROM code_changes")["n"] == 1


def test_repository_elsewhere_has_no_pull_request(panel, admin, repo):
    aid = panel.create_app(admin, {"name": "local", "repo_url": str(repo.path)})
    assert not panel.changes(aid)["supported"]
    with pytest.raises(PanelError, match="GitHub"):
        panel.deps_start(admin, aid)


def test_gitlab_speaks_the_same_language():
    from panel.gitlab import GitLab
    sent = []

    def http(method, url, headers, body, timeout=15):
        sent.append((method, url.split("/v4")[1], json.loads(body or b"{}")))
        if "/branches/" in url:
            return 404, "{}", {}
        return (200, "[]", {}) if method == "GET" else (201, json.dumps({"id": "abc", "iid": 7, "web_url": "https://gitlab.com/a/b/-/merge_requests/7"}), {})
    c = GitLab("t", "gitlab.com", http)
    assert codechange.branch_tip(c, "a", "b", "opsteira/x") == ""
    out = codechange.open_change(c, "a", "b", "main", "opsteira/x", {"a.txt": "1", "Dockerfile": "FROM x"}, "T", "corpo", new={"Dockerfile"})
    assert out == {"sha": "abc", "number": 7, "url": "https://gitlab.com/a/b/-/merge_requests/7"}
    assert [a["action"] for a in sent[1][2]["actions"]] == ["create", "update"] and sent[1][2]["start_branch"] == "main"


# ------------------------------------------------------------------ correção pela IA
@pytest.fixture
def broken(panel, admin, shop):
    repo = shop["repo"]
    sha = repo.commit("quebrou", **{"app.js": "const x = requir('fs')\n", "config.js": "const password = 'supersecreta99'\n", ".env": "A=1"})
    shop["gh"].refs["main"] = sha
    did = panel.db.x("INSERT INTO deployments(app_id,trigger,status,started_at,finished_at,created_by,commit_sha,diagnosis) VALUES(?,'manual','failed',1,2,'t',?,'{\"cause\":\"erro\"}')", (shop["id"], sha))
    panel.db.x("INSERT INTO stages(deployment_id,ord,name,status,log) VALUES(?,1,'test','failed',?)", (did, "Error at ./app.js:1\nsee config.js and .env\nTOKEN=ghp_" + "b" * 36))
    panel.ai_save(admin, "anthropic", {"key": "sk-ant-" + "x" * 40, "model": "m"})
    panel.ai_use(admin, {"provider": "anthropic"})
    asked = []

    def answer(system, prompt, max_tokens=700, config=None):
        asked.append(prompt)
        return "Aqui está:\n```json\n" + json.dumps(shop["answer"]) + "\n```"
    panel.ai_complete = answer
    shop["answer"] = {"title": "Corrigir o require", "explain": "Faltava uma letra, @ana.", "edits": [{"path": "app.js", "find": "requir(", "replace": "require("}]}
    return {**shop, "dep": did, "asked": asked, "shop": shop}


def test_ai_is_off_until_an_admin_turns_it_on(panel, admin, broken):
    assert not panel.ai_fix_ready(admin, panel.deployment_view(broken["dep"]))
    with pytest.raises(PanelError, match="desligada"):
        panel.ai_fix_start(admin, broken["dep"])
    with pytest.raises(PanelError):
        panel.ai_use(DEV, {"fix": True})
    panel.ai_use(admin, {"fix": True})
    d = panel.deployment_view(broken["dep"])
    assert panel.ai_fix_ready(admin, d) and not panel.ai_fix_ready({**DEV, "client_id": 1}, d) and not panel.ai_fix_ready({**DEV, "role": "viewer"}, d)


def test_ai_opens_a_pull_request_and_secrets_never_leave(panel, admin, broken):
    panel.ai_use(admin, {"fix": True})
    c = finished(panel, panel.ai_fix_start(admin, broken["dep"])["id"])
    assert c["status"] == "open" and c["deployment_id"] == broken["dep"], c
    branch = f"opsteira/correcao-loja-{broken['dep']}"
    assert broken["gh"].files(branch) == {"app.js": "const x = require('fs')\n"}
    sent = broken["asked"][0]
    assert "supersecreta99" not in sent and "bbbbbbbb" not in sent and "A=1" not in sent and 'caminho="app.js"' in sent and 'caminho="config.js"' not in sent
    assert "@ana" not in broken["gh"].pulls[0]["body"] and panel.db.one("SELECT COUNT(*) n FROM deployments")["n"] == 1          # nada foi publicado


@pytest.mark.parametrize("answer,why", [
    ({"edits": [{"path": ".github/workflows/ci.yml", "find": "a", "replace": "b"}]}, "não recebeu"),
    ({"edits": [{"path": "app.js", "find": "não existe", "replace": "b"}]}, "não bate"),
    ({"create": [{"path": "deploy.sh", "content": "x"}]}, "fora do combinado"),
    ({"create": [{"path": "Dockerfile", "content": "FROM x"}]}, "fora do combinado"),
    ({"edits": [{"path": "app.js", "find": "requir(", "replace": "'AKIA" + "ABCDEFGHIJKLMNOP'"}]}, "senha"),
    ({"edits": "tudo"}, "formato"),
])
def test_ai_answer_outside_the_rules_does_nothing(panel, admin, broken, answer, why):
    panel.ai_use(admin, {"fix": True})
    broken["shop"]["answer"] = answer
    c = finished(panel, panel.ai_fix_start(admin, broken["dep"])["id"])
    assert c["status"] == "failed" and why in c["detail"]["note"] and not broken["gh"].pulls


def test_ai_without_a_fix_only_explains(panel, admin, broken):
    panel.ai_use(admin, {"fix": True})
    broken["shop"]["answer"] = {"explain": "O servidor de e-mail está fora do ar.", "edits": []}
    c = finished(panel, panel.ai_fix_start(admin, broken["dep"])["id"])
    assert c["status"] == "nothing" and "e-mail" in c["detail"]["note"]


def test_answer_that_is_not_json():
    for text in ("não sei", "[1]", "{quebrado}"):
        with pytest.raises(ChangeError):
            aifix.read_answer(text)
    assert aifix.NEVER.search("web/.env.local") and aifix.NEVER.search(".github/workflows/a.yml") and not aifix.NEVER.search("src/app.js")
