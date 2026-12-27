"""Detalhes do protocolo HTTP da API que a interface depende."""
import urllib.parse

from helpers import ADMIN_PW, deploy, new_app
from test_session_cookie import call, srv  # noqa: F401  (srv é uma fixture)


def login(base):
    return {"Authorization": "Bearer " + call(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})[1]["token"]}


def test_wrong_current_password_is_not_an_expired_session(srv):  # noqa: F811
    """A tela só volta para o login quando a sessão acabou; errar a senha atual não pode derrubar ninguém."""
    s, r, _ = call(srv, "/api/me/password", "POST", {"old": "errada", "new": "Nova-Senha-12345"}, login(srv))
    assert s in (400, 401, 403) and "session_expired" not in r
    s, r, _ = call(srv, "/api/me")
    assert s == 401 and r["session_expired"] is True


def test_search_with_accents_and_spaces(srv, panel, admin, repo):  # noqa: F811
    repo.commit("corrige cálculo do frete")
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    s, r, _ = call(srv, f"/api/apps/{aid}/history?q=" + urllib.parse.quote("cálculo do"), headers=login(srv))
    assert s == 200 and [c["subject"] for c in r["items"]] == ["corrige cálculo do frete"]
