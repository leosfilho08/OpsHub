"""Publicação das versões num registry: estágio próprio, falha que não derruba o deploy e rollback buscando a imagem de volta."""
import pytest

from helpers import deploy, new_app


def stages(panel, dep):
    return {s["name"]: s for s in panel.db.q("SELECT * FROM stages WHERE deployment_id=?", (dep["id"],))}


@pytest.fixture
def ghcr(panel, admin):
    panel.image_publish_set(admin, {"ref": "https://GHCR.io/Terabits/"})
    panel.registry_add(admin, {"name": "ghcr", "host": "ghcr.io", "username": "u", "password": "tok"})


def test_off_by_default_and_address_is_validated(panel, admin, repo):
    d = deploy(panel, new_app(panel, admin, repo))
    assert "publish" not in stages(panel, d) and not d["published"]
    for bad in ("ghcr.io", "a b/c", "../x/y", "ghcr.io/x;rm"):
        with pytest.raises(Exception, match="inválido"):
            panel.image_publish_set(admin, {"ref": bad})
    with pytest.raises(Exception):
        panel.image_publish_set({"username": "d", "role": "dev"}, {"ref": "ghcr.io/x"})


def test_version_is_pushed_before_deploy(panel, admin, repo, engine, ghcr):
    d = deploy(panel, new_app(panel, admin, repo))
    st = stages(panel, d)
    assert st["security"]["ord"] < st["publish"]["ord"] < st["deploy"]["ord"] and st["publish"]["status"] == "success"
    assert d["published"] == 1 and list(engine.shared["registry"]) == ["ghcr.io/terabits/" + d["image"].removeprefix("tb/")]
    assert panel.image_publish_get() == {"ref": "ghcr.io/terabits", "login": True}


def test_registry_down_is_a_warning_not_a_failed_deploy(panel, admin, repo, engine, ghcr):
    engine.shared["push_fail"] = True
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success" and not d["published"] and stages(panel, d)["publish"]["status"] == "warning"


def test_rollback_brings_the_image_back_from_the_registry(panel, admin, repo, engine, ghcr, monkeypatch):
    aid = new_app(panel, admin, repo)
    d1, _ = deploy(panel, aid), deploy(panel, aid)
    engine.remove_image(d1["image"])

    def pull(ref, config=None):
        engine.images[ref] = dict(engine.shared["registry"][ref])
        return True, ""
    monkeypatch.setattr(engine, "pull", pull)
    assert panel.rollback_plan(aid, d1["id"])["safe"]
    did = panel.start_rollback(admin, aid, d1["id"])
    panel.wait_idle(aid) if hasattr(panel, "wait_idle") else [t.join(30) for t in panel.threads]
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "success"
    assert engine.image_exists(d1["image"])


def test_half_configured_tests_are_flagged(panel, admin, repo):
    aid = new_app(panel, admin, repo, test_command="npm test")
    st = stages(panel, deploy(panel, aid))["test"]
    assert st["status"] == "warning" and "NÃO rodaram" in st["log"]


# ------------------------------------------------------------------ servidores com versões diferentes do Docker
def test_same_image_with_another_id_is_accepted_and_changed_one_is_not(panel, admin, repo, engine):
    """O Docker novo e o antigo dão Ids diferentes à mesma imagem; o que vale é o conteúdo."""
    aid = new_app(panel, admin, repo)
    img = deploy(panel, aid)["image"]
    engine.images[img]["content"] = "camadas-1"

    class Remote:
        content = "camadas-1"

        def image_id(self, image): return "sha256:" + "9" * 64
        def image_fingerprint(self, image): return {"layers": [self.content]}
    r = Remote()
    assert panel.verify_artifact(aid, img, r)[0] == "ok"
    r.content = "outra coisa"
    assert panel.verify_artifact(aid, img, r)[0] == "tampered"
    r.content, engine.images[img]["id"] = "camadas-1", "sha256:" + "8" * 64       # a cópia daqui também mudou: não serve de referência
    assert panel.verify_artifact(aid, img, r)[0] == "tampered"


def test_address_shown_is_the_one_of_the_remote_server(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    port = panel.get_app(aid)["host_port"]
    assert panel.app_view(panel.get_app(aid))["url"] == f"http://127.0.0.1:{port}"
    sid = panel.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at) VALUES('vps','203.0.113.7','u',22,0)")
    panel.db.x("INSERT OR REPLACE INTO replicas(app_id,idx,server_id,host_port) VALUES(?,0,?,?)", (aid, sid, port))
    assert panel.app_view(panel.get_app(aid))["url"] == f"http://203.0.113.7:{port}"
    panel.db.x("UPDATE servers SET kind='kubernetes' WHERE id=?", (sid,))
    assert panel.app_view(panel.get_app(aid))["url"] == ""
