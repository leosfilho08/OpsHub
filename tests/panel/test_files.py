"""Ver, baixar e enviar arquivos das pastas guardadas pela tela."""
import os
import tarfile
import time
import urllib.error
import urllib.request

import pytest
from helpers import ADMIN_PW, catalog_service, deploy, new_app
from test_clientaccess import http  # noqa: F401

from panel.errors import PanelError
from panel.files import clean_path


def test_a_path_cannot_leave_the_folder():
    assert clean_path("/a//b/./c/") == "a/b/c" and clean_path("") == "" and clean_path("..a/b..") == "..a/b.."
    assert all(clean_path(x) is None for x in ("..", "a/../../etc", "a\nb", "a\0b"))


def test_catalog_app_files(panel, admin, disk, tmp_path):
    sid, at = catalog_service(panel, disk, dsts=("/config",))
    (at["/config"] / "sub").mkdir()
    (at["/config"] / "a.conf").write_text("porta=1")
    (at["/config"] / "foto.bin").write_bytes(b"\0\1\2")
    root = panel.files_roots(admin, "service", sid)["roots"][0]
    assert root["label"] == "/config"
    ask = (admin, "service", sid, root["id"])
    assert [(x["name"], x["dir"]) for x in panel.files_list(*ask, "")["items"]] == [("sub", True), ("a.conf", False), ("foto.bin", False)]
    assert panel.files_text(*ask, "a.conf")["text"] == "porta=1"
    for path, why in (("foto.bin", "não é um texto"), ("sub", "ver arquivos de texto"), ("nada", "não existe mais"), ("../x", "inválido")):
        with pytest.raises(PanelError, match=why):
            panel.files_text(*ask, path)
    sent = tmp_path / "novo"
    sent.write_text("porta=2")
    panel.files_upload(*ask, "sub", "b.conf", str(sent))
    with pytest.raises(PanelError, match="já existe um arquivo") as e:
        panel.files_upload(*ask, "", "a.conf", str(sent))
    assert e.value.extra["exists"]
    panel.files_upload(*ask, "", "a.conf", str(sent), True)
    assert (at["/config"] / "a.conf").read_text() == "porta=2" == (at["/config"] / "sub/b.conf").read_text()
    for bad in ("", "..", "x/y", "a\nb", "é" * 101):
        with pytest.raises(PanelError, match="nome"):
            panel.files_upload(*ask, "", bad, str(sent))
    path, name = panel.files_download(*ask, "")
    assert name == "config.tar.gz" and "./sub/b.conf" in tarfile.open(path).getnames()
    actions = [r["action"] for r in panel.db.q("SELECT action FROM audit WHERE action LIKE 'arquivos.%' ORDER BY id")]
    assert actions == ["arquivos.abertos", "arquivos.visto", "arquivos.enviado", "arquivos.enviado", "arquivos.baixado"]
    for call in (panel.files_roots, panel.files_list, panel.files_text, panel.files_download):
        with pytest.raises(PanelError):
            call({"username": "dev", "role": "dev"}, "service", sid, *([] if call == panel.files_roots else [root["id"], ""]))


def test_application_volumes(panel, admin, engine, repo):
    app = new_app(panel, admin, repo)
    panel.set_volumes(admin, app, [{"name": "dados", "path": "/app/uploads"}])
    assert panel.files_roots(admin, "app", app)["roots"] == []       # ainda não publicada
    deploy(panel, app)
    engine.volumes.setdefault(panel.volumes(app)[0]["volume"], "oi")
    root = panel.files_roots(admin, "app", app)["roots"][0]
    assert (root["id"], root["label"], root["where"]) == ("0-dados", "/app/uploads", "")
    with pytest.raises(PanelError, match="pasta não encontrada"):
        panel.files_list(admin, "app", app, "0-outra", "")


def test_download_and_upload_over_http_leave_nothing_behind(http, panel, admin, disk):  # noqa: F811
    sid, at = catalog_service(panel, disk, dsts=("/config",))
    (at["/config"] / "relatório.txt").write_text("olá")
    t = panel.login("admin", ADMIN_PW)[0]
    head = {"Authorization": f"Bearer {t}"}
    r = urllib.request.urlopen(urllib.request.Request(f"{http}/api/files/service/{sid}/download?root=0&path=relat%C3%B3rio.txt", headers=head))
    assert r.read().decode() == "olá" and "attachment" in r.headers["Content-Disposition"] and r.headers["Content-Type"] == "application/octet-stream"
    up = urllib.request.Request(f"{http}/api/files/service/{sid}/upload?root=0&name=x.txt", data=b"novo", headers={**head, "Content-Type": "application/octet-stream"}, method="POST")
    urllib.request.urlopen(up).read()
    assert (at["/config"] / "x.txt").read_text() == "novo"
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(up)
    assert e.value.code == 409
    time.sleep(0.2)
    assert not [f for f in os.listdir(panel.cfg.data_dir) if f.startswith(("envio-", "baixar-"))]
    old = panel.cfg.data_dir / "envio-velho"
    old.write_text("x")
    os.utime(old, (1, 1))
    panel._leftovers()
    assert not old.exists()
