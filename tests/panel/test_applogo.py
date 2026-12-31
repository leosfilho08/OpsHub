"""Imagem própria da aplicação: quem troca, quem vê e o que é recusado."""
import base64

import pytest

from helpers import new_app
from panel.applogo import APP_LOGO_MAX
from panel.service import PanelError

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40
sent = lambda raw: "data:image/png;base64," + base64.b64encode(raw).decode()       # noqa: E731


@pytest.fixture
def app(panel, admin, repo):
    return new_app(panel, admin, repo)


def face(panel, user, aid):
    return next(a for a in panel.apps_with_faces(user) if a["id"] == aid)["face"]


def test_the_chosen_image_replaces_the_icon_and_can_go_back(panel, admin, app):
    before = face(panel, admin, app)
    first = panel.app_logo_set(admin, app, sent(PNG))["logo"]
    assert face(panel, admin, app) == {**before, "logo": first, "own": True} == panel.app_with_face(admin, app)["face"]
    assert panel.app_logo(app) == (PNG, "image/png")
    assert panel.app_logo_set(admin, app, sent(PNG + b"y"))["logo"] != first          # endereço novo: o navegador não mostra a antiga
    panel.app_logo_clear(admin, app)
    assert face(panel, admin, app) == before and panel.app_logo(app) is None


@pytest.mark.parametrize("data", [sent(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>"), sent(b"GIF89a"), "isto não é base64", "", sent(PNG + b"x" * APP_LOGO_MAX)], ids=["svg", "gif", "texto", "vazio", "grande"])
def test_only_small_pictures_get_in(panel, admin, app, data):
    with pytest.raises(PanelError):
        panel.app_logo_set(admin, app, data)
    assert panel.app_logo(app) is None


def test_the_test_environment_uses_the_image_of_the_original(panel, admin, repo, app):
    copy = new_app(panel, admin, repo, name="demo-teste")
    panel.db.x("UPDATE apps SET preview_of=? WHERE id=?", (app, copy))
    logo = panel.app_logo_set(admin, app, sent(PNG))["logo"]
    assert face(panel, admin, copy)["logo"] == logo
    with pytest.raises(PanelError):
        panel.app_logo_set(admin, copy, sent(PNG))


def test_the_image_leaves_with_the_application(panel, admin, app):
    panel.app_logo_set(admin, app, sent(PNG))
    panel.delete_app(admin, app)
    assert panel.db.q("SELECT * FROM app_logos") == []


def test_who_only_looks_does_not_change_it(panel, admin, app):
    panel.create_user(admin, "olha", "Olha-Senha-12345", "viewer")
    with pytest.raises(PanelError):
        panel.app_logo_set(panel.auth(panel.login("olha", "Olha-Senha-12345")[0]), app, sent(PNG))
