"""O que as telas do relatório de UX/UI esperam do servidor."""
import re
import time
from pathlib import Path

import pytest
from helpers import new_app

from panel.service import PanelError

ROOT = Path(__file__).parents[2]


def refused(call, *args):
    with pytest.raises(PanelError) as e:
        call(*args)
    return e.value


def test_o_erro_diz_o_campo(panel, admin):
    e = refused(panel.create_app, admin, {"name": "loja", "repo_url": "loja sem endereço"})
    assert e.extra["field"] == "repo_url" and "PANEL_" not in str(e)              # variável do servidor não é assunto de quem preenche a tela
    assert refused(panel.registry_add, admin, {"name": "GHCR", "host": "sem espaço?", "username": "a", "password": "b"}).extra["field"] == "host"
    assert refused(panel.registry_add, admin, {"name": "GHCR", "host": "ghcr.io", "username": "", "password": "b"}).extra["field"] == "username"
    assert refused(panel.image_publish_set, admin, {"ref": "ghcr.io"}).extra["field"] == "ref"


def test_todo_item_pendente_diz_onde_se_resolve(panel):
    pending = [c for c in panel.readiness()["checks"] + panel.security_overview()["checks"] if not c["ok"]]
    assert pending and not [c["name"] for c in pending if not c.get("go") and not c.get("steps")]
    screens = set(re.findall(r"'(#/[a-z]*)'", (ROOT / "panel/static/js/core/layout.js").read_text()))
    assert not [c["go"] for c in pending if c.get("go") and "/".join(c["go"].split("/")[:2]) not in screens]


def test_backup_mostra_o_ultimo_de_cada_volume(panel, admin, repo):
    app = new_app(panel, admin, repo)
    row = lambda: next(a for a in panel.backup_overview()["apps"] if a["id"] == app)
    assert row()["last"] is None
    (panel.cfg.backups_dir / "v.tar.gz").parent.mkdir(parents=True, exist_ok=True)
    (panel.cfg.backups_dir / "v.tar.gz").write_bytes(b"x")
    now = time.time()
    panel.db.x("INSERT INTO backups(kind,ref_id,ref_name,file,size,sha256,status,trigger,created_at) VALUES('volume',?,?,?,1,'x','ok','manual',?)", (app, "loja", "v.tar.gz", now))
    assert row()["last"] == now
