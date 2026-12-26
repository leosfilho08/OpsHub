"""Fase 5: diagnóstico, IA opcional, links de ação, workers/cron, canário e blue-green."""
import json
import time
from datetime import datetime

import pytest

from helpers import deploy, new_app
from panel import diagnose, jobs
from panel.notify import Notifier
from panel.service import PanelError


def stages(d):
    return {s["name"]: s["status"] for s in d["stages"]}


# ------------------------------------------------------------------ diagnóstico
def test_rules_cover_common_failures():
    cases = [("test", "1 teste falhou\nAssertionError: x", "test_failed"), ("build", "COPY failed: file not found in build context", "dockerfile_copy"),
             ("security", "✘ possível segredo: aws em .env:3", "secret_in_code"), ("candidate", "health check /health não ficou saudável", "wrong_port"),
             ("candidate", "Error: listen EADDRINUSE: address already in use :::3000", "port_in_use"), ("deploy", "container OOMKilled exit 137", "oom"),
             ("build", "npm ERR! code ERESOLVE", "npm_install"), ("release", "relation \"users\" already exists", "migration"),
             ("source", "fatal: Authentication failed for 'https://github.com/x/y'", "git_auth"), ("candidate", "Error: connect ECONNREFUSED 127.0.0.1:5432", "db_conn")]
    for stage, log, want in cases:
        r = diagnose.analyze(stage, log)
        assert r["matched"] == want, (stage, log, r["matched"])
        assert r["fix"] and r["cause"]
    unk = diagnose.analyze("build", "algo totalmente novo\nlinha 2")
    assert unk["matched"] is None and unk["confidence"] == "baixa" and unk["evidence"]


def test_failed_pipeline_gets_diagnosis_and_notification(panel, admin, repo, monkeypatch):
    sent = []
    monkeypatch.setattr(panel.notifier, "send", lambda ev, title, text="", actions=None, **kw: sent.append((ev, text)))
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="exit 1")
    d = deploy(panel, aid)
    assert d["status"] == "failed"
    assert d["diagnosis"]["matched"] == "test_failed" and d["diagnosis"]["stage"] == "test"
    assert any(ev == "deploy.failed" and "Causa provável" in text for ev, text in sent)
    # sucesso não tem diagnóstico
    aid2 = new_app(panel, admin, repo, name="outro-app")
    assert deploy(panel, aid2)["diagnosis"] is None


def test_diagnosis_mentions_last_good_version(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    ok = deploy(panel, aid)
    repo.commit("quebra", BREAK="1")
    bad = deploy(panel, aid)
    assert bad["status"] == "failed" and bad["diagnosis"]["matched"] == "app_5xx"
    assert bad["diagnosis"]["last_good"] == ok["id"]


def test_redact_removes_secrets():
    txt = "DB_PASSWORD=hunter2 token ghp_abcdefghijklmnopqrstuvwxyz0123456789 url postgres://app:s3cr3t@db:5432/x AWS AKIAIOSFODNN7EXAMPLE"
    out = diagnose.redact(txt)
    for leak in ("hunter2", "ghp_abc", "s3cr3t", "AKIAIOSFODNN7EXAMPLE"):
        assert leak not in out


def test_ai_is_off_by_default_and_sends_only_redacted_logs(panel, admin, repo):
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="exit 1")
    d = deploy(panel, aid)
    with pytest.raises(PanelError) as e:
        panel.ai_explain(admin, d["id"])
    assert e.value.status == 409
    seen = {}

    def tr(method, url, headers, body, timeout=15):
        seen.update(url=url, headers=headers, body=body.decode())
        return 200, json.dumps({"choices": [{"message": {"content": "Corrija o teste X."}}]}), {}
    panel.ai_transport = tr
    panel.db.x("UPDATE stages SET log=? WHERE deployment_id=? AND name='test'", ("DB_PASSWORD=hunter2\nAssertionError", d["id"]))
    panel.ai_configure(admin, {"provider": "openai", "model": "gpt-x", "url": "http://localhost:11434/v1", "key": "sk-123456789"})
    out = panel.ai_explain(admin, d["id"])
    assert out["ai"]["text"] == "Corrija o teste X." and "hunter2" not in seen["body"] and seen["url"].endswith("/chat/completions")
    assert panel.ai_settings()["has_key"] and "sk-123456789" not in json.dumps(panel.ai_settings())
    with pytest.raises(PanelError):
        panel.ai_configure(admin | {"role": "dev"}, {"provider": "none"})
    with pytest.raises(PanelError):
        panel.ai_configure(admin, {"provider": "anthropic", "model": ""})


def test_ai_anthropic_shape(panel, admin, repo):
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="exit 1")
    d = deploy(panel, aid)
    seen = {}
    panel.ai_transport = lambda m, u, h, b, timeout=15: (seen.update(u=u, h=h) or (200, json.dumps({"content": [{"text": "ok claude"}]}), {}))
    panel.ai_configure(admin, {"provider": "anthropic", "model": "claude-x", "key": "k-abcdef"})
    assert panel.ai_explain(admin, d["id"])["ai"]["text"] == "ok claude" and seen["u"].endswith("/v1/messages") and seen["h"]["x-api-key"] == "k-abcdef"


# ------------------------------------------------------------------ notificações e links de ação
def test_payloads_per_service():
    n = Notifier.__new__(Notifier)
    acts = [{"label": "Aprovar", "url": "https://p/#/action/x", "style": "primary"}]
    sl = n.payload("https://hooks.slack.com/services/T/B/x", "approval", "t", "d", acts)
    assert sl["blocks"][1]["elements"][0]["url"] == "https://p/#/action/x" and sl["blocks"][1]["elements"][0]["style"] == "primary"
    tm = n.payload("https://acme.webhook.office.com/webhookb2/x", "approval", "t", "d", acts)
    assert tm["attachments"][0]["content"]["actions"][0]["type"] == "Action.OpenUrl"
    assert "[Aprovar](https://p/#/action/x)" in n.payload("https://discord.com/api/webhooks/1/x", "approval", "t", "d", acts)["content"]
    assert n.payload("https://exemplo.com/hook", "approval", "t", "d", acts)["actions"] == acts


def test_whatsapp_and_webhook_delivery(panel, admin):
    calls = []
    panel.notifier.sync = True
    panel.notifier.opener = lambda req: calls.append((req.full_url, json.loads(req.data), dict(req.headers)))
    panel.notify_configure(admin, {"webhook": "https://hooks.slack.com/services/T/B/x\nhttps://exemplo.com/h", "whatsapp": {"phone_id": "1234567", "token": "EAAB-token", "to": "5581999990000"}})
    panel.notifier.send("deploy.success", "Publicação ok", "texto", actions=[{"label": "Voltar", "url": "https://p/#/action/y"}])
    urls = [c[0] for c in calls]
    assert "https://hooks.slack.com/services/T/B/x" in urls and "https://exemplo.com/h" in urls and "https://graph.facebook.com/v20.0/1234567/messages" in urls
    wa = [c for c in calls if "graph.facebook" in c[0]][0]
    assert wa[1]["to"] == "5581999990000" and "https://p/#/action/y" in wa[1]["text"]["body"] and wa[2]["Authorization"] == "Bearer EAAB-token"
    assert "EAAB-token" not in json.dumps(panel.notify_settings(admin))
    with pytest.raises(PanelError):
        panel.notify_configure(admin, {"whatsapp": {"to": "abc"}})


def test_action_links_approve_flow(panel, admin, repo):
    panel.db.set_setting("public_url", "https://painel.exemplo.com")
    sent = []
    panel.notifier.send = lambda ev, title, text="", actions=None, **kw: sent.append((ev, actions))
    panel.approval_timeout = 20
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("t", aid)
    for _ in range(100):
        if any(ev == "approval" for ev, _ in sent):          # o aviso sai logo depois de o pedido ficar pendente
            break
        time.sleep(0.1)
    acts = [a for ev, a in sent if ev == "approval"][0]
    assert [x["label"] for x in acts] == ["Aprovar", "Rejeitar", "Abrir no painel"] and all(x["url"].startswith("https://painel.exemplo.com/#/") for x in acts)
    tok = acts[0]["url"].split("/#/action/")[1]
    viewer = admin | {"role": "viewer"}
    info = panel.action_preview(viewer, tok)
    assert info["can"] is False and "perfil" in info["reason"]
    with pytest.raises(PanelError):
        panel.action_execute(viewer, tok)
    with pytest.raises(PanelError):
        panel.action_preview(admin, tok[:-3] + "AAA")           # assinatura adulterada
    assert panel.action_preview(admin, tok)["can"] is True       # abrir/visualizar não executa nada
    assert panel.db.one("SELECT approval FROM deployments WHERE id=?", (did,))["approval"] == "pending"
    assert panel.action_execute(admin, tok)["ok"]
    assert panel.wait_idle(30)
    assert panel.deployment_view(did)["status"] == "success"
    with pytest.raises(PanelError):
        panel.action_execute(admin, tok)                          # uso único


def test_action_link_rollback_and_expiry(panel, admin, repo, monkeypatch):
    panel.db.set_setting("public_url", "https://p.exemplo.com")
    aid = new_app(panel, admin, repo)
    v1 = deploy(panel, aid)
    repo.commit("v2")
    v2 = deploy(panel, aid)
    acts = panel.notify_actions(aid, v2["id"], "deploy.success")
    tok = acts[0]["url"].split("/#/action/")[1]
    pv = panel.action_preview(admin, tok)
    assert pv["can"] and pv["target"] == v1["id"] and any(c["level"] == "ok" for c in pv["checks"])
    res = panel.action_execute(admin, tok)
    assert panel.wait_idle(30) and panel.deployment_view(res["deployment"])["trigger"] == "rollback"
    old = panel.action_token("rollback", aid, v2["id"], ttl=-5)
    with pytest.raises(PanelError) as e:
        panel.action_preview(admin, old)
    assert e.value.status == 410
    panel.db.set_setting("public_url", "")
    assert panel.notify_actions(aid, v2["id"], "deploy.success") == []   # sem URL pública, sem botões


# ------------------------------------------------------------------ cron e workers
def test_cron_expression():
    c = jobs.parse("*/15 3 * * 1-5")
    assert jobs.matches(c, datetime(2026, 12, 14, 3, 30)) and not jobs.matches(c, datetime(2026, 12, 13, 3, 30)) and not jobs.matches(c, datetime(2026, 12, 14, 3, 10))
    assert jobs.matches(jobs.parse("@daily"), datetime(2026, 1, 1, 0, 0))
    assert jobs.matches(jobs.parse("0 0 13 * 0"), datetime(2026, 12, 13, 0, 0))     # dia 13 OU domingo
    assert [r.hour for r in jobs.next_runs("0 */6 * * *", datetime(2026, 1, 1, 1, 0), 3)] == [6, 12, 18]
    for bad in ("* * *", "61 * * * *", "x * * * *", "*/0 * * * *", "1-70 * * * *"):
        with pytest.raises(jobs.CronError):
            jobs.parse(bad)
    assert jobs.describe("0 3 * * *") == "todo dia às 03:00"


def test_cron_app_validation_and_run(panel, admin, repo, engine):
    with pytest.raises(PanelError):
        new_app(panel, admin, repo, name="job-x", kind="cron")                              # sem agendamento/comando
    with pytest.raises(PanelError):
        new_app(panel, admin, repo, name="job-x", kind="cron", schedule="* * *", run_command="echo")
    aid = new_app(panel, admin, repo, name="relatorio", kind="cron", schedule="* * * * *", run_command="python gerar.py")
    with pytest.raises(PanelError):
        panel.run_job(aid, "manual")                                                          # ainda sem publicar
    d = deploy(panel, aid)
    st = stages(d)
    assert d["status"] == "success" and st["candidate"] == "skipped" and st["deploy"] == "success" and st["smoke"] == "success"
    assert not [c for c in engine.containers if "relatorio" in c]                             # cron não deixa container rodando
    rid = panel.run_job(aid, "manual", admin, wait=True)
    time.sleep(0.3)
    assert panel.job_run_log(rid)["status"] == "success"
    assert ("release", d["image"], "python gerar.py") in engine.history
    # falha gera alerta
    engine.release_fail.add("python gerar.py")
    rid = panel.run_job(aid, "manual", admin, wait=True)
    time.sleep(0.3)
    assert panel.job_run_log(rid)["status"] == "failed"
    assert any(a["key"] == f"job.failed:{aid}" for a in panel.alerts()["active"])
    engine.release_fail.clear()
    panel.run_job(aid, "manual", admin, wait=True)
    time.sleep(0.3)
    assert not any(a["key"] == f"job.failed:{aid}" for a in panel.alerts()["active"])
    assert panel.job_runs(aid)["next"] and len(panel.job_runs(aid)["runs"]) == 3


def test_cron_tick_fires_once_per_minute(panel, admin, repo):
    aid = new_app(panel, admin, repo, name="tick", kind="cron", schedule="30 4 * * *", run_command="echo oi")
    deploy(panel, aid)
    t = datetime(2026, 12, 14, 4, 30, 5)
    assert panel.cron_tick(t) and panel.wait_idle(10)
    assert panel.cron_tick(t.replace(second=40)) == []                                       # mesmo minuto: não repete
    assert panel.cron_tick(datetime(2026, 12, 14, 4, 31)) == []                              # não bate o horário
    assert len(panel.job_runs(aid)["runs"]) == 1 and panel.job_runs(aid)["runs"][0]["trigger"] == "schedule"


def test_worker_has_no_port_or_http_and_failing_worker_is_blocked(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, name="fila", kind="worker", run_command="node worker.js", replicas=2)
    panel.worker_grace = 0.05
    d = deploy(panel, aid)
    assert d["status"] == "success", d["note"]
    c = engine.containers["tb-fila"]
    assert c["port"] == 0 and c["command"] == "node worker.js" and "tb-fila-r1" in engine.containers
    assert panel.engine.status("tb-fila") == "running"
    panel.sample_once()
    s = panel.db.one("SELECT healthy,up,total FROM samples WHERE app_id=? ORDER BY ts DESC", (aid,))
    assert s["healthy"] == 1 and s["up"] == 2 and s["total"] == 2
    with pytest.raises(PanelError):
        panel.update_app(admin, aid, {"domain": "fila.exemplo.com.br"})                       # worker não tem HTTP
    repo.commit("worker quebra", BREAK="1")
    bad = deploy(panel, aid)
    assert bad["status"] == "failed" and "Candidato" in bad["note"] and "produção não foi alterada" in bad["note"]
    assert "encerrou" in [s for s in bad["stages"] if s["name"] == "candidate"][0]["log"]
    assert panel.get_app(aid)["current_deployment_id"] == d["id"]


# ------------------------------------------------------------------ canário e blue-green
RO = {"steps": [10, 50], "step_seconds": 0, "probes": 6, "max_error_pct": 10, "max_latency_ms": 5000, "hold_seconds": 0}


def test_rollout_config_validation(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    for bad in ({"steps": [0]}, {"steps": [50, 10]}, {"steps": [100]}, {"probes": 1}, {"max_error_pct": 200}, {"steps": "x"}):
        with pytest.raises(PanelError):
            panel.update_app(admin, aid, {"strategy": "canary", "rollout": bad})
    with pytest.raises(PanelError):
        panel.update_app(admin, aid, {"strategy": "azul"})
    panel.update_app(admin, aid, {"strategy": "canary", "rollout": RO})
    assert panel.get_app(aid)["strategy"] == "canary" and panel.app_view(panel.get_app(aid))["rollout"]["steps"] == [10, 50]
    with pytest.raises(PanelError):
        new_app(panel, admin, repo, name="w2", kind="worker", run_command="x", strategy="canary")


def test_canary_promotes_when_metrics_are_good(panel, admin, repo, monkeypatch):
    calls = []
    orig = panel.set_traffic
    monkeypatch.setattr(panel, "set_traffic", lambda *a, **k: (calls.append((a[1], a[2] if len(a) > 2 else None, k)), orig(*a, **k))[1])
    aid = new_app(panel, admin, repo, strategy="canary", rollout=RO, domain="app.localhost")
    panel.db.set_setting("proxy_enabled", "1")
    first = deploy(panel, aid)
    assert stages(first)["canary"] == "skipped"                                              # primeira versão: sem o que comparar
    repo.commit("v2")
    d = deploy(panel, aid)
    assert d["status"] == "success" and stages(d)["canary"] == "success", d["note"]
    steps = panel.rollout_view(d["id"])
    assert [s["weight"] for s in steps] == [10, 50] and all(s["ok"] for s in steps) and steps[0]["probes"] == 6
    pcts = [c[1] for c in calls if c[1]]
    assert pcts == [10, 50] and calls[-1][0] is None                                         # sobe 10% → 50% e termina devolvendo 100%
    assert "tb-demo-app-canary" not in panel.engine.containers                               # container temporário removido
    assert panel.traffic == {} or not panel.traffic.get(aid)


def test_canary_blocks_bad_version_and_keeps_production(panel, admin, repo):
    aid = new_app(panel, admin, repo, strategy="canary", rollout=RO)
    v1 = deploy(panel, aid)
    panel.update_app(admin, aid, {"rollout": {**RO, "probe_path": "/rota-que-da-404"}})   # health check passa, mas a rota medida erra
    repo.commit("v2 ruim só sob tráfego")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["canary"] == "failed" and "produção" in d["note"]
    assert stages(d)["deploy"] in ("skipped", "pending")
    assert panel.get_app(aid)["current_deployment_id"] == v1["id"]
    assert panel.rollout_view(d["id"])[0]["ok"] == 0
    assert d["diagnosis"]["matched"] == "canary" and "taxa de erro" in d["note"] or "taxa de erro" in " ".join(s["log"] for s in d["stages"])
    assert "tb-demo-app-canary" not in panel.engine.containers


def test_bluegreen_switches_all_traffic_then_replaces(panel, admin, repo, monkeypatch):
    calls = []
    orig = panel.set_traffic
    monkeypatch.setattr(panel, "set_traffic", lambda *a, **k: (calls.append((a[1], k)), orig(*a, **k))[1])
    aid = new_app(panel, admin, repo, strategy="bluegreen", rollout=RO, replicas=2, domain="app.localhost")
    panel.db.set_setting("proxy_enabled", "1")
    deploy(panel, aid)
    repo.commit("v2")
    d = deploy(panel, aid)
    assert d["status"] == "success" and stages(d)["bluegreen"] == "success", d["note"]
    sw = [c for c in calls if c[0] and len(c[0]) == 2]
    assert sw and sw[0][1].get("only_extras") is True                                         # 2 containers verdes recebem 100%
    assert not [n for n in panel.engine.containers if "green" in n]
    caddy = panel.engine.shared["proxy"]["caddyfile"]
    assert "weighted_round_robin" not in caddy                                               # no fim, volta ao normal


def test_proxy_renders_weights(panel):
    from panel import proxy
    txt = proxy.render([{"domain": "a.localhost", "upstreams": ["tb-a:3000", "tb-a-canary:3000"], "health_path": "/h", "weights": [90, 10]}])
    assert "lb_policy weighted_round_robin 90 10" in txt
    assert "round_robin\n" in proxy.render([{"domain": "a.localhost", "upstreams": ["tb-a:3000"], "health_path": "/h"}])
    bad = proxy.render([{"domain": "a.localhost", "upstreams": ["tb-a:3000"], "health_path": "/h", "weights": [1, 2]}])
    assert "weighted" not in bad


def test_rollback_skips_rollout_stage(panel, admin, repo):
    aid = new_app(panel, admin, repo, strategy="canary", rollout=RO)
    deploy(panel, aid)
    repo.commit("v2")
    deploy(panel, aid)
    did = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "success" and stages(d)["canary"] == "skipped"
