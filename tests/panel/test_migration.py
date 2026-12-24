"""Ambiente de migração para a AWS: SigV4, trava contra AWS real, plano, execução, verificação, reversão e relatório (emulador em memória)."""
import datetime as dt
import hashlib
import json
import time

import pytest

from helpers import ADMIN_PW, new_app, deploy
from panel import aws
from panel.simulated_aws import SimulatedAws
from test_hardening import req, serve


# ------------------------------------------------------------------ assinatura e travas
def test_sigv4_matches_aws_documented_vector():
    h = aws.sign("GET", "https://iam.amazonaws.com/?Action=ListUsers&Version=2010-05-08", {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}, b"",
                 "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "us-east-1", "iam", dt.datetime(2015, 8, 30, 12, 36, 0, tzinfo=dt.timezone.utc), content_sha=False)
    assert h["Authorization"].endswith("Signature=5d672d79c15b13162d9279b0855cfba6789a8edb4c82c400e06b5924a6f2b5d7")


@pytest.mark.parametrize("url", ["https://s3.sa-east-1.amazonaws.com", "http://iam.amazonaws.com", "http://8.8.8.8:4566", "ftp://localhost", ""])
def test_endpoint_guard_refuses_real_aws_and_public_hosts(url):
    with pytest.raises(aws.AwsError):
        aws.check_endpoint(url)


def test_endpoint_guard_accepts_local():
    assert aws.check_endpoint("http://localhost:4566/") == "http://localhost:4566"
    assert aws.check_endpoint("http://10.1.2.3:4566") == "http://10.1.2.3:4566"


def test_wrong_credentials_are_rejected_by_emulator():
    em = SimulatedAws().start()
    try:
        with pytest.raises(aws.AwsError) as e:
            aws.Aws(em.endpoint, secret="outra").ping()
        assert "SignatureDoesNotMatch" in str(e.value)
    finally:
        em.stop()


# ------------------------------------------------------------------ cenário
@pytest.fixture
def em():
    e = SimulatedAws().start()
    yield e
    e.stop()


@pytest.fixture
def world(panel, admin, repo, em):
    web = new_app(panel, admin, repo, name="loja", domain="loja.exemplo.com.br")
    api_ = new_app(panel, admin, repo, name="api-pedidos")
    panel.set_env(admin, web, [{"key": "STRIPE_KEY", "value": "sk_live_SEGREDO_123", "secret": True}, {"key": "LOG_LEVEL", "value": "info", "secret": False}])
    panel.update_app(admin, web, {"replicas": 2})
    deploy(panel, web)
    d = panel.create_database(admin, "pedidos", "postgres")
    did = d["id"] if isinstance(d, dict) else d
    panel.create_database(admin, "cache", "redis")
    panel.backup_database(admin, did)
    panel.migration_settings_set(admin, {"endpoint": em.endpoint, "prefix": "tb", "region": "sa-east-1"})
    return {"web": web, "api": api_, "db": did}


def run_all(panel, admin, rid):
    panel.migration_execute(admin, rid)
    assert panel.migration_wait(rid, 60)
    return panel.migration_view(rid)


def by_ref(v, ref):
    return next(s for s in v["steps"] if s["ref"] == ref)


def test_settings_validation(panel, admin, em):
    for bad in ({"endpoint": "https://s3.amazonaws.com"}, {"region": "brasil"}, {"prefix": "Maiúscula!"}):
        with pytest.raises(Exception):
            panel.migration_settings_set(admin, bad)
    assert panel.migration_settings_set(admin, {"endpoint": em.endpoint})["endpoint"] == em.endpoint


def test_probe_reports_supported_and_unsupported_services(panel, admin, em, world):
    p = panel.migration_probe(admin)
    assert p["connected"] and all(v == "ok" for v in p["services"].values()) and len(p["services"]) == 8
    em.unsupported.add("ecs")
    em.unsupported.add("rds")
    p = panel.migration_probe(admin)
    assert p["services"]["ecs"] == "nao_suportado" and p["services"]["rds"] == "nao_suportado" and p["services"]["s3"] == "ok"
    panel.migration_settings_set(admin, {"endpoint": "http://127.0.0.1:1"})
    assert not panel.migration_probe(admin)["connected"]


def test_inventory_and_plan_cover_every_platform_service(panel, admin, world):
    inv = panel.migration_inventory(admin)
    assert {a["slug"] for a in inv["apps"]} == {"loja", "api-pedidos"} and {d["engine"] for d in inv["databases"]} == {"postgres", "redis"}
    assert any(m["service"].startswith("Cron") and m["mode"] == "manual" for m in inv["mapping"])
    v = panel.migration_plan(admin, {"name": "teste"})
    refs = {s["ref"] for s in v["steps"]}
    assert {"s3:bucket", "ecr:loja", "ecr:api-pedidos", "secret:app:loja", "ssm:app:loja", "ecs:cluster", "ecs:app:loja", "ecs:app:api-pedidos", "rds:pedidos",
            "secret:db:pedidos", "r53:zone:exemplo.com.br", "r53:rec:loja.exemplo.com.br", "logs:loja", "manual:redis:cache"} <= refs
    assert v["status"] == "planejado" and by_ref(v, "manual:redis:cache")["status"] == "manual"
    assert not any("SEGREDO" in json.dumps(s) for s in v["steps"])             # o plano nunca carrega valores secretos
    assert "secret:app:api-pedidos" not in refs                                # sem variáveis secretas, sem segredo


def test_execute_verify_report_and_state_in_emulator(panel, admin, world, em):
    rid = panel.migration_plan(admin, {})["id"]
    v = run_all(panel, admin, rid)
    assert v["status"] == "concluido", v["summary"]
    assert by_ref(v, "ecs:app:loja")["status"] == "ok" and "2 tarefa(s)" in by_ref(v, "ecs:app:loja")["detail"]
    # estado real no emulador
    assert "tb-backups" in em.s3 and len(em.s3["tb-backups"]) >= 1
    assert json.loads(em.secrets["tb/apps/loja/env"]) == {"STRIPE_KEY": "sk_live_SEGREDO_123"}
    assert em.params["/tb/apps/loja/LOG_LEVEL"]["v"] == "info"
    assert "tb/loja" in em.ecr and em.ecr["tb/loja"]["immutable"] and em.ecr["tb/loja"]["scan"]
    assert em.rds["tb-pedidos"]["enc"] == "true" and em.rds["tb-pedidos"]["pw_set"] and "tb/databases/pedidos/rds-master" in em.secrets
    svc = em.ecs["services"][("tb", "loja")]
    assert svc["desiredCount"] == 2
    td = next(t for t in em.ecs["taskdefs"].values() if t["family"] == "tb-loja")
    cont = td["containerDefinitions"][0]
    assert any(s["name"] == "STRIPE_KEY" and "secretsmanager" in s["valueFrom"] for s in cont["secrets"]) and not any(e["name"] == "STRIPE_KEY" for e in cont["environment"])
    assert ("loja.exemplo.com.br", "CNAME") in next(iter(em.r53.values()))["records"] and "/tb/loja" in em.logs
    # nenhum segredo vazou para os detalhes das etapas
    assert "SEGREDO" not in json.dumps(v["steps"])
    # verificação
    v = panel.migration_verify(admin, rid)
    assert all(s["verify"] == "ok" for s in v["steps"] if s["status"] == "ok"), [(s["ref"], s["verify_detail"]) for s in v["steps"] if s["status"] == "ok" and s["verify"] != "ok"]
    # relatório
    rep = panel.migration_report(admin, rid)
    assert "Backups → S3" in rep and "loja.exemplo.com.br" in rep and "SEGREDO" not in rep
    acts = {r["action"] for r in panel.db.q("SELECT action FROM audit")}
    assert {"migracao.plano", "migracao.executou", "migracao.verificou", "migracao.relatorio"} <= acts


def test_verify_detects_tampering_and_deletion(panel, admin, world, em):
    rid = panel.migration_plan(admin, {})["id"]
    run_all(panel, admin, rid)
    em.secrets["tb/apps/loja/env"] = json.dumps({"STRIPE_KEY": "adulterado"})
    key = next(iter(em.s3["tb-backups"]))
    em.s3["tb-backups"][key]["data"] = b"corrompido"
    del em.ecr["tb/api-pedidos"]
    v = panel.migration_verify(admin, rid)
    assert by_ref(v, "secret:app:loja")["verify"] == "divergente"
    assert by_ref(v, [s["ref"] for s in v["steps"] if s["ref"].startswith("s3:backup")][0])["verify"] == "divergente"
    assert by_ref(v, "ecr:api-pedidos")["verify"] == "ausente"
    assert by_ref(v, "ecr:loja")["verify"] == "ok"


def test_unsupported_service_is_reported_not_fatal_and_dependents_skipped(panel, admin, world, em):
    em.unsupported.add("ecs")
    rid = panel.migration_plan(admin, {})["id"]
    v = run_all(panel, admin, rid)
    assert v["status"] == "concluido_com_ressalvas"
    assert by_ref(v, "ecs:cluster")["status"] == "nao_suportado" and by_ref(v, "ecs:app:loja")["status"] == "pulado"
    assert by_ref(v, "ecr:loja")["status"] == "ok" and by_ref(v, "s3:bucket")["status"] == "ok"


def test_failure_in_one_step_does_not_stop_others_and_run_can_be_retried(panel, admin, world, em):
    em.fail.add("rds:CreateDBInstance")
    rid = panel.migration_plan(admin, {})["id"]
    v = run_all(panel, admin, rid)
    assert v["status"] == "falhou" and by_ref(v, "rds:pedidos")["status"] == "erro" and by_ref(v, "ecs:app:loja")["status"] == "ok"
    em.fail.clear()
    em.rds.clear()
    em.secrets.pop("tb/databases/pedidos/rds-master", None)
    v = run_all(panel, admin, rid)       # repetir é idempotente
    assert v["status"] == "concluido" and by_ref(v, "rds:pedidos")["status"] == "ok"


def test_rollback_removes_everything_in_reverse_order(panel, admin, world, em):
    rid = panel.migration_plan(admin, {})["id"]
    run_all(panel, admin, rid)
    with pytest.raises(Exception):
        panel.migration_delete(admin, rid)            # há recursos no emulador
    v = panel.migration_rollback(admin, rid)
    assert v["status"] == "revertido"
    assert not (em.s3 or em.secrets or em.params or em.logs or em.ecr or em.rds or em.r53 or em.ecs["clusters"] or em.ecs["services"] or em.ecs["taskdefs"]), \
        {k: getattr(em, k) for k in ("s3", "secrets", "params", "logs", "ecr", "rds", "r53")}
    assert panel.migration_delete(admin, rid)["ok"]


def test_dry_run_creates_nothing(panel, admin, world, em):
    rid = panel.migration_plan(admin, {})["id"]
    panel.migration_execute(admin, rid, dry_run=True)
    panel.migration_wait(rid)
    v = panel.migration_view(rid)
    assert v["status"] == "ensaio_ok" and not em.s3 and not em.secrets and not em.ecr


def test_only_one_run_at_a_time_and_area_selection(panel, admin, world, em):
    v = panel.migration_plan(admin, {"areas": ["imagens"]})
    assert {s["area"] for s in v["steps"]} <= {"imagens", "manual"}
    rid = v["id"]
    run_all(panel, admin, rid)
    assert set(em.ecr) == {"tb/loja", "tb/api-pedidos"} and not em.s3


def test_big_backup_is_skipped_with_guidance(panel, admin, world, em):
    rid = panel.migration_plan(admin, {"max_backup_mb": 1, "areas": ["backups"]})["id"]
    b = panel.db.one("SELECT file FROM backups ORDER BY id DESC")
    with open(panel.cfg.backups_dir / b["file"], "ab") as f:
        f.write(b"0" * (2 * 1024 * 1024))
    v = run_all(panel, admin, rid)
    assert any(s["status"] == "pulado" and "multipart" in s["detail"] for s in v["steps"])


def test_permissions_and_http_flow(panel, admin, world, em):
    panel.create_user(admin, "dev3", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev3", "Senha-Dev-12345")[0])
    for fn in (lambda: panel.migration_plan(dev, {}), lambda: panel.migration_execute(dev, 1), lambda: panel.migration_settings_set(dev, {"prefix": "x1"})):
        with pytest.raises(Exception) as e:
            fn()
        assert e.value.status == 403
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        tok = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})[1]["token"]
        assert req(base, "/api/migration/probe", "POST", {}, token=tok)[1]["connected"]
        s, plan, _ = req(base, "/api/migration/plans", "POST", {"name": "http"}, token=tok)
        assert s == 200
        assert req(base, f"/api/migration/runs/{plan['id']}/execute", "POST", {}, token=tok)[0] == 200
        panel.migration_wait(plan["id"])
        assert req(base, f"/api/migration/runs/{plan['id']}", token=tok)[1]["status"] == "concluido"
        assert req(base, f"/api/migration/runs/{plan['id']}/verify", "POST", {}, token=tok)[0] == 200
        assert req(base, "/api/migration/settings", "PUT", {"endpoint": "https://x.amazonaws.com"}, token=tok)[0] == 400
    finally:
        srv.shutdown()


def test_second_run_adopts_existing_rds_without_touching_master_secret(panel, admin, em, world):
    """Duas migrações seguidas contra o mesmo emulador: a segunda não pode falhar nem trocar a senha mestra da instância já criada."""
    r1 = panel.migration_plan(admin, {"name": "primeira"})
    v1 = run_all(panel, admin, r1["id"])
    assert by_ref(v1, "rds:pedidos")["status"] == "ok"
    before = {k: v for k, v in em.secrets.items() if k.endswith("/rds-master")}
    assert before
    r2 = panel.migration_plan(admin, {"name": "segunda"})
    v2 = run_all(panel, admin, r2["id"])
    assert v2["status"] in ("concluido", "concluido_com_ressalvas"), v2["summary"]
    assert "já existia" in by_ref(v2, "rds:pedidos")["detail"]
    assert {k: v for k, v in em.secrets.items() if k.endswith("/rds-master")} == before          # senha mestra intacta
    panel.migration_rollback(admin, r2["id"])
    assert em.rds                                                                                  # a 2ª execução não criou, então não apaga a instância da 1ª


# ------------------------------------------------------------------ simulador do próprio painel e ensaio da virada
@pytest.fixture
def builtin(panel, admin, world):
    panel.migration_settings_set(admin, {"endpoint": ""})
    yield panel
    panel._aws_sim and panel._aws_sim.stop()


def test_builtin_simulator_runs_whole_migration_without_any_setup(builtin, admin):
    assert builtin.migration_settings()["builtin"] and builtin._aws_sim is None            # só liga quando alguém usa
    v = run_all(builtin, admin, builtin.migration_plan(admin)["id"])
    assert v["status"] == "concluido" and v["endpoint"] == "embutido"
    v = builtin.migration_verify(admin, v["id"])
    assert "0 divergente(s), 0 ausente(s)" in v["summary"]
    store = builtin.cfg.data_dir / "aws-sim"
    assert any(store.iterdir()) and store.stat().st_mode & 0o077 == 0
    with pytest.raises(aws.AwsError):                                                     # a chave é sorteada: outro programa da máquina não entra
        aws.Aws(builtin._aws_sim.endpoint).secret_get("tb/apps/loja/env")
    builtin.migration_rollback(admin, v["id"])
    assert not any(store.iterdir())


def test_builtin_simulator_is_empty_after_restart_and_run_goes_back_to_plan(builtin, admin):
    rid = run_all(builtin, admin, builtin.migration_plan(admin)["id"])["id"]
    builtin.migration_cutover(admin, rid)
    builtin._aws_sim.stop()
    builtin._migration_init()
    v = builtin.migration_view(rid)
    assert v["status"] == "planejado" and v["cutover"] is None and "reiniciado" in v["summary"] and "ok" not in v["counts"]
    assert run_all(builtin, admin, rid)["status"] == "concluido"


def test_cutover_rehearsal_success_failure_and_report(builtin, admin):
    rid = builtin.migration_plan(admin)["id"]
    with pytest.raises(Exception, match="até o fim"):
        builtin.migration_cutover(admin, rid)
    run_all(builtin, admin, rid)
    c = builtin.migration_cutover(admin, rid)["cutover"]
    titles = [s["title"] for s in c["steps"]]
    assert c["status"] == "ok" and c["warn"]                                              # o Redis pede atenção
    assert titles.index("Levar os dados de pedidos") < titles.index("Ligar as aplicações na AWS") < titles.index("Trocar o DNS") < titles.index("Liberar as gravações")
    assert next(s for s in c["steps"] if s["title"] == "Levar os dados de pedidos")["status"] == "ok"
    assert c["downtime"] == sum(s["seconds"] for s in c["steps"])
    assert builtin.migration_runs()[0]["cutover"] and "Ensaio da virada" in builtin.migration_report(admin, rid)
    c = builtin.migration_cutover(admin, rid, fail=True)["cutover"]
    assert c["status"] == "voltou" and [s["status"] for s in c["steps"]][-2:] == ["falhou", "voltou"]


def test_cutover_stops_before_dns_when_something_is_missing(builtin, admin):
    rid = run_all(builtin, admin, builtin.migration_plan(admin)["id"])["id"]
    builtin._aws_sim.ecs["services"].clear()
    c = builtin.migration_cutover(admin, rid)["cutover"]
    assert c["status"] == "interrompida" and "Trocar o DNS" not in [s["title"] for s in c["steps"]]
    assert c["steps"][-1]["status"] == "voltou"


def test_old_default_address_with_nothing_there_falls_back_to_the_builtin_simulator(builtin, admin, monkeypatch):
    """Quem usava a versão anterior ficou com http://localhost:4566 salvo; sem emulador lá, a simulação roda no painel."""
    def refused(*a, **k):
        raise ConnectionRefusedError(111, "Connection refused")
    builtin.migration_settings_set(admin, {"endpoint": "http://localhost:4566"})
    rid = builtin.migration_plan(admin)["id"]
    monkeypatch.setattr("panel.migration.socket.create_connection", refused)
    monkeypatch.setattr("panel.migration.awsmod.check_endpoint", lambda *a: None)
    builtin._aws_forget_old_default()
    monkeypatch.undo()
    v = run_all(builtin, admin, rid)
    assert v["status"] == "concluido" and v["endpoint"] == "embutido" and builtin.migration_settings()["builtin"]


def test_other_chosen_address_is_never_replaced(builtin, admin):
    builtin.migration_settings_set(admin, {"endpoint": "http://127.0.0.1:45999"})
    builtin._aws_forget_old_default()
    assert builtin.migration_settings()["endpoint"] == "http://127.0.0.1:45999"
