"""Programas instalados pelo snap dentro do serviço, que proíbe ganhar privilégios (NoNewPrivileges)."""
import os
import shutil
import subprocess

import pytest

from panel import snapbin
from panel.kube import KubeEngine

CLASSIC = "name: {p}\nversion: 1.2.3\nbase: core22\nconfinement: classic\napps:\n  outro:\n    command: outro\n  {a}:\n    command: {a}\n    aliases:\n      - {a}\ngrade: stable\n"
ERROR = "snap-confine is packaged without necessary permissions and cannot continue"


@pytest.fixture
def snaps(tmp_path, monkeypatch):
    """Um /snap de mentira, com o comando `snap` recusando abrir, como acontece no serviço."""
    root = tmp_path / "snap"
    (root / "bin").mkdir(parents=True)
    launcher = tmp_path / "usr" / "snap"
    launcher.parent.mkdir()
    launcher.write_text(f"#!/bin/sh\necho '{ERROR}' >&2\nexit 1\n")
    launcher.chmod(0o755)

    def install(package, app, yaml=CLASSIC, revision="1"):
        home = root / package / revision
        (home / "meta").mkdir(parents=True)
        (home / "meta" / "snap.yaml").write_text(yaml.format(p=package, a=app))
        (home / app).write_text(f"#!/bin/sh\necho {app} v1.2.3 r{revision} \"$@\"\n")
        (home / app).chmod(0o755)
        current = root / package / "current"
        current.unlink(missing_ok=True)
        current.symlink_to(revision)
        name = app if app == package else f"{package}.{app}"
        for link, to in ((name, launcher), *([(app, name)] if name != app else [])):
            (root / "bin" / link).unlink(missing_ok=True)
            (root / "bin" / link).symlink_to(to)
    monkeypatch.setattr(snapbin, "ROOT", root)
    monkeypatch.setattr(snapbin, "_folder", None)
    monkeypatch.setattr(snapbin, "restricted", lambda: True)
    monkeypatch.setenv("PATH", f"{root / 'bin'}:/usr/bin:/bin")
    install.bin = root / "bin"
    return install


def said(name):
    p = subprocess.run([name, "version"], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def test_classic_snap_opens_by_name_and_follows_updates(snaps, tmp_path):
    snaps("opentofu", "tofu")           # o comando é um apelido: tofu → opentofu.tofu → snap
    snaps("kubectl", "kubectl")
    assert said("tofu") == (1, ERROR)
    snapbin.open_folder(tmp_path / "data")
    assert said("tofu") == (0, "tofu v1.2.3 r1 version") and said("kubectl") == (0, "kubectl v1.2.3 r1 version")
    snaps("opentofu", "tofu", revision="2")
    assert said("tofu") == (0, "tofu v1.2.3 r2 version")


def test_outside_the_service_nothing_changes(snaps, tmp_path, monkeypatch):
    snaps("kubectl", "kubectl")
    monkeypatch.setattr(snapbin, "restricted", lambda: False)
    before = os.environ["PATH"]
    snapbin.open_folder(tmp_path / "data")
    assert os.environ["PATH"] == before and not (tmp_path / "data").exists()


def test_installed_removed_and_replaced_while_the_panel_is_open(snaps, tmp_path, monkeypatch):
    snapbin.open_folder(tmp_path / "data")
    link = tmp_path / "data" / "snap-bin" / "kubectl"
    snaps("kubectl", "kubectl")
    snapbin.refresh()
    assert shutil.which("kubectl") == str(link)
    own = tmp_path / "own"
    own.mkdir()
    (own / "kubectl").write_text("#!/bin/sh\necho meu\n")
    (own / "kubectl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{own}:{os.environ['PATH']}")
    snapbin.refresh()                   # o que já vinha antes do snap no PATH continua valendo
    assert said("kubectl") == (0, "meu") and not link.is_symlink()
    (own / "kubectl").unlink()
    (snaps.bin / "kubectl").unlink()
    snapbin.refresh()
    assert shutil.which("kubectl") != str(link)


@pytest.mark.parametrize("change", [("classic", "strict"), ("    command: {a}\n", "    command: {a}\n    command-chain:\n      - snap/x\n"), ("    command: {a}\n", "    command: {a} --x\n"),
                                    ("    command: {a}\n", "    command: ../../../fora\n")])
def test_snap_that_needs_its_own_launcher_is_left_alone(snaps, tmp_path, change):
    (tmp_path / "fora").write_text("#!/bin/sh\n")
    (tmp_path / "fora").chmod(0o755)
    snaps("kubectl", "kubectl", CLASSIC.replace(*change))
    snapbin.open_folder(tmp_path / "data")
    assert snapbin.program(snaps.bin / "kubectl") is None and said("kubectl") == (1, ERROR)


def test_doctor_kubernetes_and_infra(snaps, tmp_path, panel):
    snaps("opentofu", "tofu")
    snaps("kubectl", "kubectl", CLASSIC.replace("classic", "strict"))
    snapbin.open_folder(tmp_path / "data")
    by = {i["name"]: i for i in panel.doctor()["items"]}
    assert by["tofu"]["ok"] and "v1.2.3" in by["tofu"]["detail"]
    assert not by["kubectl"]["ok"] and "sem usar o snap" in by["kubectl"]["detail"] and by["kubectl"]["fix"].startswith("https://kubernetes.io/")
    assert "sem usar o snap" in KubeEngine({"name": "k"}).available()[1]
    assert panel.infra_status()["version"].startswith("tofu v1.2.3")
    snaps("kubectl", "kubectl", revision="2")
    assert "sem usar o snap" not in KubeEngine({"name": "k"}).available()[1]


def test_a_failing_program_is_not_a_version(snaps, panel):
    snaps("opentofu", "tofu", CLASSIC.replace("classic", "strict"))
    assert panel._infra_version(str(snaps.bin / "tofu")) == ""
