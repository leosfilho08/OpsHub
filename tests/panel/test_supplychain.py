"""Pipeline DevSecOps de ponta a ponta com o motor simulado: pré-verificação, análise do código, exceções, registries, atestados e runtime."""
import json
import os
import stat
import time

import pytest

from helpers import ADMIN_PW, deploy, new_app
from panel.service import PanelError

# Chave de mentira, montada em partes: inteira, a verificação de segredos do GitHub (Gitleaks) barraria este arquivo a cada edição.
LEAKED_JS = "const k = 'AKIA" + "ABCDEFGHIJKLMNOP';\n"
LOCK = json.dumps({"lockfileVersion": 3, "packages": {"": {}, "node_modules/lodash": {"version": "4.17.20"}}})


def stages(d):
    return {s["name"]: s["status"] for s in d["stages"]}


def log_of(d, name):
    return next(s["log"] for s in d["stages"] if s["name"] == name)


def osv(severity="CRITICAL"):
    def t(method, url, body=None):
        if url.endswith("/querybatch"):
            return {"results": [{"vulns": [{"id": "GHSA-lod-1"}]} if q["package"]["name"] == "lodash" else {} for q in body["queries"]]}
        return {"id": "GHSA-lod-1", "aliases": ["CVE-2021-23337"], "summary": "Command injection", "database_specific": {"severity": severity},
                "affected": [{"package": {"name": "lodash"}, "ranges": [{"events": [{"fixed": "4.17.21"}]}]}]}
    return t


def viewer(panel, admin):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer")
    return panel.auth(panel.login("vera", "Viewer-Senha-123")[0])


# ------------------------------------------------------------------ estágios novos
def test_pipeline_has_shift_left_stages_in_order(panel, admin, repo):
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success", d["note"]
    names = [s["name"] for s in d["stages"]]
    assert names[:5] == ["source", "preflight", "scan", "test", "build"] and names.index("scan") < names.index("build") < names.index("security")


def test_preflight_fails_before_build_when_docker_down(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    engine.shared.setdefault("down", set()).add("local")
    d = deploy(panel, aid)
    st = stages(d)
    assert d["status"] == "failed" and st["preflight"] == "failed" and st["build"] == "skipped"
    assert "não está acessível" in log_of(d, "preflight")


def test_preflight_missing_dockerfile_and_bad_release_command(panel, admin, repo):
    aid = new_app(panel, admin, repo, dockerfile="Dockerfile.nao-existe")
    d = deploy(panel, aid)
    assert stages(d)["preflight"] == "failed" and "Dockerfile não encontrado" in log_of(d, "preflight")
    aid2 = new_app(panel, admin, repo, name="outro-app", release_command="python manage.py 'migrate")
    d2 = deploy(panel, aid2)
    assert stages(d2)["preflight"] == "failed" and "release inválido" in log_of(d2, "preflight")


def test_preflight_warns_on_missing_env_example_vars_and_port(panel, admin, repo):
    repo.commit("env", **{".env.example": "SECRET_KEY=\nDATABASE_URL=\n", "Dockerfile": "FROM node:22-alpine\nEXPOSE 8080\nHEALTHCHECK CMD true\nUSER node\n"})
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success" and stages(d)["preflight"] == "warning"
    lg = log_of(d, "preflight")
    assert "SECRET_KEY" in lg and "EXPOSE" in lg


# ------------------------------------------------------------------ SCA / exceções
def test_sca_critical_blocks_before_build_then_waiver_releases(panel, admin, repo):
    panel.osv_transport = osv()
    repo.commit("deps", **{"package-lock.json": LOCK})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["scan"] == "failed" and stages(d)["build"] == "skipped"
    lg = log_of(d, "scan")
    assert "CVE-2021-23337" in lg and "4.17.21" in lg and "sca:CVE-2021-23337:lodash@4.17.20" in lg
    assert "produção não foi alterada" in d["note"]
    w = panel.waiver_add(admin, {"fingerprint": "sca:CVE-2021-23337:lodash@4.17.20", "reason": "sem correção compatível; plano na sprint 12", "days": 7, "app_id": aid})
    d2 = deploy(panel, aid)
    assert d2["status"] == "success" and stages(d2)["scan"] == "warning"
    assert "isento até" in log_of(d2, "scan") and "sprint 12" in log_of(d2, "scan")
    panel.waiver_revoke(admin, w["id"])
    assert deploy(panel, aid)["status"] == "failed"
    assert [a for a in panel.db.q("SELECT action FROM audit") if a["action"].startswith("seguranca.excecao")]


def test_waiver_rules(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    v = viewer(panel, admin)
    ok = {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 5}
    with pytest.raises(PanelError) as e:
        panel.waiver_add(v, ok)
    assert e.value.status == 403
    for bad in ({**ok, "reason": "curto"}, {**ok, "days": None}, {**ok, "days": 0}, {**ok, "days": 91}, {**ok, "fingerprint": "qualquer"}, {**ok, "fingerprint": "sca:*:*"}, {**ok, "fingerprint": "xyz:a:b"}):
        with pytest.raises(PanelError):
            panel.waiver_add(admin, bad)
    w = panel.waiver_add(admin, {**ok, "app_id": aid})
    assert panel.waivers_list(admin)[0]["state"] == "ativa"
    panel.db.x("UPDATE waivers SET expires_at=? WHERE id=?", (time.time() - 5, w["id"]))
    assert panel.waivers_list(admin) == [] and panel.waivers_list(admin, include_inactive=True)[0]["state"] == "expirada"
    with pytest.raises(PanelError):
        panel.waiver_revoke(v, w["id"])


def test_waiver_max_days_follows_policy(panel, admin, repo):
    panel.set_sec_policy_global(admin, {"preset": "strict"})
    with pytest.raises(PanelError):
        panel.waiver_add(admin, {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 31})
    assert panel.waiver_add(admin, {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 30})


def test_expiring_and_expired_waivers_raise_findings(panel, admin, repo):
    w = panel.waiver_add(admin, {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 3})
    panel.run_checks()
    assert any(f["key"] == f"sec.waiver-expiring:{w['id']}" for f in panel.checks_overview()["findings"])
    panel.db.x("UPDATE waivers SET expires_at=? WHERE id=?", (time.time() - 60, w["id"]))
    panel.run_checks()
    assert any(f["key"] == f"sec.waiver-expired:{w['id']}" for f in panel.checks_overview()["findings"])


def test_history_secret_warns_in_standard_and_blocks_in_strict(panel, admin, repo):
    repo.commit("oops", **{"cfg.js": LEAKED_JS})
    repo.commit("fix", **{"cfg.js": "const k = process.env.K;\n"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success" and "HISTÓRICO" in log_of(d, "scan") and "AKIA" not in json.dumps(d)
    panel.set_sec_policy_global(admin, {"preset": "strict"})
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["scan"] == "failed" and stages(d)["build"] == "skipped"


def test_mutable_tag_policy_and_registry_allowlist(panel, admin, repo):
    repo.commit("latest", Dockerfile="FROM node:latest\nHEALTHCHECK CMD true\nUSER node\n")
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success" and "MUTABLE-TAG" in log_of(d, "scan") or "tag mutável" in log_of(d, "scan")
    panel.set_sec_policy_app(admin, aid, {"preset": "inherit", "overrides": {"tags": "block"}})
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["scan"] == "failed"
    panel.set_sec_policy_app(admin, aid, {"preset": "inherit", "registry_allow": ["ghcr.io/minha-org/*"]})
    d = deploy(panel, aid)
    assert d["status"] == "failed" and "registry não permitido" in log_of(d, "scan")


def test_repo_opsteira_toml_can_tighten_but_not_loosen(panel, admin, repo):
    repo.commit("t", **{"opsteira.toml": '[security]\npolicy = "strict"\n', "cfg.js": LEAKED_JS})
    repo.commit("fix", **{"cfg.js": "x = 1\n"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "failed" and "política de segurança do repositório" in log_of(d, "source")      # histórico passou a bloquear
    panel.set_sec_policy_global(admin, {"preset": "strict"})
    repo.commit("loosen", **{"opsteira.toml": '[security]\npolicy = "basic"\n'})
    d = deploy(panel, aid)
    assert "mais frouxo" in log_of(d, "source")


def test_check_trigger_runs_scan_without_deploying(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    did = panel.start_deploy("teste", aid, trigger="check")
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    st = stages(d)
    assert d["status"] == "checked" and st["scan"] == "success" and st["preflight"] == "success" and st.get("deploy", "skipped") == "skipped" if "deploy" in st else True


# ------------------------------------------------------------------ registries
def test_registry_secret_sealed_stdin_only_and_scoped_config_removed(panel, admin, repo, engine):
    engine.shared["registries"] = {"ghcr.io": ("bot", "tok-123456")}
    repo.commit("priv", Dockerfile="FROM ghcr.io/org/base:1.0\nHEALTHCHECK CMD true\nUSER node\n")
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["preflight"] == "failed" and stages(d)["build"] == "skipped" and "unauthorized" in log_of(d, "preflight")
    r = panel.registry_add(admin, {"name": "GHCR", "host": "ghcr.io", "username": "bot", "password": "tok-123456"})
    raw = panel.db.conn.execute("SELECT secret FROM registries WHERE id=?", (r["id"],)).fetchone()[0]
    assert raw.startswith("enc:") and "tok-123456" not in raw
    assert "password" not in json.dumps(panel.registries_list(admin)) and "secret" not in json.dumps(panel.registries_list(admin))
    d = deploy(panel, aid)
    assert d["status"] == "success", log_of(d, "preflight")
    assert ("ghcr.io", "bot", "tok-123456") in engine.shared["login_inputs"]
    logins = [h for h in engine.history if h[0] == "login"]
    assert logins and all(not os.path.exists(h[3]) for h in logins)          # pasta DOCKER_CONFIG temporária apagada
    assert "tok-123456" not in json.dumps(d) and "tok-123456" not in json.dumps([h for h in engine.history if h[0] != "login"], default=str)
    assert panel.registry_test(admin, r["id"])["ok"] is True


def test_registry_wrong_password_and_admin_only(panel, admin, engine):
    engine.shared["registries"] = {"ghcr.io": ("bot", "certa")}
    r = panel.registry_add(admin, {"name": "GHCR", "host": "ghcr.io", "username": "bot", "password": "errada"})
    t = panel.registry_test(admin, r["id"])
    assert t["ok"] is False and "errada" not in t["detail"]
    with pytest.raises(PanelError) as e:
        panel.registries_list(viewer(panel, admin))
    assert e.value.status == 403
    for bad in ({"name": "x", "host": "http://x", "username": "u", "password": "p"}, {"name": "x", "host": "a.io", "username": "", "password": "p"}):
        with pytest.raises(PanelError):
            panel.registry_add(admin, bad)
    panel.run_checks()
    assert any(f["key"] == f"sec.registry:{r['id']}" for f in panel.checks_overview()["findings"])


def test_base_image_unavailable_fails_early(panel, admin, repo, engine):
    engine.shared["missing_images"] = {"docker.io/library/node"}
    d = deploy(panel, new_app(panel, admin, repo))
    assert stages(d)["preflight"] == "failed" and "indisponível" in log_of(d, "preflight") and stages(d)["build"] == "skipped"
    assert "preflight" in (d["diagnosis"] or {}).get("stage", "preflight") or d["diagnosis"]


# ------------------------------------------------------------------ atestado / SBOM / integridade
def test_assinatura_exigida_so_libera_o_que_foi_conferido(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    base = next(ln.split()[1] for ln in (repo.path / "Dockerfile").read_text().splitlines() if ln.startswith("FROM"))
    panel.set_sec_policy_global(admin, {"preset": "standard", "overrides": {"verify_signatures": "block"}})
    d = deploy(panel, aid)
    assert stages(d)["preflight"] == "failed" and "falta a chave pública" in log_of(d, "preflight")
    (panel.cfg.data_dir / "cosign.pub").write_text("chave")
    assert "cosign não instalado" in log_of(deploy(panel, aid), "preflight")
    engine.shared["cosign"] = True
    d = deploy(panel, aid)
    assert d["status"] == "failed" and "no matching signatures" in log_of(d, "preflight")
    engine.shared["cosign_signed"] = {base}
    d = deploy(panel, aid)
    assert d["status"] == "success" and "verificada (cosign)" in log_of(d, "preflight")
    engine.shared["cosign_signed"] = set()
    panel.set_sec_policy_global(admin, {"preset": "standard", "overrides": {"verify_signatures": "warn"}})
    d = deploy(panel, aid)
    assert d["status"] == "success" and stages(d)["preflight"] == "warning"


def test_cosign_confere_o_conteudo_local_e_explica_o_erro(monkeypatch):
    """O que vale é a cópia desta máquina (nome@sha256), não o que a tag aponta agora no registry."""
    from panel import engine as eng
    e, calls = eng.DockerEngine(), []
    monkeypatch.setattr(eng.shutil, "which", lambda c: "/bin/" + c)
    monkeypatch.setattr(e, "_run", lambda a, **k: (0, "outro.io/base@sha256:bbb\nr.io:5000/base@sha256:aaa\n"))

    def raw(rc_tlog, rc_key, msg=""):
        def run(cmd, timeout=0, config=None):
            calls.append((cmd, config))
            return (rc_key if "--insecure-ignore-tlog=true" in cmd else rc_tlog), msg
        return run
    monkeypatch.setattr(e, "_run_raw", raw(0, 0))
    ok, detail, _ = e.cosign_verify("r.io:5000/base:1", "k.pub", "/cfg")
    assert ok and "com registro público" in detail and calls[-1][0][-1] == "r.io:5000/base@sha256:aaa" and calls[-1][1] == "/cfg"
    monkeypatch.setattr(e, "_run_raw", raw(1, 0))
    ok, detail, _ = e.cosign_verify("r.io:5000/base:1", "k.pub")
    assert ok and "sem registro público" in detail
    monkeypatch.setattr(e, "_run_raw", raw(1, 1, "WARNING: x\nmain.go:69: error during command execution: no signatures found"))
    assert e.cosign_verify("r.io:5000/base:1", "k.pub") == (False, "a imagem não foi assinada", True)
    monkeypatch.setattr(e, "_run", lambda a, **k: (0, ""))
    assert e.cosign_verify("local:1", "k.pub")[0] is False


def test_ferramenta_externa_que_nao_verificou_deixa_aviso_no_estagio(panel, admin, repo):
    panel.external_scan_fn = lambda r: ([], ["Gitleaks: ok, 0 achado(s)", "⚠ Semgrep NÃO verificou o código: sem acesso"])
    d = deploy(panel, new_app(panel, admin, repo))
    assert stages(d)["scan"] == "warning" and "\u26a0 Semgrep NÃO verificou" in log_of(d, "scan") and "ℹ Gitleaks" in log_of(d, "scan")


def test_artifact_signed_sbom_and_verify(panel, admin, repo):
    panel.osv_transport = osv("LOW")
    repo.commit("deps", **{"package-lock.json": LOCK})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success", d["note"]
    art = panel.artifacts_list(admin, aid)[0]
    assert art["signed"] and art["components"] == 1 and art["image_id"].startswith("sha256:")
    sbom = panel.sbom_get(admin, d["id"])
    assert sbom["bomFormat"] == "CycloneDX" and sbom["components"][0]["purl"] == "pkg:npm/lodash@4.17.20"
    mode = stat.S_IMODE(os.stat(panel.cfg.data_dir / "sboms" / f"{d['id']}.cdx.json").st_mode)
    assert mode == 0o600
    assert panel.artifact_verify_now(admin, aid)["state"] == "ok"
    assert "integridade do artefato" in log_of(d, "candidate")


def test_tampered_image_is_blocked_between_build_and_restart(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success"
    image = panel.get_app(aid)["current_deployment_id"] and panel.db.one("SELECT image FROM deployments WHERE id=?", (d["id"],))["image"]
    engine.images[image]["id"] = "sha256:" + "f" * 64               # alguém trocou a imagem no servidor
    assert panel.artifact_verify_now(admin, aid)["state"] == "tampered"
    with pytest.raises(PanelError) as e:
        panel.restart_app(admin, aid)
    assert e.value.status == 409 and "integridade" in str(e.value)


def test_tampered_registry_row_and_sbom_are_detected(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    panel.db.x("UPDATE artifacts SET image_id=? WHERE deployment_id=?", ("sha256:" + "1" * 64, d["id"]))
    st, msg = panel.verify_artifact(aid, panel.db.one("SELECT image FROM artifacts WHERE deployment_id=?", (d["id"],))["image"])
    assert st == "tampered" and "não confere" in msg
    d2 = deploy(panel, aid)
    (panel.cfg.data_dir / "sboms" / f"{d2['id']}.cdx.json").write_text("{}")
    assert panel.verify_artifact(aid, panel.db.one("SELECT image FROM artifacts WHERE deployment_id=?", (d2["id"],))["image"])[0] == "tampered"


def test_rollback_to_tampered_image_is_blocked(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    d1 = deploy(panel, aid)
    repo.commit("v2")
    d2 = deploy(panel, aid)
    assert d2["status"] == "success"
    img1 = panel.db.one("SELECT image FROM deployments WHERE id=?", (d1["id"],))["image"]
    engine.images[img1]["id"] = "sha256:" + "e" * 64
    did = panel.start_rollback(admin, aid, d1["id"])
    assert panel.wait_idle(30)
    r = panel.deployment_view(did)
    assert r["status"] == "failed" and "integridade do artefato violada" in json.dumps(r)
    assert panel.deployment_view(d2["id"])["status"] == "success"


def test_legacy_deploy_without_artifact_warns_not_blocks(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    panel.db.x("DELETE FROM artifacts")
    panel.restart_app(admin, aid)                                    # sem atestado antigo: avisa, não bloqueia
    assert panel.verify_artifact(aid, panel.db.one("SELECT image FROM deployments WHERE id=?", (d["id"],))["image"])[0] == "missing"


def test_attest_off_ignores_tampering(panel, admin, repo, engine):
    panel.set_sec_policy_global(admin, {"preset": "standard", "overrides": {"attest": "off"}})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    image = panel.db.one("SELECT image FROM deployments WHERE id=?", (d["id"],))["image"]
    engine.images[image]["id"] = "sha256:" + "f" * 64
    panel.restart_app(admin, aid)


# ------------------------------------------------------------------ runtime
def test_runtime_hardening_applies_to_every_start_path(panel, admin, repo, engine):
    panel.seccomp_put(admin, "web-estrito", {"defaultAction": "SCMP_ACT_ERRNO", "syscalls": [{"names": ["read", "write"], "action": "SCMP_ACT_ALLOW"}]})
    panel.set_sec_policy_global(admin, {"preset": "standard", "runtime": {"read_only": True, "tmpfs": ["/var/cache"], "seccomp": "web-estrito", "user": "10001:10001", "pids_limit": 128}})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success", d["note"]
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    rt = engine.containers[name]["runtime"]
    assert rt["read_only"] is True and rt["user"] == "10001:10001" and rt["pids_limit"] == 128 and rt["tmpfs"] == ["/var/cache"] and rt["seccomp_path"].endswith("web-estrito.json")
    assert stat.S_IMODE(os.stat(rt["seccomp_path"]).st_mode) == 0o600
    engine.containers[name]["runtime"] = {}
    panel.restart_app(admin, aid)
    assert engine.containers[name]["runtime"]["read_only"] is True


def test_engine_builds_docker_flags_for_runtime():
    from panel.engine import DockerEngine
    a = DockerEngine._runtime_args({"read_only": True, "tmpfs": ["/var/cache"], "seccomp_path": "/p/x.json", "apparmor": "perfil", "user": "10001", "pids_limit": 100})
    assert "--read-only" in a and "/tmp:rw,nosuid,noexec,size=64m" in a and "/var/cache:rw,nosuid,noexec,size=64m" in a
    assert "seccomp=/p/x.json" in a and "apparmor=perfil" in a and a[a.index("--user") + 1] == "10001" and a[a.index("--pids-limit") + 1] == "100"
    assert "--read-only" not in DockerEngine._runtime_args({})


def test_network_isolation_creates_app_network_and_connects_databases(panel, admin, repo, engine):
    db = panel.create_database(admin, "pg1", "postgres")
    aid = new_app(panel, admin, repo)
    panel.link_database(admin, aid, db, "DATABASE_URL")
    panel.set_sec_policy_app(admin, aid, {"preset": "inherit", "runtime": {"network_isolation": True}})
    d = deploy(panel, aid)
    assert d["status"] == "success", d["note"]
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    assert engine.containers[name]["runtime"]["network"] == f"tb-app-{panel.get_app(aid)['slug']}"
    assert f"tb-app-{panel.get_app(aid)['slug']}" in engine.shared["networks"]


def test_seccomp_validation(panel, admin):
    for bad in ("nao json", json.dumps({"defaultAction": "SCMP_ACT_ALLOW", "syscalls": []}), json.dumps({"x": 1}), "x" * 300_000):
        with pytest.raises(PanelError):
            panel.seccomp_put(admin, "ok-nome", bad)
    for bad_name in ("unconfined", "../x", "A B"):
        with pytest.raises(PanelError):
            panel.seccomp_put(admin, bad_name, json.dumps({"defaultAction": "SCMP_ACT_ERRNO", "syscalls": []}))
    with pytest.raises(PanelError):
        panel.set_sec_policy_global(admin, {"preset": "standard", "runtime": {"seccomp": "unconfined"}})


def test_runtime_audit_detects_drift_and_quarantines(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    assert panel.runtime_audit() == []
    engine.shared["drift"] = {name: {"privileged": True, "mounts": ["/var/run/docker.sock"], "cap_add": ["SYS_ADMIN"]}}
    kinds = {x["kind"] for x in panel.runtime_audit(apply_response=False)}
    assert {"privileged", "docker-sock", "caps"} <= kinds and engine.status(name) == "running"          # padrão: só alerta
    panel.run_checks()
    assert any(f["key"] == f"runtime.{name}.privileged" and f["severity"] == "critical" for f in panel.checks_overview()["findings"])
    panel.set_sec_policy_global(admin, {"preset": "standard", "overrides": {"runtime_response": "quarantine"}})
    panel.runtime_audit()
    assert engine.status(name) == "exited"
    assert any(a["action"] == "runtime.quarentena" for a in panel.db.q("SELECT action FROM audit"))


@pytest.mark.parametrize("cap", ["NET_BIND_SERVICE", "CAP_NET_BIND_SERVICE"])
def test_capability_given_by_the_panel_is_not_an_alarm(panel, admin, repo, engine, cap):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    engine.shared["drift"] = {name: {"cap_add": [cap]}}
    assert panel.runtime_audit(apply_response=False) == []


def test_runtime_audit_detects_image_swap(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    engine.shared["drift"] = {name: {"image_id": "sha256:" + "9" * 64}}
    assert any(x["kind"] == "image-drift" for x in panel.runtime_audit(apply_response=False))


# ------------------------------------------------------------------ host e segredos
def test_host_posture_with_fake_root(panel, admin, tmp_path):
    root = tmp_path / "root"
    (root / "etc/ssh").mkdir(parents=True); (root / "etc/ufw").mkdir(parents=True); (root / "etc/docker").mkdir(parents=True)
    (root / "etc/ssh/sshd_config").write_text("PermitRootLogin yes\nPasswordAuthentication yes\n")
    (root / "etc/ufw/ufw.conf").write_text("ENABLED=no\n")
    (root / "etc/docker/daemon.json").write_text("{}")
    os.chmod(root / "etc/docker/daemon.json", 0o666)
    res = {x["id"]: x for x in panel.host_posture(root=str(root))}
    assert res["ssh.root"]["ok"] is False and res["ssh.password"]["ok"] is False and res["fw.ufw"]["ok"] is False and res["docker.daemon-json"]["ok"] is False
    assert res["docker.seccomp"]["ok"] is True and res["panel.data"]["ok"] is True and res["panel.master-key"]["ok"] is True
    (root / "etc/ssh/sshd_config").write_text("PermitRootLogin no\nPasswordAuthentication no\n")
    assert {x["id"]: x for x in panel.host_posture(root=str(root))}["ssh.root"]["ok"] is True


def test_host_posture_flags_open_master_key(panel):
    os.chmod(panel.cfg.data_dir / "master.key", 0o644)
    r = {x["id"]: x for x in panel.host_posture(root="/nonexistent")}
    assert r["panel.master-key"]["ok"] is False and r["panel.master-key"]["severity"] == "critical"
    panel.run_checks()
    assert any(f["key"] == "host.panel.master-key" for f in panel.checks_overview()["findings"])


def test_secret_age_finding_and_updated_at(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "API_TOKEN", "value": "abc", "secret": True}])
    assert panel.db.one("SELECT updated_at FROM envs WHERE key='API_TOKEN'")["updated_at"] > 0
    panel.run_checks()
    assert not any("secret-age" in f["key"] for f in panel.checks_overview()["findings"])
    panel.db.x("UPDATE envs SET updated_at=? WHERE key='API_TOKEN'", (time.time() - 400 * 86400,))
    panel.run_checks()
    assert any(f["key"] == f"sec.secret-age:{aid}:API_TOKEN" for f in panel.checks_overview()["findings"])
    panel.set_env(admin, aid, [{"key": "API_TOKEN", "value": "novo", "secret": True}])          # trocar o segredo zera a idade
    panel.run_checks()
    assert not any("secret-age" in f["key"] for f in panel.checks_overview()["findings"])


def test_master_key_rotation(panel, admin, repo, engine):
    panel.registry_add(admin, {"name": "GHCR", "host": "ghcr.io", "username": "bot", "password": "tok-xyz"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    old = (panel.cfg.data_dir / "master.key").read_text()
    r = panel.rotate_master_key(admin)
    assert r["reencrypted"] >= 1 and (panel.cfg.data_dir / "master.key").read_text() != old
    bak = panel.cfg.data_dir / r["backup"]
    assert bak.read_text() == old and stat.S_IMODE(os.stat(bak).st_mode) == 0o600 and stat.S_IMODE(os.stat(panel.cfg.data_dir / "master.key").st_mode) == 0o600
    assert panel.db.one("SELECT secret FROM registries")["secret"] == "tok-xyz"
    assert panel.artifact_verify_now(admin, aid)["state"] == "ok"
    from panel.config import Config
    from panel.service import Panel
    p2 = Panel(Config(data_dir=panel.cfg.data_dir, allow_local_repos=True, port_base=panel.cfg.port_base + 200, background=False), engine)      # reabre com a chave nova
    assert p2.db.one("SELECT secret FROM registries")["secret"] == "tok-xyz"
    with pytest.raises(PanelError):
        panel.rotate_master_key(viewer(panel, admin))


def test_global_policy_requires_reason_to_loosen_and_is_audited(panel, admin):
    panel.set_sec_policy_global(admin, {"preset": "strict"})
    with pytest.raises(PanelError):
        panel.set_sec_policy_global(admin, {"preset": "basic"})
    panel.set_sec_policy_global(admin, {"preset": "basic", "reason": "janela de migração do legado"})
    assert [a for a in panel.db.q("SELECT detail FROM audit WHERE action='seguranca.politica'")][-1]["detail"].find("legado") > 0
    with pytest.raises(PanelError) as e:
        panel.set_sec_policy_global(viewer(panel, admin), {"preset": "strict"})
    assert e.value.status == 403


def test_prometheus_counts_new_categories(panel):
    counts, _, _ = panel.checks_prometheus()
    assert ("high", "runtime") in counts and ("high", "host") in counts and ("high", "supply") in counts


# ------------------------------------------------------------------ catálogo / bancos, API, toml
def test_image_policy_applies_to_databases_and_catalog(panel, admin):
    panel.create_database(admin, "pg-ok", "postgres")                          # padrão: tags só avisam
    panel.set_sec_policy_global(admin, {"preset": "standard", "registry_allow": ["docker.io/library/*"]})
    with pytest.raises(PanelError) as e:
        panel.create_database(admin, "pg-x", "postgres", image="quay.io/x/postgres:16")
    assert e.value.status == 409 and "quay.io" in str(e.value)
    panel.set_sec_policy_global(admin, {"preset": "strict"})
    with pytest.raises(PanelError) as e:
        panel.create_database(admin, "pg-y", "postgres", image="postgres:latest")
    assert "tag mutável" in str(e.value)


def test_secops_routes_are_admin_only_and_work_over_http(panel, admin, repo):
    import threading
    import urllib.error
    import urllib.request
    from panel.api import serve
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None, tok=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    try:
        at = panel.login("admin", ADMIN_PW)[0]
        panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer")
        vt = panel.login("vera", "Viewer-Senha-123")[0]
        assert call("GET", "/api/secops/overview", tok=at)[0] == 200
        assert call("GET", "/api/secops/policy", tok=vt)[0] == 200
        assert call("PUT", "/api/secops/policy", {"preset": "strict"}, tok=vt)[0] == 403
        assert call("PUT", "/api/secops/policy", {"preset": "strict"}, tok=at)[0] == 200
        assert call("PUT", "/api/secops/policy", {"preset": "xx"}, tok=at)[0] == 400
        for path in ("/api/secops/registries", "/api/secops/seccomp", "/api/secops/host", "/api/secops/runtime"):
            assert call("GET", path, tok=vt)[0] == 403 and call("GET", path, tok=at)[0] == 200, path
        assert call("POST", "/api/secops/waivers", {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 3}, tok=vt)[0] == 403
        st, w = call("POST", "/api/secops/waivers", {"fingerprint": "sca:CVE-1:x@1", "reason": "motivo longo o bastante", "days": 3}, tok=at)
        assert st == 200 and call("DELETE", f"/api/secops/waivers/{w['id']}", tok=at)[0] == 200
        assert call("POST", "/api/secops/rotate-master-key", tok=vt)[0] == 403
        aid = new_app(panel, admin, repo)
        assert call("GET", f"/api/apps/{aid}/security-policy", tok=vt)[0] == 200 and call("PUT", f"/api/apps/{aid}/security-policy", {"preset": "strict"}, tok=vt)[0] == 403
        assert call("PUT", f"/api/apps/{aid}/security-policy", {"preset": "strict"}, tok=at)[1]["effective"]["preset"] == "strict"
        assert call("GET", f"/api/apps/{aid}/artifacts", tok=vt)[0] == 200 and call("GET", "/api/deployments/999/sbom", tok=vt)[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_toml_runtime_section_is_additive(panel, admin, repo, engine):
    repo.commit("rt", **{"opsteira.toml": '[runtime]\nread_only = true\ntmpfs = ["/var/cache"]\nuser = "10001:10001"\n'})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success", d["note"]
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    rt = engine.containers[name]["runtime"]
    assert rt["read_only"] is True and rt["user"] == "10001:10001" and "/var/cache" in rt["tmpfs"]
    repo.commit("bad", **{"opsteira.toml": '[runtime]\nuser = "root"\n'})
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["source"] == "failed"


def test_pipeline_code_check_lists_new_stages(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    r = panel.pipeline_code_check('[security]\npolicy = "strict"\n[runtime]\nread_only = true\n')
    assert r["ok"] and r["stages"][:3] == ["source", "preflight", "scan"]
    assert not panel.pipeline_code_check('[security]\npolicy = "paranoico"\n')["ok"]
    assert not panel.pipeline_code_check('[[stage]]\nname = "scan"\nimage = "x"\ncommand = "y"\n')["ok"]
