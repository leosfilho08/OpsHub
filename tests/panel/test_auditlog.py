"""Auditoria: busca, exportação e tempo de guarda (o padrão é nunca apagar)."""
import csv
import io
import json
import re
import time
from pathlib import Path

import pytest

from helpers import new_app

from panel.service import PanelError

DAY = 86400


def add(panel, days_ago, user="ana", action="app.criada", target="loja", detail="", ip="10.0.0.1"):
    return panel.db.x("INSERT INTO audit(ts,user,action,target,detail,ip) VALUES(?,?,?,?,?,?)", (time.time() - days_ago * DAY, user, action, target, detail, ip))


@pytest.fixture
def trail(panel, admin):
    panel.db.x("DELETE FROM audit")
    add(panel, 400, "ana", "login.ok")
    add(panel, 100, "bia", "app.criada", "loja")
    add(panel, 40, "bia", "app_x.outra", "100%")
    add(panel, 1, "ana", "app.removida", "blog", "motivo: teste")
    return panel


def actions(rows):
    return [r["action"] for r in rows]


def test_filtros_e_paginas(trail):
    log = trail.audit_log
    assert actions(log()) == ["app.removida", "app_x.outra", "app.criada", "login.ok"]
    assert actions(log({"user": "bia"})) == ["app_x.outra", "app.criada"]
    assert actions(log({"area": "app"})) == ["app.removida", "app.criada"]           # "app" não traz "app_x"
    assert actions(log({"q": "100%"})) == ["app_x.outra"] and actions(log({"q": "%"})) == ["app_x.outra"]     # % é texto, não coringa
    assert actions(log({"q": "TESTE"})) == ["app.removida"]
    assert actions(log({"since": str(time.time() - 50 * DAY), "until": str(time.time() - 10 * DAY)})) == ["app_x.outra"]
    first = log(limit=2)
    assert actions(log({"before": str(first[-1]["id"])})) == ["app.criada", "login.ok"]
    with pytest.raises(PanelError):
        log({"since": "ontem"})
    assert log({"user": "x' OR '1'='1"}) == []


def test_exporta_csv_que_o_excel_abre_e_sem_formula(trail, admin):
    add(trail, 0, "ana", "app.criada", "=HYPERLINK(1)", "linha 1\nlinha; 2")
    text, ctype = trail.audit_export(admin, "csv", {"area": "app", "tz": "-180"})
    assert ctype == "text/csv" and text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
    assert rows[0][0] == "quando (UTC-03:00)" and len(rows) == 4
    assert rows[1][3] == "'=HYPERLINK(1)" and rows[1][4] == "linha 1\nlinha; 2"
    assert rows[3][4] == ""                                                          # vazio continua vazio
    assert trail.audit_log()[0]["action"] == "auditoria.exportada"                   # exportar também fica registrado


def test_exporta_json_com_fuso(trail, admin):
    data = json.loads(trail.audit_export(admin, "json", {"q": "login", "tz": "-180"})[0])
    assert [d["action"] for d in data] == ["login.ok"] and data[0]["when"].endswith("-03:00")


def test_exportacao_recusa_o_que_nao_cabe_em_vez_de_cortar(trail, admin, monkeypatch):
    monkeypatch.setattr("panel.auditlog.EXPORT_MAX", 2)
    with pytest.raises(PanelError, match="período menor"):
        trail.audit_export(admin, "csv", {})
    for bad in (("xml", {}), ("csv", {"tz": "x"}), ("csv", {"tz": "999999"})):
        with pytest.raises(PanelError):
            trail.audit_export(admin, *bad)


def test_sem_escolher_prazo_nada_e_apagado(trail):
    assert trail.audit_retention() == 0 and trail.audit_cleanup(time.time() + 9999 * DAY) == 0
    trail._housekeeping(time.time())
    assert trail.audit_info()["total"] == 4


def test_prazo_pede_confirmacao_apaga_e_registra(trail, admin):
    assert trail.audit_retention_preview(90)["would_delete"] == 2
    with pytest.raises(PanelError, match="2 registro") as e:
        trail.set_audit_retention(admin, 90)
    assert e.value.status == 409 and trail.audit_retention() == 0 and trail.audit_info()["total"] == 4
    assert trail.set_audit_retention(admin, 90, True)["deleted"] == 2
    log = trail.audit_log()
    assert actions(log) == ["auditoria.limpeza", "auditoria.prazo", "app.removida", "app_x.outra"]
    assert "guardar tudo → 90 dias" in log[1]["detail"] and log[1]["user"] == "admin"
    add(trail, 91)
    trail._housekeeping(time.time())                                                 # depois disso, a limpeza é sozinha
    assert not trail.db.one("SELECT 1 FROM audit WHERE ts<?", (time.time() - 90 * DAY,))
    trail.set_audit_retention(admin, 0)
    assert trail.audit_retention() == 0


@pytest.mark.parametrize("days", [1, 29, 3651, -5, "x", None])
def test_prazo_invalido(trail, admin, days):
    with pytest.raises(PanelError):
        trail.set_audit_retention(admin, days, True)


def test_so_administrador(trail, admin):
    trail.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    dev = trail.auth(trail.login("dev1", "Dev-Senha-12345")[0])
    for call in (lambda: trail.audit_export(dev, "csv", {}), lambda: trail.set_audit_retention(dev, 0)):
        with pytest.raises(PanelError):
            call()


def test_a_tela_diz_o_nome_do_que_foi_gravado_so_com_numero(trail, admin, repo):
    app = new_app(trail, admin, repo)
    add(trail, 0, "ana", "env.alterada", str(app))
    add(trail, 0, "ana", "env.alterada", "9999")
    gone, named = trail.audit_page({"limit": "2"})
    name = trail.db.one("SELECT name FROM apps WHERE id=?", (app,))["name"]
    assert named["about"] == name and named["target"] == str(app) and "já removida" in gone["about"]
    assert [r["target"] for r in trail.audit_log({"q": name}) if r["action"] == "env.alterada"] == [str(app)]        # e se acha pelo nome


def test_busca_pelas_palavras_da_tela(trail):
    assert actions(trail.audit_log({"q": "entrou no painel", "codes": "login.ok"})) == ["login.ok"]
    assert actions(trail.audit_log({"q": "blog", "codes": ""})) == ["app.removida"]


def test_toda_acao_gravada_tem_nome_na_tela():
    root = Path(__file__).parents[2] / "panel"
    names = (root.parent / "ui/src/views/audit-names.ts").read_text()
    known = set(re.findall(r"^  '([\w.\-]+)':", names, re.M))
    used = set()
    for f in root.rglob("*.py"):
        for call in re.findall(r"\.audit\((.+)", f.read_text()):
            used |= set(re.findall(r"""(?<![\w{])["']([a-z0-9_]+(?:\.[a-z0-9_\-]+)+)["']""", call.split(", ", 1)[-1][:160]))
    areas = {"acao", "app", "login"} | {k.split(".")[0] for k in known}
    missing = {u for u in used if u.split(".")[0] in areas} - known - {"docker.io"}
    assert len(used) > 150 and not missing, f"sem nome em audit-names.ts: {sorted(missing)}"
