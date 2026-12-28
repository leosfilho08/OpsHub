"""Varredura de CVEs: ligada por padrão, avisa sem barrar, barra quando pedido e nunca confunde falha do Trivy com resultado."""
import json

import pytest

from helpers import deploy, new_app
from panel import imagescan, progress
from panel.imagepull import BarProgress
from panel.db import DB

REPORT = json.dumps({"Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-1", "PkgName": "cross-spawn", "InstalledVersion": "7.0.6", "FixedVersion": "7.1.0"}] * 2}]})


class Engine(imagescan.ImageScanMixin):
    def __init__(self, *answers, ready=(True, "")):
        self.answers, self.calls, self.ready = list(answers), [], ready

    def scan_ready(self):
        return self.ready

    def _run(self, args, timeout=0):
        self.calls.append(args)
        return self.answers.pop(0)


@pytest.mark.parametrize("answers,expected", [
    ([(0, '{"Results": []}')], (True, "nenhuma", True)), ([(10, "aviso\n" + REPORT)], (False, "CVE-1  cross-spawn 7.0.6 → corrigida em 7.1.0", True)),
    ([(1, "sem rede"), (10, REPORT)], (False, "CVE-1", True)), ([(1, "FATAL sem rede"), (1, "sem banco local")], (True, "FATAL sem rede", False))])
def test_scan_results_and_failures(monkeypatch, answers, expected):
    monkeypatch.setattr(imagescan.shutil, "which", lambda tool: None)
    e = Engine(*answers)
    ok, out, ran = e.scan_image("app:1")
    assert (ok, ran) == (expected[0], expected[2]) and expected[1] in out and out.count("CVE-1") <= 1
    assert f"{imagescan.CACHE_VOLUME}:/root/.cache/trivy" in e.calls[0] and ("--skip-java-db-update" in e.calls[-1]) == (len(answers) == 2)


def test_without_the_list_an_old_one_still_serves_and_the_reason_is_the_download(monkeypatch):
    monkeypatch.setattr(imagescan.shutil, "which", lambda tool: None)
    e = Engine((10, REPORT), ready=(False, "sem rede"))
    assert e.scan_image("app:1")[0] is False and len(e.calls) == 1 and "--skip-java-db-update" in e.calls[0]
    assert Engine((1, "FATAL sem lista"), ready=(False, "sem rede")).scan_image("app:1") == (True, "sem rede", False)


def test_progress_of_the_list_is_read_from_the_bar():
    p = BarProgress()
    text = "INFO Downloading artifact...\n32.33 MiB / 150.06 MiB [--->___] 21.54% ? p/s ?62.73 MiB / 150.06 MiB [----->_] 41.81% ? p/s ?"
    assert [p.feed(x) for x in p.SPLIT.split(text)][-2:] == [True, True]
    assert progress.download("a lista", p.snapshot()) == "Baixando a lista: 42% (66 de 157 MB)"


def stage(panel, did):
    return panel.db.one("SELECT status,log FROM stages WHERE deployment_id=? AND name='security'", (did,))


def test_on_by_default_warns_and_blocks_only_when_asked(panel, admin, engine, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    a = panel.get_app(aid)
    assert a["trivy"] == 1 and a["trivy_block"] == 0
    monkeypatch.setattr(engine, "scan_image", lambda image: (False, "CVE-1 crítica", True))
    did = deploy(panel, aid)["id"]
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "success"
    s = stage(panel, did)
    assert s["status"] == "warning" and "CVE-1" in s["log"] and "a publicação segue" in s["log"]
    panel.update_app(admin, aid, {"trivy_block": True})
    did = deploy(panel, aid)["id"]
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "failed" and stage(panel, did)["status"] == "failed"
    monkeypatch.setattr(engine, "scan_image", lambda image: (True, "sem rede", False))
    did = deploy(panel, aid)["id"]
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "success" and "não rodou (sem rede)" in stage(panel, did)["log"]


def test_existing_apps_start_warning_once_and_who_blocked_keeps_blocking(panel, admin, repo):
    off, on = (panel.create_app(admin, {"name": n, "repo_url": str(repo.path)}) for n in ("antiga", "rigida"))
    panel.db.x("UPDATE apps SET trivy=0, trivy_block=1 WHERE id=?", (off,))
    panel.db.x("UPDATE apps SET trivy_block=1 WHERE id=?", (on,))
    panel.db.x("DELETE FROM settings WHERE key='trivy_default'")         # como estava o banco antes da atualização
    panel.db.x("DELETE FROM schema_migrations")

    def modes():
        return [tuple(r.values()) for r in DB(panel.cfg.db_path).q("SELECT trivy, trivy_block FROM apps ORDER BY id")]
    assert modes() == [(1, 0), (1, 1)]
    panel.update_app(admin, off, {"trivy": False})
    assert modes()[0][0] == 0                                            # desligada de propósito: a atualização não religa


def test_missing_health_route_fails_early_and_says_so(monkeypatch):
    from panel import pipelinebase
    waited, said = [], []
    monkeypatch.setattr(pipelinebase, "http_get", lambda *a, **k: (404, "", 1))
    monkeypatch.setattr(pipelinebase.time, "sleep", waited.append)
    assert not pipelinebase.wait_healthy(1, "/health", 300, said.append)
    assert sum(waited) < 25 and "não tem a rota /health" in said[0]


def test_sbom_comes_from_the_image_when_there_is_no_lockfile(panel, admin, repo, engine, monkeypatch):
    doc = {"components": [{"name": "openssl", "version": "3.5.4", "purl": "pkg:apk/alpine/openssl@3.5.4"}, {"name": "alpine", "version": "3.22"}]}
    monkeypatch.setattr(engine, "sbom_image", lambda image: (json.dumps(doc), "trivy"))
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success"
    row = panel.db.one("SELECT components, sbom_source FROM artifacts WHERE deployment_id=?", (d["id"],))
    assert row == {"components": 1, "sbom_source": "trivy"}
    assert [c["name"] for c in panel.sbom_get(admin, d["id"])["components"]] == ["openssl"]


def test_a_flaw_in_a_ready_image_is_not_blamed_on_the_project(panel, admin, repo):
    from helpers import new_app
    from panel import pipeline, problems
    aid = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET trivy=1, trivy_block=1 WHERE id=?", (aid,))
    did = panel._new_deployment(panel.get_app(aid), "manual", "admin", ["security"])
    run, said = pipeline.Run(panel, did), []
    run.engine.scan_image = lambda ref: (False, "CVE-1 crítica", True) if ref == "postgres:16" else (True, "limpa", True)
    run._stage("security", lambda log: "warning" if run._scan_cves({"web": "tb/web:1", "banco": "postgres:16"}, lambda m: (said.append(m), log(m)), ready={"banco": "postgres:16"}) else None)
    assert run._cves == {"pronta"} and any("banco (imagem pronta postgres:16): CVE-1" in x for x in said) and any("não é do seu código" in x for x in said)
    assert problems.READY in run._problems() and problems.PACKAGE not in run._problems()
