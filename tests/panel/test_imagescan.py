"""Varredura de CVEs: ligada por padrão, avisa sem barrar, barra quando pedido e nunca confunde falha do Trivy com resultado."""
import json
import subprocess
import threading
import time

import pytest

from helpers import deploy, new_app
from panel import imagescan, progress
from panel.imagepull import BarProgress, ImagePullMixin
from panel.db import DB

REPORT = json.dumps({"Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-1", "PkgName": "cross-spawn", "InstalledVersion": "7.0.6", "FixedVersion": "7.1.0"}] * 2}]})


class Engine(imagescan.ImageScanMixin):
    def __init__(self, *answers, ready=(True, "")):
        self.answers, self.calls, self.ready = list(answers), [], ready

    def _list_for_scan(self):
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
    e = Fetching(made=time.time() - 30 * 86400, says=[(False, "sem rede")] * 2)
    assert e._list_for_scan() == (True, "sem rede")
    assert Fetching(says=[(False, "x\nsem rede")] * 2).scan_image("app:1") == (True, "sem rede", False)


class Fetching(imagescan.ImageScanMixin, ImagePullMixin):
    """Sem Docker: `made` é a idade da lista desta máquina, e `says`, a resposta de cada origem."""

    def __init__(self, made=0, says=(), hold=None):
        self.made, self.until, self.says, self.orders, self.hold, self.swaps = made, made + 86400 if made else 0, list(says), [], hold, 0

    def _scanner(self):
        return True, ""

    def _list_times(self):
        return self.made, self.until

    def _fetch_from(self, order):
        self.orders.append(order[0].split("/")[0])
        if self.hold:
            self.hold.wait(10)
        return self.says.pop(0)

    def _cache_run(self, script):
        self.swaps += script == imagescan.SWAP
        return 0, ""


def test_the_other_source_is_tried_and_only_a_whole_list_replaces_the_old_one():
    e = Fetching(says=[(False, "context deadline exceeded"), (True, "")])
    assert e.scan_ready()[0] and e.orders == ["mirror.gcr.io", "ghcr.io"] and e.swaps == 1
    e = Fetching(says=[(False, "a"), (False, "b")])
    assert e.scan_ready() == (False, "b") and e.swaps == 0
    assert Fetching(made=time.time()).scan_ready() == (True, "")         # a do dia não baixa de novo


def test_a_recent_list_serves_while_the_new_one_downloads(monkeypatch):
    hold = threading.Event()
    e = Fetching(made=time.time() - 2 * 86400, says=[(True, "")], hold=hold)
    begin = time.time()
    assert e._list_for_scan() == (True, "") and time.time() - begin < 2
    hold.set()
    assert e._errands["trivy-db"].done.wait(5) and e.swaps == 1
    monkeypatch.setattr(imagescan, "LIST_WAIT", 0.3)
    e = Fetching(says=[(True, "")], hold=threading.Event())
    ok, why = e._list_for_scan()                                         # a primeira lista: espera um pouco e segue
    e.hold.set()
    assert not ok and "ainda está baixando" in why


@pytest.mark.parametrize("old, new, left", [(True, True, "nova"), (True, False, "antiga"), (False, True, "nova")])
def test_the_swap_never_leaves_the_machine_without_a_list(tmp_path, old, new, left):
    for there, folder, text in ((old, "db", "antiga"), (new, "nova/db", "nova")):
        if there:
            (tmp_path / folder).mkdir(parents=True)
            (tmp_path / folder / "trivy.db").write_text(text)
            (tmp_path / folder / "metadata.json").write_text("{}")
    subprocess.run(["sh", "-c", imagescan.SWAP, "sh", str(tmp_path)], check=False)
    assert (tmp_path / "db/trivy.db").read_text() == left


def test_the_download_has_time_for_a_slow_network_and_gives_up_only_when_it_stops(monkeypatch):
    seen = []

    class E(imagescan.ImageScanMixin):
        def _watched(self, cmd, bar, on_update, stop, idle):
            seen.append(" ".join(cmd))
            bar.feed("10.00 MiB / 150.00 MiB")
            seen.append(stop())
            clock[0] += 119
            seen.append(stop())
            clock[0] += 2
            seen.append(stop())
            bar.feed("150.00 MiB / 150.00 MiB")
            seen.append(stop())
            clock[0] += 500                                              # descompactando
            seen.append(stop())
            return False, "cancelado"

        def _run(self, args, timeout=0):
            seen.append(args[:2])
            return 0, ""
    clock = [1000.0]
    monkeypatch.setattr(imagescan, "time", type("T", (), {"time": lambda: clock[0]}))
    monkeypatch.setattr(imagescan.shutil, "which", lambda tool: None)
    ok, out = E()._fetch_from(imagescan.SOURCES)
    assert "--timeout 3h" in seen[0] and "ghcr.io/aquasecurity/trivy-db:2" in seen[0] and "/nova" in seen[0]
    assert seen[1:6] == [False, False, True, False, False] and seen[6] == ["rm", "-f"] and not ok and "parou de andar" in out


def test_a_publication_without_the_scan_is_checked_when_the_list_arrives(panel, admin, engine, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    monkeypatch.setattr(engine, "scan_image", lambda image: (True, "a lista ainda está baixando", False))
    panel._prepare_at = time.time() + 9999
    did = deploy(panel, aid)["id"]
    assert panel._prepare_at == 0 and "confere a imagem sozinho" in stage(panel, did)["log"]

    def last():
        return panel.db.one("SELECT deployment_id, ok, ran FROM scans WHERE app_id=? ORDER BY id DESC LIMIT 1", (aid,))
    assert last() == {"deployment_id": did, "ok": 1, "ran": 0}

    def notices(open_=True):
        return {r["problem"]: r["title"] + "|" + r["body"] for r in panel.db.q(f"SELECT problem, title, body FROM inbox WHERE app_id=? AND event='deploy.attention' AND settled_at IS {'' if open_ else 'NOT '}NULL", (aid,))}
    said = notices()["sem-varredura"]
    assert "sem procurar vulnerabilidades" in said and "ainda está baixando" in said and "Não precisa publicar de novo" in said
    panel.db.x("UPDATE deployments SET status='running' WHERE id=?", (did,))
    panel.db.x("UPDATE apps SET current_deployment_id=NULL WHERE id=?", (aid,))
    assert panel.scan_owed() is True and last()["ran"] == 0              # ainda publicando: volta daqui a pouco
    panel.db.x("UPDATE deployments SET status='success' WHERE id=?", (did,))
    panel.db.x("UPDATE apps SET current_deployment_id=? WHERE id=?", (did, aid))
    monkeypatch.setattr(engine, "scan_image", lambda image: (False, "CVE-1 crítica", True))
    assert panel.scan_owed() is False and last() == {"deployment_id": did, "ok": 0, "ran": 1}
    assert "sem-varredura" in notices(False) and "CVE-1" in notices()["pacote"] and "sem-varredura" not in notices()
    assert panel.db.one("SELECT 1 FROM findings WHERE key=?", (f"app.vuln.live:{aid}",))         # aparece em Segurança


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


@pytest.mark.parametrize("said, plain", [
    ("oci download error: copy error: context deadline exceeded", "internet do servidor está lenta"), ("dial tcp: lookup mirror.gcr.io: no such host", "confira a internet"),
    ("write /tmp/x: no space left on device", "falta espaço em disco"), ("erro que ninguém viu", "erro que ninguém viu")])
def test_the_reason_is_said_in_plain_words(said, plain):
    from panel import problems
    assert plain in problems.reason(said) and plain[1:] in problems.no_scan(said)
