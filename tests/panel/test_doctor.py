"""Diagnóstico do ambiente."""
import threading

import pytest

from panel import doctor


@pytest.fixture
def fake_tools(panel):
    present = {"git": "/usr/bin/git", "docker": "/usr/bin/docker"}
    panel.which_fn = lambda n: present.get(n)
    calls = []

    def run(cmd):
        calls.append(cmd)
        return 0, f"{cmd[0].split('/')[-1]} versão 1.2.3\nsegunda linha\n"
    panel.run_fn = run
    panel.resolves_fn = lambda h: True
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
    panel.resolves_fn = lambda h: False
    by = {i["name"]: i for i in panel.doctor()["items"]}
    assert not by["git"]["ok"] and "reinstale" in by["git"]["fix"]
    assert not by["Resolve nomes na internet (github.com)"]["ok"]


@pytest.fixture
def real_files(panel, tmp_path):
    """Programas de verdade no disco: a resposta guardada depende do arquivo."""
    calls = []
    for name in ("git", "semgrep"):
        (tmp_path / name).write_text("um")
    panel.which_fn = lambda n: str(tmp_path / n) if (tmp_path / n).exists() else None
    panel.run_fn = lambda cmd: calls.append(cmd[0].split("/")[-1]) or (0, "versão 1.0.0")
    panel.resolves_fn = lambda h: True
    return tmp_path, calls


def test_opening_the_page_again_does_not_ask_the_versions_again(panel, real_files):
    folder, calls = real_files
    first = panel.doctor(fresh=False)
    assert sorted(calls) == ["git", "semgrep"]
    assert panel.doctor(fresh=False)["items"] == first["items"] and len(calls) == 2
    panel.doctor()                                          # Verificar de novo, terminal e instalação perguntam de verdade
    assert len(calls) == 4
    (folder / "semgrep").write_text("outra versão")         # atualizado por fora
    panel.doctor(fresh=False)
    assert calls[4:] == ["semgrep"]
    (folder / "semgrep").unlink()
    assert not next(i for i in panel.doctor(fresh=False)["items"] if i["name"] == "semgrep")["ok"] and len(calls) == 5


def test_a_tool_that_failed_is_asked_every_time(panel, real_files):
    _, calls = real_files
    panel.run_fn = lambda cmd: calls.append(cmd[0]) or (1, "quebrou")
    for _ in range(2):
        assert not next(i for i in panel.doctor(fresh=False)["items"] if i["name"] == "git")["ok"]
    assert len(calls) == 4


def test_tools_answer_together(panel, real_files):
    together = threading.Barrier(2, timeout=10)              # só passa se as duas estiverem abertas ao mesmo tempo
    panel.run_fn = lambda cmd: together.wait() is not None and (0, "versão 1.0.0")
    assert next(i for i in panel.doctor()["items"] if i["name"] == "semgrep")["ok"]


def test_the_snap_command_is_never_remembered(tmp_path):
    (tmp_path / "snap").write_text("x")
    (tmp_path / "tofu").symlink_to(tmp_path / "snap")
    assert doctor._mark(str(tmp_path / "tofu")) == "" and doctor._mark(str(tmp_path / "nada")) == "" and doctor._mark(str(tmp_path / "snap")) == ""


def test_versions_are_ready_before_the_first_visit(panel, real_files):
    _, calls = real_files
    panel.tools_tick()
    panel.tools_tick()
    assert len(calls) == 2
    panel.doctor(fresh=False)
    assert len(calls) == 2
