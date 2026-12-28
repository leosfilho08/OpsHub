"""Etapa que passa do tempo, quem usa o processador e os downloads feitos antes."""
import json
import time

from helpers import new_app
from panel.busy import busy_text
from panel.slowstage import spell


def publishing(panel, app_id, stage, ago, doing=""):
    """Uma publicação parada em uma etapa, sem rodar nada."""
    now = time.time()
    did = panel.db.x("INSERT INTO deployments(app_id,status,trigger,started_at) VALUES(?,'running','manual',?)", (app_id, now - ago))
    panel.db.x("INSERT INTO stages(deployment_id,ord,name,status,started_at,doing) VALUES(?,1,?,'running',?,?)", (did, stage, now - ago, doing))
    return did


def past(panel, app_id, stage, *seconds):
    for s in seconds:
        did = panel.db.x("INSERT INTO deployments(app_id,status,trigger) VALUES(?,'success','manual')", (app_id,))
        panel.db.x("INSERT INTO stages(deployment_id,ord,name,status,started_at,finished_at) VALUES(?,1,?,'success',1000,?)", (did, stage, 1000 + s))


def test_slow_is_measured_against_the_history_of_the_same_app(panel, admin, repo):
    a = new_app(panel, admin, repo)
    past(panel, a, "security", 30, 38, 46)
    assert panel.slow_stage(publishing(panel, a, "security", 90)) is None
    s = panel.slow_stage(publishing(panel, a, "security", 480))
    assert s["label"] == "Segurança" and s["normal"] == 38 and 479 <= s["seconds"] <= 481 and s["why"].startswith("Provável motivo: a imagem é grande")
    past(panel, a, "source", 1, 1, 1)
    assert panel.slow_stage(publishing(panel, a, "source", 30)) is None        # o triplo de quase nada não é demora


def test_without_history_there_is_a_roomy_limit_and_waiting_on_purpose_is_not_slow(panel, admin, repo):
    a = new_app(panel, admin, repo)
    assert panel.slow_stage(publishing(panel, a, "source", 100)) is None
    s = panel.slow_stage(publishing(panel, a, "source", 500, "Baixando o Git: 45% (12 de 37 MB)"))
    assert s["normal"] is None and s["why"].startswith("Baixando o Git: 45% (12 de 37 MB). É um download que fica guardado")
    for waits in ("approval", "ci", "canary", "bluegreen"):
        assert panel.slow_stage(publishing(panel, a, waits, 90000)) is None


def test_a_busy_server_is_the_likely_reason_without_naming_other_apps(panel, admin, repo):
    a = new_app(panel, admin, repo, name="loja")
    panel.db.x("INSERT INTO host_samples(ts,cpu,load1,mem_used_mb,mem_total_mb,disk_used_gb,disk_total_gb,busy) VALUES(?,96,9,1,10,1,10,?)",
               (time.time(), json.dumps([{"name": "outra-aplicacao", "kind": "app", "pct": 80}])))
    why = panel.slow_stage(publishing(panel, a, "build", 5000))["why"]
    assert "96%" in why and "outra-aplicacao" not in why


def test_the_warning_goes_out_once_per_stage(panel, admin, repo, monkeypatch):
    a = new_app(panel, admin, repo)
    sent = []
    monkeypatch.setattr(panel.notifier, "send", lambda *args, **more: sent.append((args, more)))
    did = publishing(panel, a, "source", 887)
    panel.slow_tick()
    panel.slow_tick()
    assert len(sent) == 1 and sent[0][0][0] == "deploy.slow" and "a etapa Código está demorando" in sent[0][0][1] and sent[0][1]["link"].endswith(f"/pipelines/{did}")
    assert panel.deployment_view(did)["slow"]["name"] == "source"


def test_spell():
    assert [spell(s) for s in (0.2, 45, 60, 95, 887)] == ["menos de 1 s", "45 s", "1 min", "1 min 35 s", "14 min"]


def test_busy_names_what_people_know(panel, admin, repo, engine, monkeypatch):
    new_app(panel, admin, repo, name="loja")
    slug = panel.db.one("SELECT slug FROM apps")["slug"]
    names = {"a" * 12: "tb-varredura-1", "b" * 12: f"tb-{slug}-v1-1", "c" * 12: "meu-nginx"}
    monkeypatch.setattr(engine, "list_containers", lambda: [{"id": i, "name": n} for i, n in names.items()])
    panel.busy_reader = lambda: [("trivy", "a" * 64, 62.0, False, False), ("node", "b" * 64, 14.0, False, False), ("nginx", "c" * 64, 6.0, False, False),
                                 ("python3", "", 5.5, True, False), ("ffmpeg", "", 2.0, False, False)]
    busy = panel.busy_now()
    assert [(b["name"], b["pct"]) for b in busy] == [("varredura de vulnerabilidades", 62), ("loja", 14), ("container meu-nginx", 6)]
    assert busy_text(busy) == "Quem mais usa agora: varredura de vulnerabilidades (62%), loja (14%), container meu-nginx (6%). Costuma passar quando a publicação termina."
    assert busy_text([]) == ""


def test_the_cpu_alert_says_who_and_a_calm_server_is_not_inspected(panel, monkeypatch):
    calls = []
    panel.busy_reader = lambda: calls.append(1) or [("ffmpeg", "", 70.0, False, False)]
    use = {"load1": 1, "mem_used_mb": 1, "mem_total_mb": 10, "disk_used_gb": 1, "disk_total_gb": 10}
    panel.host_reader = lambda path="/": {"cpu": 10, **use}
    panel.sample_host(time.time())
    assert not calls
    panel.host_reader = lambda path="/": {"cpu": 97, **use}
    panel.db.x("DELETE FROM host_samples")
    for _ in range(4):
        panel.sample_host(time.time())
    panel.evaluate_alerts()
    a = panel.db.one("SELECT detail FROM alerts WHERE key='host.cpu'")
    assert "Quem mais usa agora: programa ffmpeg (70%)." in a["detail"]


def test_downloads_happen_before_and_a_failure_is_retried(panel, engine, monkeypatch):
    asked = []
    panel.tools.on = True
    monkeypatch.setattr(panel, "_prepare_git", lambda: asked.append("git") or (True, ""))
    monkeypatch.setattr(engine, "scan_ready", lambda: asked.append("scan") or (False, "x\nsem internet"), raising=False)
    monkeypatch.setattr("panel.prepare.shutil.disk_usage", lambda path: type("D", (), {"free": 50e9}))
    assert panel.prepare() is False and asked == ["git", "scan"]
    assert [(ok, text) for _, ok, text in panel.prepare_checks()] == [(True, "pronto"), (False, "sem internet")]
    monkeypatch.setattr("panel.prepare.shutil.disk_usage", lambda path: type("D", (), {"free": 1e9}))
    panel.prepare()
    assert "6 GB" in panel.prepare_state()["scan"]["text"]
    panel._prepare_note(panel.prepare_state(), "scan", None, "Baixando a lista: 10%")
    r = panel.doctor()
    item = next(i for i in r["items"] if i["group"] == "Primeira publicação" and i["working"])
    assert not item["ok"] and item["detail"] == "Baixando a lista: 10%" and item["fix"] == ""
