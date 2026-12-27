"""Avisos com início e fim na página de status."""
import time

import pytest

from helpers import new_app
from panel.errors import PanelError


@pytest.fixture
def org(panel, admin, repo):
    new_app(panel, admin, repo)
    c = panel.client_create(admin, {"name": "Loja Azul"})
    return c, c["status_path"].split("/status/")[1]


def test_o_aviso_aparece_com_o_periodo_e_sai_sozinho(panel, admin, org):
    c, key = org
    now = time.time()
    nid = panel.notice_save(admin, c["id"], {"title": "Manutenção <b>", "text": "Volta\nlogo", "starts_at": now + 3600, "ends_at": now + 7200})["id"]
    page = panel.public_status_html(key)
    assert "Manutenção &lt;b&gt;" in page and "Programado para" in page
    panel.notice_save(admin, c["id"], {"title": "Manutenção", "starts_at": now - 60, "ends_at": now + 7200}, nid)
    assert panel.public_status(key)["notices"][0]["when"].startswith("Desde")
    panel.db.x("UPDATE status_notices SET ends_at=? WHERE id=?", (now - 1, nid))
    assert panel.public_status(key)["notices"] == [] and len(panel.status_notices(admin, c["id"])) == 1


def test_o_aviso_de_uma_organizacao_nao_aparece_na_outra(panel, admin, org):
    c, key = org
    other = panel.client_create(admin, {"name": "Loja Verde"})
    other_key = other["status_path"].split("/status/")[1]
    end = time.time() + 3600
    nid = panel.notice_save(admin, c["id"], {"title": "Só da azul", "ends_at": end})["id"]
    panel.notice_save(admin, c["id"], {"title": "De todos", "ends_at": end, "everyone": True})
    assert [n["title"] for n in panel.public_status(other_key)["notices"]] == ["De todos"]
    assert len(panel.public_status(key)["notices"]) == 2
    with pytest.raises(PanelError):
        panel.notice_end(admin, other["id"], nid)
    assert "created_by" not in panel.public_status(key)["notices"][0]


def test_encerrar_e_campos_errados(panel, admin, org):
    c, key = org
    now = time.time()
    for body in ({"ends_at": now + 9}, {"title": "x", "ends_at": now - 5}, {"title": "x", "starts_at": now + 90, "ends_at": now + 50}):
        with pytest.raises(PanelError):
            panel.notice_save(admin, c["id"], body)
    live = panel.notice_save(admin, c["id"], {"title": "Agora", "ends_at": now + 900})["id"]
    future = panel.notice_save(admin, c["id"], {"title": "Depois", "starts_at": now + 500, "ends_at": now + 900})["id"]
    panel.notice_end(admin, c["id"], live)
    panel.notice_end(admin, c["id"], future)
    assert panel.public_status(key)["notices"] == []
    assert [n["title"] for n in panel.status_notices(admin, c["id"])] == ["Agora"]
