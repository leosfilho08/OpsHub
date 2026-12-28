"""O projeto mudou de nome. Quem instala agora só vê o nome novo; quem já tinha instalado não perde dado, rede, cluster nem aviso."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import deploy, new_app
from panel import legacy, observability, repoconfig
from panel.config import Config
from panel.enginenet import NetworksCliMixin
from panel.kube import KubeEngine
from panel.service import Panel
from panel.vault import Vault
from test_cli import load_tb
from test_storage import add, disk  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
OLD = legacy.OLD
# Onde o nome antigo pode aparecer, e só para reconhecer uma instalação feita antes da mudança
ALLOWED = {"panel/legacy.py", "scripts/opshub.sh", "scripts/uninstall.sh", "scripts/tb", "ansible/playbooks/tasks/nome.yml", "ansible/roles/common/tasks/main.yml"}


@pytest.fixture
def reopen(panel, engine, monkeypatch):
    """Fecha o painel e abre de novo como se o banco fosse de uma versão anterior à mudança de nome."""
    def run(before=lambda db: None, **over):
        panel.db.x("DELETE FROM settings WHERE key='old_names'")
        before(panel.db)
        return Panel(Config(data_dir=panel.cfg.data_dir, allow_local_repos=True, background=False, **over), engine)
    return run


def test_the_old_name_is_only_where_it_is_needed():
    if not shutil.which("git") or not (ROOT / ".git").exists():
        pytest.skip("só num clone do git")
    files = [f for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines() if (ROOT / f).is_file()]
    assert not [f for f in files if OLD in f.lower()]
    assert {f for f in files if OLD in (ROOT / f).read_text(errors="ignore").lower()} == ALLOWED


def test_new_install_never_uses_the_old_name(panel, admin, repo):
    deploy(panel, new_app(panel, admin, repo))
    assert panel.cfg.network == "opshub" and not legacy.is_old(panel.db)
    assert OLD not in panel.prometheus_text() and OLD not in "\n".join(panel.db.conn.iterdump())


# ------------------------------------------------------------------ banco de uma versão anterior
def test_old_install_keeps_its_docker_network(reopen, monkeypatch):
    old = reopen()
    assert legacy.is_old(old.db) and old.cfg.network == OLD
    assert Panel(Config(data_dir=old.cfg.data_dir, background=False), old.engine).cfg.network == OLD          # e continua assim nas próximas vezes
    assert reopen(network="minha-rede").cfg.network == "minha-rede"


def test_secrets_written_before_still_open():
    """Texto cifrado e assinatura gerados pela versão anterior, com esta chave. Se falhar, ninguém consegue mais abrir os segredos guardados."""
    v = Vault(b"k" * 32)
    assert v.open("enc:s1:WC7nml2xUjCT0TasTf_EPlMD5vvP1Pa2uKgo5iNvqsHtDoTyx2E2Oo4ENXpgIe7OwEC9_4tIUt07i5L0Cvo") == "segredo antigo"
    assert v.sign(b"imagem") == "27HkrPm3Y3uylKYdy_MJrItl_otBIXdp_4tAdHcaFFc"


def test_old_clusters_keep_namespace_and_selector(panel, admin, reopen):
    sid = panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-lab", "load_mode": "none"})
    new = KubeEngine(panel.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    assert (new.ns, new.mark) == ("opshub", "opshub")
    old = reopen(lambda db: db.x("UPDATE servers SET kube_namespace=''"))
    eng = KubeEngine(old.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    dep = next(i for i in eng.manifests("tb-loja", "loja:1", {}, 3000, {}, "512m", "1", [], None, {"replicas": 1})["items"] if i["kind"] == "Deployment")
    assert eng.ns == OLD and dep["spec"]["selector"]["matchLabels"] == {f"{OLD}.workload": "tb-loja"}
    assert dep["metadata"]["labels"]["app.kubernetes.io/managed-by"] == OLD and "opshub" not in json.dumps(dep)
    old.add_cluster(admin, {"name": "novo-k8s", "context": "kind-novo", "load_mode": "none"})
    assert KubeEngine(old.db.one("SELECT * FROM servers WHERE name='novo-k8s'")).mark == "opshub"            # cluster cadastrado depois já nasce com o nome novo


def test_old_registry_keeps_its_user(reopen):
    def before(db):
        db.set_setting("ansible_values", json.dumps({"registry_enabled": True}))
        db.set_setting("migration_prefix", OLD)
    p = reopen(before)
    assert p._ans_values()["registry_user"] == OLD and p.migration_settings()["prefix"] == "opshub"


def test_old_infrastructure_is_not_recreated(reopen):
    def before(db):
        for name, plan, values in (("aplicado", 1, "{}"), ("com-prefixo", 1, '{"name": "loja"}'), ("nunca-planejado", None, "{}")):
            db.x("INSERT INTO infra_workspaces(name,path,vars,last_plan_id) VALUES(?,?,?,?)", (name, str(ROOT / "infra/tofu"), values, plan))
    rows = reopen(before).db.q("SELECT name, vars FROM infra_workspaces WHERE name IN ('aplicado','com-prefixo','nunca-planejado') ORDER BY id")
    assert [json.loads(r["vars"]).get("name") for r in rows] == [OLD, "loja", None]


# ------------------------------------------------------------------ métricas
def test_prometheus_not_reloaded_yet_still_gets_the_old_metrics(reopen):
    p = reopen()
    both, current = p.prometheus_text(), p.prometheus_text(current_only=True)
    assert OLD not in current and both.startswith(current)
    assert both[len(current):] == "".join(ln.replace("opshub_", f"{OLD}_", 1) + "\n" for ln in current.splitlines())
    assert "names: [current]" in (ROOT / "monitoring/prometheus.yml").read_text()
    row = observability.ObservabilityMixin._scrapes({"data": {"activeTargets": [{"labels": {"job": legacy.METRICS_JOB}, "health": "up"}]}})[0]
    assert row["name"] == "Painel OpsHub"


# ------------------------------------------------------------------ dados no disco
def test_reinstalling_finds_the_data_left_in_the_old_folder(panel, admin, disk):  # noqa: F811
    lid = add(panel, admin, disk)
    kept = Path(disk["path"], OLD, "db-loja", "data")
    kept.mkdir(parents=True)
    did = panel.create_database(admin, "loja", "postgres", storage_id=lid)
    assert panel.db.one("SELECT data_base FROM databases WHERE id=?", (did,))["data_base"] == str(kept.parent)
    panel.create_database(admin, "nova", "postgres", storage_id=lid)
    assert Path(disk["path"], "opshub", "db-nova", "data").is_dir()
    panel.delete_database(admin, did, delete_data=True)
    assert not kept.exists()


def test_own_folder_accepts_only_what_the_panel_created():
    assert legacy.own_folder("/dados", f"/dados/{OLD}/svc-x", "svc-x") == f"{OLD}/svc-x"
    assert legacy.own_folder("/dados", "/dados/opshub/db-x", "db-x", "svc-x") == "opshub/db-x"
    assert legacy.own_folder("/dados", "/dados/fotos/svc-x", "svc-x") is None and legacy.own_folder("/dados", "", "svc-x") is None
    assert legacy.is_data_folder(f"{OLD}/svc-x", "svc-") and not legacy.is_data_folder("opshub/db-x", "svc-") and not legacy.is_data_folder("opshub/../x")


# ------------------------------------------------------------------ repositórios, exportações e rótulos
def test_old_config_file_is_still_read(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("nome antigo", **{legacy.REPO_FILE: '[release]\ncommand = "node antigo.js"\n'})
    d = deploy(panel, aid)
    assert panel.get_app(aid)["release_command"] == "node antigo.js" and panel.pipeline_code_get(aid)["repo_overrides"]
    log = "\n".join(r["log"] or "" for r in panel.db.q("SELECT log FROM stages WHERE deployment_id=?", (d["id"],)))
    assert f"o arquivo {legacy.REPO_FILE} continua valendo; quando puder, renomeie para opshub.toml" in log
    repo.commit("nome novo", **{"opshub.toml": '[release]\ncommand = "node novo.js"\n'})        # com os dois, vale o atual
    deploy(panel, aid)
    assert panel.get_app(aid)["release_command"] == "node novo.js"


def test_error_names_the_file_that_is_in_the_repository(tmp_path):
    (tmp_path / legacy.REPO_FILE).write_text("[app\n")
    with pytest.raises(repoconfig.ConfigError, match=legacy.REPO_FILE):
        repoconfig.load(tmp_path)


def test_old_export_file_can_be_imported(panel, admin, repo):
    data = panel.export_app(admin, new_app(panel, admin, repo))
    assert data.pop("opshub_export") == 1
    assert panel.import_app(admin, {**data, f"{OLD}_export": 1}, name="copia")["id"]
    with pytest.raises(panel.Error):
        panel.import_app(admin, data, name="outra")


def test_networks_and_compose_services_marked_before_are_recognised(monkeypatch):
    cli = NetworksCliMixin()
    monkeypatch.setattr(cli, "_inspect_all", lambda *a: [{"Name": n, "Labels": {k: "1"}} for n, k in (("a", f"{OLD}.custom"), ("b", "opshub.custom"), ("c", "outra.custom"))], raising=False)
    assert [(n["name"], n["custom"]) for n in cli.list_networks()] == [("a", True), ("b", True), ("c", False)]
    assert legacy.label({f"{OLD}.main": "true"}, "main") == "true" and legacy.label({}, "main") is None


# ------------------------------------------------------------------ linha de comando
def test_tb_keeps_who_was_logged_in(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for var in ("TB_URL", "TB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / OLD).mkdir()
    (tmp_path / OLD / "config.json").write_text('{"url": "http://painel", "token": "t0"}')
    tb = load_tb()
    assert tb.load() == ("http://painel", "t0")
    tb.save("http://outro", "t1")
    assert tb.load() == ("http://outro", "t1") and tb.CFG == str(tmp_path / "opshub" / "config.json")
    monkeypatch.setattr(tb, "call", lambda *a, **k: {})
    tb.cmd_logout(None)
    assert tb.load() == ("", "") and not list(tmp_path.rglob("*.json"))


def test_installer_uses_the_folder_that_already_exists(tmp_path):
    script = str(ROOT / "scripts/opshub.sh")

    def password():
        return subprocess.run(["bash", script, "password"], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert password().returncode != 0
    for folder, pw in ((f".{OLD}", "antiga"), (".opshub", "nova")):        # com as duas, vale a atual
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "panel.env").write_text(f"PANEL_ADMIN_PASSWORD={pw}\nGRAFANA_ADMIN_PASSWORD=g\n")
        assert f"admin / {pw}" in password().stdout

