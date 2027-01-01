"""Fase 3: backups/restauração, configuração profissional (release, grupos, volumes, modelos, export/import)."""
import gzip
import json
import time

import pytest

from helpers import new_app
from panel import repoconfig
from panel.service import PanelError


def run(panel, app_id):
    did = panel.start_deploy("teste", app_id)
    assert panel.wait_idle(40)
    return panel.deployment_view(did)


def status_of(d):
    return {s["name"]: s["status"] for s in d["stages"]}


def mkdb(panel, admin, engine, name="loja", kind="postgres"):
    dbid = panel.create_database(admin, name, kind)
    return dbid, panel.db.one("SELECT * FROM databases WHERE id=?", (dbid,))["container"]


# ------------------------------------------------------------------ backups de banco
def test_backup_and_restore_database(panel, admin, engine):
    dbid, cont = mkdb(panel, admin, engine)
    engine.db_data[cont] = "INSERT INTO pedidos VALUES (1);"
    b = panel.backup_database(admin, dbid)
    path = panel.cfg.backups_dir / b["file"]
    assert b["status"] == "ok" and b["size"] > 0 and len(b["sha256"]) == 64
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert "INSERT INTO pedidos" in gzip.open(path, "rt").read()
    engine.db_data[cont] = "DADOS ESTRAGADOS"
    with pytest.raises(PanelError):
        panel.restore_backup(admin, b["id"], "nome-errado")
    r = panel.restore_backup(admin, b["id"], "loja")
    assert engine.db_data[cont] == "INSERT INTO pedidos VALUES (1);"
    safety = panel.db.one("SELECT * FROM backups WHERE id=?", (r["safety_backup"],))
    assert safety["trigger"] == "pre-restore" and "DADOS ESTRAGADOS" in gzip.open(panel.cfg.backups_dir / safety["file"], "rt").read()


def test_restore_refuses_tampered_file(panel, admin, engine):
    dbid, cont = mkdb(panel, admin, engine)
    b = panel.backup_database(admin, dbid)
    with gzip.open(panel.cfg.backups_dir / b["file"], "wb") as f:
        f.write(b"-- x\nDROP DATABASE;")
    with pytest.raises(PanelError) as e:
        panel.restore_backup(admin, b["id"], "loja")
    assert e.value.status == 409 and "checksum" in str(e.value)


def test_restore_requires_admin(panel, admin, engine):
    dbid, _ = mkdb(panel, admin, engine)
    b = panel.backup_database(admin, dbid)
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])
    for fn in (lambda: panel.restore_backup(dev, b["id"], "loja"), lambda: panel.backup_file(dev, b["id"]), lambda: panel.delete_backup(dev, b["id"])):
        with pytest.raises(PanelError) as e:
            fn()
        assert e.value.status == 403
    assert panel.backup_database(dev, dbid)["status"] == "ok"      # dev pode criar backup


def test_redis_backup_restore(panel, admin, engine):
    dbid, cont = mkdb(panel, admin, engine, "cache", "redis")
    engine.db_data[cont] = "RDB-V1"
    b = panel.backup_database(admin, dbid)
    assert b["file"].endswith(".rdb")
    engine.db_data[cont] = "RDB-V2"
    panel.restore_backup(admin, b["id"], "cache")
    assert engine.db_data[cont] == "RDB-V1"
    assert ("halt", cont) in engine.history and ("resume", cont) in engine.history


def test_retention_keeps_newest_manual_only(panel, admin, engine):
    dbid, _ = mkdb(panel, admin, engine)
    panel.set_backup_policy(admin, dbid, 24, 2)
    ids = [panel.backup_database(admin, dbid)["id"] for _ in range(4)]
    left = [b["id"] for b in panel.backups("database", dbid)]
    assert left == ids[-2:][::-1]
    assert not [1 for i in ids[:2] if panel.db.one("SELECT 1 FROM backups WHERE id=?", (i,))]


def test_policy_validation(panel, admin, engine):
    dbid, _ = mkdb(panel, admin, engine)
    for args in ((-1, 7), (24, 0), (24, 999), ("x", 7)):
        with pytest.raises(PanelError):
            panel.set_backup_policy(admin, dbid, *args)


def test_scheduler_runs_due_backups_once(panel, admin, engine):
    dbid, _ = mkdb(panel, admin, engine)
    panel.set_backup_policy(admin, dbid, 1, 3)
    panel.db.set_setting("panel_last_backup", str(time.time()))     # painel não está vencido
    panel.backup_tick()
    assert len(panel.backups("database", dbid)) == 1
    panel.backup_tick()                                              # ainda não venceu de novo
    assert len(panel.backups("database", dbid)) == 1
    panel.db.x("UPDATE databases SET last_backup_at=? WHERE id=?", (time.time() - 2 * 3600, dbid))
    panel.backup_tick()
    assert len(panel.backups("database", dbid)) == 2
    panel.set_backup_policy(admin, dbid, 0, 3)                       # desligado
    panel.db.x("UPDATE databases SET last_backup_at=0 WHERE id=?", (dbid,))
    panel.backup_tick()
    assert len(panel.backups("database", dbid)) == 2


def test_panel_backup_is_valid_sqlite_and_private(panel, admin):
    import sqlite3
    row = panel.backup_panel_now(admin)
    path = panel.cfg.backups_dir / row["file"]
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    raw = path.with_suffix(".db")
    raw.write_bytes(gzip.open(path, "rb").read())
    assert sqlite3.connect(raw).execute("SELECT username FROM users").fetchone()[0] == "admin"
    with pytest.raises(PanelError):
        panel.restore_backup(admin, row["id"], "painel")            # painel: só restauração manual


def test_panel_backup_runs_on_schedule(panel, admin):
    panel.backup_tick()
    assert len(panel.backups("panel")) == 1
    panel.backup_tick()
    assert len(panel.backups("panel")) == 1


def test_delete_backup_removes_file(panel, admin, engine):
    dbid, _ = mkdb(panel, admin, engine)
    b = panel.backup_database(admin, dbid)
    panel.delete_backup(admin, b["id"])
    assert not (panel.cfg.backups_dir / b["file"]).exists() and panel.backups("database", dbid) == []


def test_failed_backup_is_recorded_and_notified(panel, admin, engine, monkeypatch):
    dbid, _ = mkdb(panel, admin, engine)
    sent = []
    monkeypatch.setattr(panel.notifier, "send", lambda ev, t, x="", **kw: sent.append(ev))
    monkeypatch.setattr(engine, "dump_to_file", lambda *a, **k: (False, "disco cheio"))
    with pytest.raises(PanelError):
        panel.backup_database(admin, dbid)
    assert panel.backups("database", dbid)[0]["status"] == "failed" and sent == ["backup.failed"]


# ------------------------------------------------------------------ volumes
def test_volumes_validation_and_mount(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    for bad in ([{"name": "A", "path": "/data"}], [{"name": "d", "path": "data"}], [{"name": "d", "path": "/data/../etc"}], [{"name": "d", "path": "/"}],
                [{"name": "d", "path": "/etc"}], [{"name": "d", "path": "/da ta"}], [{"name": "d", "path": "/a"}, {"name": "d", "path": "/b"}],
                [{"name": "a", "path": "/x"}, {"name": "b", "path": "/x"}], [{"name": f"v{i}", "path": f"/v{i}"} for i in range(6)]):
        with pytest.raises(PanelError):
            panel.set_volumes(admin, aid, bad)
    panel.set_volumes(admin, aid, [{"name": "uploads", "path": "/app/uploads"}])
    assert run(panel, aid)["status"] == "success"
    assert engine.containers["tb-demo-app"]["volumes"] == [("tb-vol-demo-app-uploads", "/app/uploads")]


def test_volume_backup_and_restore(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    panel.set_volumes(admin, aid, [{"name": "uploads", "path": "/app/uploads"}])
    run(panel, aid)
    engine.volumes["tb-vol-demo-app-uploads"] = "arquivos v1"
    rows = panel.backup_volumes(admin, aid)
    engine.volumes["tb-vol-demo-app-uploads"] = "arquivos v2"
    r = panel.restore_backup(admin, rows[0]["id"], "demo-app-uploads")
    assert engine.volumes["tb-vol-demo-app-uploads"] == "arquivos v1"
    assert ("vol-restore", "tb-vol-demo-app-uploads") in engine.history and "tb-demo-app" in engine.containers   # app voltou
    assert panel.db.one("SELECT trigger FROM backups WHERE id=?", (r["safety_backup"],))["trigger"] == "pre-restore"


def test_backup_volumes_without_volumes(panel, admin, repo):
    with pytest.raises(PanelError) as e:
        panel.backup_volumes(admin, new_app(panel, admin, repo))
    assert e.value.status == 409


# ------------------------------------------------------------------ backup antes de publicar + release
def test_backup_before_deploy_stage(panel, admin, repo, engine):
    dbid, cont = mkdb(panel, admin, engine)
    engine.db_data[cont] = "ANTES"
    aid = new_app(panel, admin, repo, backup_before_deploy=True)
    panel.link_database(admin, aid, dbid)
    d = run(panel, aid)
    assert d["status"] == "success" and status_of(d)["backup"] == "success"
    names = [s["name"] for s in d["stages"]]
    assert names.index("security") < names.index("backup") < names.index("candidate")
    row = panel.backups("database", dbid)[0]
    assert row["trigger"] == "pre-deploy" and row["note"] == f"antes de publicar #{d['id']}"


def test_automatic_backups_are_limited_and_never_remove_the_manual_ones(panel, admin, repo, engine, monkeypatch):
    monkeypatch.setattr("panel.backups.KEEP_AUTO", 2)
    dbid, _ = mkdb(panel, admin, engine)
    aid = new_app(panel, admin, repo)
    panel.link_database(admin, aid, dbid)
    manual = [panel.backup_database(admin, dbid)["id"] for _ in range(3)]
    for n in range(4):
        panel.backup_app_data(panel.get_app(aid), "pre-deploy", "teste", why=f"antes de publicar #{n}")
    left = panel.backups("database", dbid)
    assert sorted(b["note"] for b in left if b["trigger"] == "pre-deploy") == ["antes de publicar #2", "antes de publicar #3"]
    assert {b["id"] for b in left if b["trigger"] == "manual"} == set(manual)


def test_failed_rollback_after_a_migration_blames_the_database(panel, admin, repo, engine):
    dbid, _ = mkdb(panel, admin, engine)
    aid = new_app(panel, admin, repo, backup_before_deploy=True, release_command="python migrate.py")
    panel.link_database(admin, aid, dbid)
    first = run(panel, aid)
    repo.commit("v2 renomeia a coluna")
    second = run(panel, aid)
    rid = panel.db.x("INSERT INTO deployments(app_id,status,trigger,rollback_of) VALUES(?,'failed','rollback',?)", (aid, first["id"]))
    panel.db.x("INSERT INTO stages(deployment_id,ord,name,status,log) VALUES(?,1,'candidate','failed','health check / não ficou saudável em 45s (último status: 500)')", (rid,))
    r = panel.diagnosis_for(rid)
    assert r["matched"] == "rollback_db" and f"antes de publicar #{second['id']}" in r["fix"][0]


def test_backup_stage_skipped_without_data_and_on_rollback(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, backup_before_deploy=True)
    d = run(panel, aid)
    assert status_of(d)["backup"] == "skipped"
    repo.commit("v2")
    run(panel, aid)
    rid = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    assert status_of(panel.deployment_view(rid))["backup"] == "skipped"


def test_failed_backup_blocks_deploy(panel, admin, repo, engine, monkeypatch):
    dbid, _ = mkdb(panel, admin, engine)
    aid = new_app(panel, admin, repo, backup_before_deploy=True)
    panel.link_database(admin, aid, dbid)
    monkeypatch.setattr(engine, "dump_to_file", lambda *a, **k: (False, "sem espaço"))
    d = run(panel, aid)
    assert d["status"] == "failed" and "Backup" in d["note"] and "produção não foi alterada" in d["note"]
    assert not [h for h in engine.history if h[0] == "start" and not h[1].endswith("-cand")]


def test_release_command_runs_with_db_env_before_candidate(panel, admin, repo, engine):
    dbid, _ = mkdb(panel, admin, engine)
    aid = new_app(panel, admin, repo, release_command="npm run migrate")
    panel.link_database(admin, aid, dbid)
    d = run(panel, aid)
    assert d["status"] == "success" and status_of(d)["release"] == "success"
    rel = [s for s in d["stages"] if s["name"] == "release"][0]
    assert "DATABASE_URL=definida" in rel["log"]
    kinds = [h[0] for h in engine.history]
    assert kinds.index("release") < max(i for i, h in enumerate(engine.history) if h[0] == "start")


def test_failed_release_keeps_production(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    assert run(panel, aid)["status"] == "success"
    panel.update_app(admin, aid, {"release_command": "exit 1"})
    repo.commit("v2")
    d = run(panel, aid)
    assert d["status"] == "failed" and "Release" in d["note"] and "produção não foi alterada" in d["note"]
    cur = panel.get_app(aid)["current_deployment_id"]
    assert cur != d["id"] and all(c["image"].endswith(panel.db.one("SELECT commit_sha FROM deployments WHERE id=?", (cur,))["commit_sha"][:7]) for c in engine.containers.values())


def test_release_skipped_on_rollback(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, release_command="echo ok")
    run(panel, aid)
    repo.commit("v2")
    run(panel, aid)
    n = len([h for h in engine.history if h[0] == "release"])
    rid = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    assert status_of(panel.deployment_view(rid))["release"] == "skipped" and len([h for h in engine.history if h[0] == "release"]) == n


# ------------------------------------------------------------------ opsteira.toml ampliado
def test_toml_release_backup_env_resources(panel, admin, repo, engine):
    repo.commit("c", **{"opsteira.toml": '[deploy]\nbackup = true\n[release]\ncommand = "node migrate.js"\n[env]\nLOG_LEVEL = "debug"\nWORKERS = 4\nFEATURE_X = true\n[resources]\nmemory = "256m"\ncpus = "0.5"\n'})
    aid = new_app(panel, admin, repo)
    d = run(panel, aid)
    assert d["status"] == "success", d["note"]
    names = [s["name"] for s in d["stages"]]
    assert "backup" in names and "release" in names
    a = panel.get_app(aid)
    assert (a["memory"], a["cpus"], a["release_command"], a["backup_before_deploy"]) == ("256m", "0.5", "node migrate.js", 1)
    env = engine.containers["tb-demo-app"]["env"]
    assert env["LOG_LEVEL"] == "debug" and env["WORKERS"] == "4" and env["FEATURE_X"] == "true"


@pytest.mark.parametrize("body,msg", [
    ('[env]\n"1BAD" = "x"', "nome inválido"), ('[env]\nA = "x\\ny"', "valor inválido"), ('[release]\ncommand = ""', "release"),
    ('[resources]\nmemory = "muito"', "memory"), ('[resources]\ncpus = "x"', "cpus"), ('[deploy]\nbackup = "sim"', "true ou false"),
])
def test_toml_new_sections_rejected(tmp_path, body, msg):
    (tmp_path / "opsteira.toml").write_text(body)
    with pytest.raises(repoconfig.ConfigError) as e:
        repoconfig.load(tmp_path)
    assert msg in str(e.value)


# ------------------------------------------------------------------ grupos de variáveis e precedência
def test_env_group_precedence_and_masking(panel, admin, repo, engine):
    repo.commit("c", **{"opsteira.toml": '[env]\nLEVEL = "do-toml"\nSO_TOML = "t"\n'})
    gid = panel.create_env_group(admin, "comum", "variáveis de todas as apps")
    panel.set_group_vars(admin, gid, [{"key": "LEVEL", "value": "do-grupo", "secret": False}, {"key": "SMTP_PASS", "value": "segredo!", "secret": True}, {"key": "SO_GRUPO", "value": "g", "secret": False}])
    aid = new_app(panel, admin, repo)
    panel.attach_env_group(admin, aid, gid)
    panel.set_env(admin, aid, [{"key": "SO_GRUPO", "value": "da-app", "secret": False}])
    run(panel, aid)
    env = engine.containers["tb-demo-app"]["env"]
    assert env["LEVEL"] == "do-toml" and env["SO_GRUPO"] == "da-app" and env["SMTP_PASS"] == "segredo!" and env["SO_TOML"] == "t"
    src = panel.env_sources(aid)
    assert src["LEVEL"]["from"] == "opsteira.toml" and src["SO_GRUPO"]["from"] == "aplicação" and src["SMTP_PASS"]["from"] == "grupo comum"
    g = panel.env_groups(admin)[0]
    assert {v["key"]: v["value"] for v in g["vars"]}["SMTP_PASS"] == "••••••••" and g["apps"][0]["name"] == "demo-app"
    assert {v["key"]: v["value"] for v in panel.env_groups(admin, reveal=True)[0]["vars"]}["SMTP_PASS"] == "segredo!"
    panel.set_group_vars(admin, gid, [{"key": "SMTP_PASS", "value": "••••••••"}])       # valor mascarado não sobrescreve
    assert panel.effective_env(aid)["SMTP_PASS"] == "segredo!"


def test_env_group_rules(panel, admin, repo):
    gid = panel.create_env_group(admin, "comum")
    with pytest.raises(PanelError):
        panel.create_env_group(admin, "comum")
    with pytest.raises(PanelError):
        panel.create_env_group(admin, "Ruim!")
    with pytest.raises(PanelError):
        panel.set_group_vars(admin, gid, [{"key": "1x", "value": "a"}])
    with pytest.raises(PanelError):
        panel.set_group_vars(admin, gid, [{"key": "K", "value": "a\nb"}])
    aid = new_app(panel, admin, repo)
    panel.attach_env_group(admin, aid, gid)
    with pytest.raises(PanelError) as e:
        panel.delete_env_group(admin, gid)
    assert e.value.status == 409
    panel.attach_env_group(admin, aid, gid, attach=False)
    panel.delete_env_group(admin, gid)
    with pytest.raises(PanelError):
        panel.env_groups({"role": "viewer", "username": "v"}, reveal=True)


# ------------------------------------------------------------------ modelos e export/import
def test_templates_are_consistent():
    from panel.appconfig import TEMPLATES
    import tempfile, pathlib
    ids = [t["id"] for t in TEMPLATES]
    assert {"node", "python", "java", "go", "static"} <= set(ids)
    for t in TEMPLATES:
        assert t["dockerfile"].startswith("FROM") and "HEALTHCHECK" in t["dockerfile"] + ("" if t["id"] != "go" else "HEALTHCHECK")
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "opsteira.toml").write_text(t["opsteira_toml"])
            cfg = repoconfig.load(pathlib.Path(d))       # o exemplo de cada modelo precisa ser um arquivo válido
            assert cfg["container_port"] == t["container_port"] and cfg["backup_before_deploy"] == 1


def test_dockerfile_templates_pass_lint(tmp_path):
    from panel import security
    from panel.appconfig import TEMPLATES
    for t in TEMPLATES:
        f = tmp_path / f"Dockerfile.{t['id']}"
        f.write_text(t["dockerfile"])
        assert [m for lvl, m in security.lint_dockerfile(f) if lvl == "aviso"] == [], t["id"]


def test_export_import_roundtrip_without_secrets(panel, admin, repo, engine):
    gid = panel.create_env_group(admin, "comum")
    dbid, _ = mkdb(panel, admin, engine)
    aid = new_app(panel, admin, repo, replicas=2, domain="x.exemplo.com.br", require_approval=True, release_command="npm run migrate", backup_before_deploy=True)
    panel.set_env(admin, aid, [{"key": "MODE", "value": "prod", "secret": False}, {"key": "API_KEY", "value": "supersecreta", "secret": True}])
    panel.set_volumes(admin, aid, [{"name": "uploads", "path": "/app/uploads"}])
    panel.attach_env_group(admin, aid, gid)
    panel.link_database(admin, aid, dbid)
    exp = panel.export_app(admin, aid)
    blob = json.dumps(exp)
    assert "supersecreta" not in blob
    assert {"key": "API_KEY", "value": None, "secret": True} in exp["env"] and exp["volumes"] == [{"name": "uploads", "path": "/app/uploads"}]
    res = panel.import_app(admin, exp, repo_url=str(repo.path), name="clone-app")
    assert res["missing_secrets"] == ["API_KEY"]
    assert any("domínio" in n for n in res["notes"])                  # o domínio original continua com a app de origem
    c = panel.get_app(res["id"])
    assert (c["replicas"], c["domain"], c["require_approval"], c["release_command"], c["backup_before_deploy"]) == (2, "", 1, "npm run migrate", 1)
    assert panel.app_env_groups(res["id"]) == [gid] and panel.volumes(res["id"])[0]["path"] == "/app/uploads"
    assert panel.db.one("SELECT 1 FROM app_databases WHERE app_id=?", (res["id"],))
    with pytest.raises(PanelError):
        panel.import_app(admin, {"x": 1})


def test_export_all_is_admin_only_and_has_no_secrets(panel, admin, repo):
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])
    with pytest.raises(PanelError):
        panel.export_all(dev)
    gid = panel.create_env_group(admin, "comum")
    panel.set_group_vars(admin, gid, [{"key": "TOKEN", "value": "xyz-secreto", "secret": True}])
    aid = new_app(panel, admin, repo, git_token="ghp_segredo")
    panel.set_env(admin, aid, [{"key": "S", "value": "outra-senha", "secret": True}])
    blob = json.dumps(panel.export_all(admin))
    assert "xyz-secreto" not in blob and "outra-senha" not in blob and "ghp_segredo" not in blob


def test_migration_adds_phase3_columns(tmp_path):
    import sqlite3
    from panel import db as dbmod
    old = dbmod.SCHEMA.replace(" backup_before_deploy INTEGER DEFAULT 0, release_command TEXT DEFAULT '', repo_env TEXT DEFAULT '{}',", "").replace(",\n  backup_every_h INTEGER DEFAULT 24, backup_keep INTEGER DEFAULT 7, last_backup_at REAL", "")
    assert "release_command" not in old.split("CREATE TABLE IF NOT EXISTS env_groups")[0]
    f = tmp_path / "old.db"
    c = sqlite3.connect(f); c.executescript(old); c.commit(); c.close()
    db = dbmod.DB(f)
    assert {"backup_before_deploy", "release_command", "repo_env"} <= {r["name"] for r in db.q("PRAGMA table_info(apps)")}
    assert {"backup_every_h", "backup_keep", "last_backup_at"} <= {r["name"] for r in db.q("PRAGMA table_info(databases)")}
