"""Diagnóstico do ambiente e guia de primeiros passos."""
import pytest

from panel.service import PanelError


@pytest.fixture
def fake_tools(panel):
    present = {"git": "/usr/bin/git", "docker": "/usr/bin/docker"}
    panel.which_fn = lambda n: present.get(n)
    calls = []

    def run(cmd):
        calls.append(cmd)
        return 0, f"{cmd[0].split('/')[-1]} versão 1.2.3\nsegunda linha\n"
    panel.run_fn = run
    panel.dns_fn = lambda h: True
    return present, calls


def test_doctor_reports_missing_tools_with_fix_and_required_flag(panel, fake_tools):
    r = panel.doctor()
    by = {i["name"]: i for i in r["items"]}
    assert by["git"]["ok"] and "versão 1.2.3" in by["git"]["detail"] and "segunda" not in by["git"]["detail"]
    assert not by["ansible-playbook"]["ok"] and not by["ansible-playbook"]["required"] and "apt install" in by["ansible-playbook"]["fix"]
    assert by["docker"]["required"] and by["Pasta de dados com escrita e 2 GB livres"]["ok"] is not None
    assert r["optional_missing"] >= 5


def test_required_tool_missing_makes_doctor_not_ok(panel, fake_tools):
    present, _ = fake_tools
    del present["git"]
    r = panel.doctor()
    assert not r["ok"] and r["required_missing"] >= 1
    assert next(i for i in r["items"] if i["name"] == "git")["fix"] == "sudo apt install -y git"


def test_doctor_only_runs_version_commands_without_shell(panel, fake_tools):
    _, calls = fake_tools
    panel.doctor()
    assert calls and all(isinstance(c, list) and c[1] in ("--version", "version", "-V") for c in calls)


def test_doctor_failing_version_and_dns(panel, fake_tools):
    panel.run_fn = lambda cmd: (1, "")
    panel.dns_fn = lambda h: False
    by = {i["name"]: i for i in panel.doctor()["items"]}
    assert not by["git"]["ok"] and "reinstale" in by["git"]["fix"]
    assert not by["Resolve nomes na internet (github.com)"]["ok"]


def test_onboarding_is_computed_from_real_state(panel, admin, repo):
    o = panel.onboarding()
    steps = {s["key"]: s["done"] for s in o["steps"]}
    assert steps["app"] is False and steps["deploy"] is False and not o["complete"]
    panel.db.set_setting("public_url", "https://painel.exemplo.com.br")
    panel.db.set_setting("smtp_host", "smtp.exemplo.com.br")
    panel.db.set_setting("panel_last_backup", "123456")
    steps = {s["key"]: s["done"] for s in panel.onboarding()["steps"]}
    assert steps["url"] and steps["notify"] and steps["backup"] and not steps["app"]
    panel.db.x("UPDATE users SET totp_enabled=1 WHERE role='admin'")
    assert {s["key"]: s["done"] for s in panel.onboarding()["steps"]}["2fa"]


def test_onboarding_dismiss_is_admin_only_and_audited(panel, admin):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer", "")
    viewer = panel.db.one("SELECT * FROM users WHERE username='vera'")
    with pytest.raises(PanelError):
        panel.onboarding_dismiss(viewer)
    assert not panel.onboarding()["dismissed"]
    panel.onboarding_dismiss(admin)
    assert panel.onboarding()["dismissed"]
    assert panel.db.one("SELECT 1 FROM audit WHERE action='onboarding.ocultado'")
