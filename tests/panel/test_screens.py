"""Explicação na primeira visita a cada tela: o que já foi visto fica na conta de cada pessoa, e toda tela do menu tem um texto."""
import re
from pathlib import Path

import pytest

from panel.service import PanelError

UI = Path(__file__).resolve().parents[2] / "ui" / "src"


def test_each_person_keeps_what_they_have_seen(panel, admin):
    panel.create_user(admin, "nova", "Senha-Nova-12345", "viewer")
    other = panel.db.one("SELECT * FROM users WHERE username='nova'")
    assert panel.my_screens(admin) == []
    panel.set_my_screens(admin, {"seen": "apps"})
    assert panel.set_my_screens(admin, {"seen": "apps"}) == {"screens": ["apps"]}          # repetir não duplica
    assert panel.my_screens(other) == []
    assert panel.set_my_screens(admin, {"all": True}) == {"screens": ["*", "apps"]}
    assert panel.set_my_screens(admin, {"reset": True}) == {"screens": []}


@pytest.mark.parametrize("name", ["", None, "*", "Apps", "a b", "x" * 31, "../x"])
def test_only_a_screen_name_is_kept(panel, admin, name):
    with pytest.raises(PanelError):
        panel.set_my_screens(admin, {"seen": name})


def test_the_list_has_a_limit(panel, admin):
    for n in range(90):
        panel.set_my_screens(admin, {"seen": f"tela-{n}"})
    assert len(panel.my_screens(admin)) == 80


def test_every_screen_in_the_menu_has_an_explanation():
    menu = re.findall(r"^  \['#/([a-z]*)', '", (UI / "core" / "layout.ts").read_text(), re.M)
    texts = re.findall(r"^  (?:'')?([a-z]*): \[", (UI / "views" / "intro.ts").read_text(), re.M)
    assert len(menu) > 25 and set(menu) | {"app"} == set(texts)
