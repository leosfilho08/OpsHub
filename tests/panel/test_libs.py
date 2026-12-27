"""Bibliotecas do painel: instaladas uma vez por versão, sem deixar nada pela metade."""
import re
import subprocess
import sys

import pytest

from panel import bootguard, libs


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_DATA", str(tmp_path / "data"))
    monkeypatch.delenv(libs.LOOP, raising=False)
    return libs.folder()


def fake_run(calls, fail_on=""):
    def run(args, what):
        calls.append(args)
        if fail_on and fail_on in args:
            raise libs.LibsError(what)
        if "venv" in args:
            (type(libs.NEEDED)(args[-1]) / "bin").mkdir(parents=True)
    return run


def test_every_library_is_pinned_with_its_checksum():
    text = libs.NEEDED.read_text()
    packages = re.split(r"\n(?=[a-z])", "\n" + "\n".join(ln for ln in text.splitlines() if not ln.startswith("#")))[1:]
    assert len(packages) > 10 and all(re.match(r"[a-z0-9-]+==[\w.]+", p) and "--hash=sha256:" in p for p in packages)
    assert all(re.search(rf"(?m)^{n}==", text) for n in libs.CHECKED)


def test_ready_only_with_the_exact_versions(monkeypatch):
    monkeypatch.setattr(libs.importlib.metadata, "version", lambda name: "0.0.1")
    assert not libs.ready()

    def missing(name):
        raise libs.importlib.metadata.PackageNotFoundError(name)
    monkeypatch.setattr(libs.importlib.metadata, "version", missing)
    assert not libs.ready()


def test_second_start_installs_nothing_and_old_versions_leave(base, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(libs, "_run", fake_run(calls))
    first = libs.install(base)
    assert len(calls) == 2 and "--require-hashes" in calls[1] and libs.install(base) == first and len(calls) == 2
    for n in range(3):
        other = tmp_path / f"r{n}.txt"
        other.write_text(f"fastapi=={n}")
        monkeypatch.setattr(libs, "NEEDED", other)
        libs.install(base)
    assert len([p for p in base.iterdir() if p.is_dir()]) == libs.KEEP


def test_failed_download_leaves_nothing_behind(base, monkeypatch):
    monkeypatch.setattr(libs, "_run", fake_run([], fail_on="pip"))
    with pytest.raises(libs.LibsError, match=r"pypi\.org"):
        libs.install(base)
    assert not [p for p in base.iterdir() if p.is_dir()]


def test_rehearsal_uses_the_folder_of_the_real_panel(base, monkeypatch, tmp_path):
    monkeypatch.setenv("PANEL_DATA", str(tmp_path / "data" / "ensaio"))
    assert libs.folder() == base


def test_restarts_the_same_command_once(base, monkeypatch):
    went = []
    monkeypatch.setattr(libs, "ready", lambda: False)
    monkeypatch.setattr(libs, "install", lambda b: b / "x" / "bin" / "python")
    monkeypatch.setattr(libs.os, "execv", lambda py, args: went.append((py, args)))
    monkeypatch.setattr(sys, "orig_argv", ["python3", "-m", "panel", "doctor"])
    libs.ensure()
    assert went == [(str(base / "x/bin/python"), [str(base / "x/bin/python"), "-m", "panel", "doctor"])]
    with pytest.raises(libs.LibsError):
        libs.ensure()


def test_modules_that_run_before_the_libraries_use_only_the_standard_library():
    code = "import sys; sys.modules['fastapi']=sys.modules['starlette']=sys.modules['uvicorn']=None; import panel.libs, panel.bootguard, panel.releases"
    assert subprocess.run([sys.executable, "-c", code], cwd=bootguard.ROOT, capture_output=True).returncode == 0
