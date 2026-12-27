"""Imagens base sem esbarrar no limite do Docker Hub: cópia local, espelho, login configurável, novas tentativas e mensagem clara."""
import pytest

from helpers import deploy, new_app
from panel import baseimages, diagnose
from panel.service import PanelError


def stages(d):
    return {s["name"]: s["status"] for s in d["stages"]}


def log_of(d, name):
    return next(s["log"] for s in d["stages"] if s["name"] == name)


def base_pulls(engine):
    return [r for r in engine.shared.get("pull_attempts", []) if "node" in r]


def test_rate_limit_without_mirror_fails_with_clear_message(panel, admin, repo, engine):
    engine.shared["hub_rate_limited"] = True
    panel.dockerhub_set(admin, {"mirror_enabled": False})
    d = deploy(panel, new_app(panel, admin, repo))
    assert stages(d)["preflight"] == "failed" and stages(d)["build"] == "skipped"
    log = log_of(d, "preflight")
    assert "limite de downloads" in log and "Integrações, Docker Hub e registries" in log
    assert len(base_pulls(engine)) == 1                     # limite não se resolve tentando de novo no próprio Docker Hub
    assert d["diagnosis"]["matched"] == "dockerhub_rate" and not d["diagnosis"]["transient"]


def test_rate_limit_falls_back_to_mirror_and_keeps_dockerfile_name(panel, admin, repo, engine):
    engine.shared["hub_rate_limited"] = True
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success", d["note"]
    assert ("tag", "mirror.gcr.io/library/node:22-alpine", "node:22-alpine") in engine.history
    assert "espelho mirror.gcr.io" in log_of(d, "preflight")


def test_second_deploy_reuses_local_copy(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    assert deploy(panel, aid)["status"] == "success"
    n = len(base_pulls(engine))
    engine.shared["hub_rate_limited"] = True             # mesmo com o Docker Hub no limite
    repo.commit("outra")
    d = deploy(panel, aid)
    assert d["status"] == "success" and len(base_pulls(engine)) == n
    assert "cópia local reaproveitada" in log_of(d, "preflight")


def test_policy_always_uses_local_copy_when_hub_refuses(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.dockerhub_set(admin, {"policy": "always", "mirror_enabled": False})
    engine.shared["hub_rate_limited"] = True
    engine.images.pop("node:22-alpine", None)
    engine.images["node:22-alpine"] = {"id": "sha256:x", "broken": False, "wrong_version": False, "sha": None, "broken_on": []}
    repo.commit("de novo")
    d = deploy(panel, aid)
    assert d["status"] == "success"
    assert "usando a cópia local" in log_of(d, "preflight")


def test_transient_errors_are_retried(panel, admin, repo, engine, monkeypatch):
    monkeypatch.setattr(baseimages.time, "sleep", lambda s: None)
    engine.shared["flaky_pulls"] = {"node:22-alpine": 2}
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success", d["note"]
    assert len(base_pulls(engine)) == 3 and "3ª tentativa" in log_of(d, "preflight")


def test_dockerhub_login_is_configurable_and_used(panel, admin, repo, engine):
    engine.shared["hub_rate_limited"] = True
    engine.shared["hub_login_lifts_limit"] = True
    info = panel.dockerhub_set(admin, {"username": "equipe", "token": "dckr_pat_abc", "mirror_enabled": False})
    assert info["login"]["username"] == "equipe" and "token" not in str(info)
    assert panel.db.one("SELECT secret FROM registries WHERE host='docker.io'")["secret"] == "dckr_pat_abc"   # cifrado em disco, aberto só aqui
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success", d["note"]
    assert any(h[0] == "login" and h[1] == "docker.io" for h in engine.history)
    assert panel.dockerhub_test(admin)["ok"]
    panel.dockerhub_set(admin, {"username": "outra"})            # sem token: mantém o token salvo
    row = panel.db.one("SELECT username, secret FROM registries WHERE host='docker.io'")
    assert row["username"] == "outra" and row["secret"] == "dckr_pat_abc"
    assert panel.dockerhub_logout(admin)["login"] is None


def test_dockerhub_settings_validation(panel, admin):
    with pytest.raises(PanelError):
        panel.dockerhub_set(admin, {"policy": "sempre"})
    with pytest.raises(PanelError):
        panel.dockerhub_set(admin, {"mirrors": "http://ok.io, rm -rf /"})
    with pytest.raises(PanelError):
        panel.dockerhub_set(admin, {"username": "x@y.com", "token": "t"})
    with pytest.raises(PanelError):
        panel.dockerhub_set(admin, {"username": "equipe", "token": "a\nb"})
    assert panel.dockerhub_set(admin, {"mirrors": "https://mirror.gcr.io/, public.ecr.aws/docker"})["mirrors"] == ["mirror.gcr.io", "public.ecr.aws/docker"]
    assert panel.dockerhub_info(admin)["policy"] == "local_first" and panel.dockerhub_info(admin)["mirror_enabled"]


def test_mirror_refs_only_for_docker_hub():
    assert baseimages.mirror_refs("python:3.13-slim", ["mirror.gcr.io"]) == [("mirror.gcr.io", "mirror.gcr.io/library/python:3.13-slim")]
    assert baseimages.mirror_refs("ghcr.io/org/app:1", ["mirror.gcr.io"]) == []
    msg = "toomanyrequests: You have reached your unauthenticated pull rate limit. Sign in for a higher limit: https://www.docker.com/increase-rate-limit"
    assert baseimages.rate_limited(msg)
    assert diagnose.analyze("preflight", "imagem base python:3.13-slim indisponível (linha 1 do Dockerfile): " + msg)["matched"] == "dockerhub_rate"
