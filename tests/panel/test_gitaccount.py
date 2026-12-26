"""Conta Git conectada uma vez: quem pode usar, para onde o token vai e a lista de repositórios."""
import json

import pytest

from panel.service import PanelError

URL = "https://github.com/ana/loja"
DEV, ORG = {"username": "d", "role": "dev", "client_id": None}, {"username": "o", "role": "dev", "client_id": 3, "org_admin": 1}


@pytest.fixture
def account(panel):
    panel.db.set_setting("github_token", "ghp_" + "a" * 36)
    calls = []

    def http(method, url, headers, body, timeout=15):
        calls.append(url)
        if "gitlab" in url:
            return 401, "{}", {}
        rows = [{"full_name": "ana/loja", "clone_url": URL + ".git", "private": True, "default_branch": "main", "pushed_at": "2026-12-01T00:00:00Z"}] if "page=1" in url or "page" not in url else []
        return 200, json.dumps(rows), {}
    panel.github_transport = http
    return calls


def test_only_who_may_use_the_account_gets_it(panel, admin, account):
    aid = panel.create_app(admin, {"name": "loja", "repo_url": URL})
    assert panel.clone_token(panel.get_app(aid)).startswith("ghp_")
    did = panel.create_app(DEV, {"name": "loja-dev", "repo_url": URL})
    assert panel.clone_token(panel.get_app(did)) == ""
    panel.git_account_share(admin, True)
    assert panel.clone_token(panel.get_app(did)) == ""              # liberar não muda o que já existia
    assert panel.may_use_account(DEV) and not panel.may_use_account(ORG)
    with pytest.raises(PanelError):
        panel.git_account_share(DEV, True)


def test_changing_the_repository_asks_again(panel, admin, account):
    aid = panel.create_app(admin, {"name": "loja", "repo_url": URL})
    panel.update_app(DEV, aid, {"branch": "dev"})
    assert panel.get_app(aid)["git_account"] == 1
    panel.update_app(DEV, aid, {"repo_url": "https://github.com/ana/segredo"})
    assert panel.get_app(aid)["git_account"] == 0


def test_token_goes_only_to_its_own_server_by_https(panel, account):
    assert panel.account_token(URL).startswith("ghp_")
    for url in ("http://github.com/ana/loja", "https://github.com.mal.example/ana/loja", "https://gitlab.com/ana/loja", "https://example.com/ana/loja", "git@github.com:ana/loja"):
        assert panel.account_token(url) == ""


def test_app_token_wins(panel, admin, account):
    aid = panel.create_app(admin, {"name": "loja", "repo_url": URL, "git_token": "proprio"})
    assert panel.clone_token(panel.get_app(aid)) == "proprio"


def test_repositories_of_the_account(panel, admin, account):
    aid = panel.create_app(admin, {"name": "loja", "repo_url": URL})
    r = panel.git_repos(admin)
    assert r["allowed"] and r["connected"] == ["GitHub"] and r["repos"][0]["name"] == "ana/loja" and r["repos"][0]["app"]["id"] == aid
    panel.db.set_setting("gitlab_token", "glpat-" + "b" * 20)
    r = panel.git_repos(admin)
    assert len(r["repos"]) == 1 and "recusado" in r["problems"][0]          # um provedor com problema não esconde o outro
    assert panel.git_repos(DEV) == {"allowed": False, "connected": [], "repos": [], "problems": []}
    assert "ghp_" not in json.dumps(r)
