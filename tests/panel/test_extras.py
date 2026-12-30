"""Ferramentas opcionais instaladas pelo painel: o que baixa, o que recusa, o que acontece quando uma falha e onde o painel procura."""
import hashlib
import io
import os
import re
import tarfile
import time
import urllib.error

import pytest

from panel import doctor, extras, routines
from panel.errors import PanelError

SCRIPT = b"#!/bin/sh\necho versao 9.9.9\n"


class Answer(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def packed(name, data=SCRIPT):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return out.getvalue()


@pytest.fixture
def site(monkeypatch):
    """Um site de mentira: {trecho do endereço: resposta}. O gitleaks e o kubectl viram programas de verdade, de duas linhas."""
    pages, asked = {"gitleaks": packed("gitleaks"), "kubectl": SCRIPT}, []
    for name in ("gitleaks", "kubectl"):
        v, url, member, _, mb = extras.FILES[name]
        monkeypatch.setitem(extras.FILES, name, (v, url, member, {a: (a, hashlib.sha256(pages[name]).hexdigest()) for a in ("amd64", "arm64")}, mb))

    def open_(url):
        asked.append(url)
        page = next(p for part, p in pages.items() if part in url)
        if isinstance(page, list):
            page = page.pop(0)
        if isinstance(page, Exception):
            raise page
        return Answer(page)
    monkeypatch.setattr(extras, "_open", open_)
    monkeypatch.setattr(extras, "machine", lambda: "amd64")
    monkeypatch.setattr(extras.time, "sleep", lambda s: None)
    return pages, asked


def install(tmp_path, *names):
    said = []
    return extras.install(tmp_path, names, lambda *a: said.append(a)), said


def test_every_download_is_pinned():
    assert set(extras.ORDER) == {*extras.FILES, *extras.PYTHON} <= {t[0] for t in doctor.TOOLS}
    for name, (version, url, _, builds, mb) in extras.FILES.items():
        assert url.startswith("https://") and "{v}" in url and set(builds) == {"amd64", "arm64"} and mb > 0, name
        assert all(re.fullmatch(r"[0-9a-f]{64}", wanted) for _, wanted in builds.values()), name
    for package, commands, _ in extras.PYTHON.values():
        text = (extras.REQS / f"{package}.txt").read_text()
        names = re.findall(r"(?m)^([a-z][\w.-]*)==", text)
        assert package in names and text.count("--hash=sha256:") >= len(names) and commands


def test_installs_from_a_package_and_from_a_single_file(tmp_path, site):
    failed, said = install(tmp_path, "kubectl", "gitleaks")
    assert failed == {} and [a[:3] for a in said if a[1] == "ok"] == [("gitleaks", "ok", "versao 9.9.9"), ("kubectl", "ok", "versao 9.9.9")]
    link = tmp_path / "programas/bin/gitleaks"
    assert link.is_symlink() and not os.path.isabs(os.readlink(link)) and os.access(link, os.X_OK)
    assert sorted(p.name for p in link.resolve().parent.parent.iterdir()) == ["bin"]          # o pacote baixado não fica ocupando espaço


def test_a_changed_file_is_refused_and_the_others_go_on(tmp_path, site):
    site[0]["gitleaks"] = packed("gitleaks", b"#!/bin/sh\necho outro 1.0\n")
    failed, _ = install(tmp_path, "gitleaks", "kubectl")
    assert list(failed) == ["gitleaks"] and "não é o original" in failed["gitleaks"] and len([u for u in site[1] if "gitleaks" in u]) == 1
    assert not (tmp_path / "programas/bin/gitleaks").exists() and (tmp_path / "programas/bin/kubectl").exists()
    assert not list((tmp_path / "programas").glob("gitleaks-*"))


def test_a_dropped_connection_is_tried_again(tmp_path, site):
    site[0]["kubectl"] = [OSError("caiu"), SCRIPT]
    assert install(tmp_path, "kubectl")[0] == {}
    site[0]["kubectl"] = [OSError("caiu")] * extras.TRIES
    assert "dl.k8s.io" in install(tmp_path, "kubectl")[0]["kubectl"]
    site[0]["kubectl"] = [urllib.error.HTTPError("u", 404, "x", {}, None)]
    assert "404" in install(tmp_path, "kubectl")[0]["kubectl"]


def test_a_program_that_does_not_open_never_replaces_the_one_that_does(tmp_path, site, monkeypatch):
    install(tmp_path, "kubectl")
    bad = b"#!/bin/sh\necho processador antigo >&2\nexit 1\n"
    v, url, member, _, mb = extras.FILES["kubectl"]
    monkeypatch.setitem(extras.FILES, "kubectl", ("99.0.0", url, member, {"amd64": ("amd64", hashlib.sha256(bad).hexdigest())}, mb))
    site[0]["kubectl"] = bad
    assert extras.outdated("kubectl", tmp_path)
    assert "processador antigo" in install(tmp_path, "kubectl")[0]["kubectl"]
    assert (tmp_path / "programas/bin/kubectl").resolve().parts[-3] == f"kubectl-{v}"


def test_a_new_pinned_version_replaces_the_old_one(tmp_path, site, monkeypatch):
    install(tmp_path, "kubectl")
    assert not extras.outdated("kubectl", tmp_path) and not extras.outdated("gitleaks", tmp_path)
    monkeypatch.setitem(extras.FILES, "kubectl", ("99.0.0", *extras.FILES["kubectl"][1:]))
    assert extras.outdated("kubectl", tmp_path) and install(tmp_path, "kubectl")[0] == {}
    assert [p.name for p in (tmp_path / "programas").glob("kubectl-*")] == ["kubectl-99.0.0"] and not extras.outdated("kubectl", tmp_path)


def test_the_service_also_looks_where_pipx_go_and_brew_install(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    extras.open_path(tmp_path / "data")
    extras.open_path(tmp_path / "data")
    path = os.environ["PATH"].split(":")
    assert path[:3] == [str(tmp_path / "data/programas/bin"), "/usr/bin", "/bin"] and len(path) == len(set(path))
    assert {str(tmp_path / ".local/bin"), str(tmp_path / "go/bin"), "/home/linuxbrew/.linuxbrew/bin"} <= set(path[3:])


# ------------------------------------------------------------------ pelo painel
@pytest.fixture
def bare(panel, monkeypatch):
    """Só o git e o docker na máquina."""
    monkeypatch.setattr(extras, "machine", lambda: "amd64")
    have = {"git", "docker"}
    panel.which_fn = lambda n: f"/usr/bin/{n}" if n in have else None
    panel.run_fn = lambda cmd: (0, "versão 1.2.3")
    return have


def finish(panel):
    panel.threads[-1].join(10)
    assert not panel.tools_job()["running"]


def test_the_button_installs_what_is_missing_and_keeps_the_log(panel, admin, bare):
    asked = []

    def fake(data_dir, names, tell, stop):
        asked.append(names)
        for n in names:
            tell(n, "running", "baixando", True)
            tell(n, "failed" if n == "cosign" else "ok", "sem internet" if n == "cosign" else "1.2.3", True)
        return {"cosign": "sem internet"}
    panel.install_fn = fake
    panel._prepare_at = time.time() + 999
    bare.add("restic")
    assert panel.tools_start(admin)["running"]
    finish(panel)
    job = panel.tools_status(admin)
    assert asked == [[n for n in extras.ORDER if n != "restic"]] and "✔ gitleaks: 1.2.3" in job["log"] and "✘ cosign: sem internet" in job["log"]
    assert {t["name"]: t["state"] for t in job["tools"]}["cosign"] == "failed"
    assert panel._prepare_at == 0          # Trivy novo: a lista de vulnerabilidades dele já começa a baixar
    note = panel.db.one("SELECT * FROM inbox WHERE about='tools'")
    assert "cosign" in note["title"] and "sem internet" in note["body"] and note["link"] == "#/doctor"
    panel.install_fn = lambda *a: {}
    panel.tools_start(admin, ["cosign"])
    finish(panel)
    assert panel.db.one("SELECT settled_at FROM inbox WHERE about='tools'")["settled_at"]


def test_one_at_a_time_and_only_known_tools(panel, admin, bare):
    for names in (["bash"], ["git"], []):
        with pytest.raises(PanelError):
            panel.tools_start(admin, names)
    for names in ("gitleaks", [1]):
        with pytest.raises(PanelError, match="inválida"):
            panel.tools_start(admin, names)
    panel._tools_save({"running": True, "tools": [{"name": "trivy", "state": "running", "text": ""}], "log": ""})
    with pytest.raises(PanelError, match="em andamento"):
        panel.tools_start(admin)
    assert panel.tools_pending("trivy") and not panel._wants_scan()
    panel._extras_init()                   # o painel voltou depois de cair no meio
    assert not panel.tools_job()["running"] and "reiniciou" in panel.tools_job()["tools"][0]["text"]


def test_a_failure_nobody_expected_still_ends_with_a_reason(panel, admin, bare):
    def boom(*a):
        raise RuntimeError("disco cheio")
    panel.install_fn = boom
    panel.tools_start(admin, ["gitleaks"])
    finish(panel)
    assert panel.tools_job()["tools"][0]["state"] == "failed"


def test_the_installer_note_counts_once(panel, bare):
    done = []
    panel.install_fn = lambda d, names, tell, stop: done.append(names) or {}
    panel.tools_tick()
    assert not done
    (panel.cfg.data_dir / extras.WISH).touch()
    panel.tools_tick()
    finish(panel)
    panel.tools_tick()
    assert len(done) == 1 and not (panel.cfg.data_dir / extras.WISH).exists()


def test_doctor_says_what_it_can_install(panel, bare):
    by = {i["name"]: i for i in panel.doctor()["items"]}
    assert by["gitleaks"]["install"] == "new" and by["gitleaks"]["mb"] and by["git"]["install"] == "" and by["ssh"]["install"] == ""
    assert "caddy" not in by               # o HTTPS roda em container: sem o programa na máquina, nada falta


def test_the_work_runs_in_the_routines_process():
    assert "tools_start" in routines.THERE
