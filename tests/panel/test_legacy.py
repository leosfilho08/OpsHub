"""O projeto mudou de nome. Quem instala agora só vê o nome novo; quem já tinha instalado não perde dado, rede, cluster nem aviso."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import deploy, new_app
from panel import dbquery, enginepitr, legacy, observability, repoconfig
from panel.config import Config
from panel.enginenet import NetworksCliMixin
from panel.kube import KubeEngine
from panel.service import Panel
from panel.vault import Vault
from test_cli import load_tb
from test_storage import add, disk  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
OLD = "terabits"
MID = "opshub"
# Onde um nome antigo pode aparecer, e só para reconhecer uma instalação feita antes da mudança
ALLOWED = {"panel/legacy.py", "scripts/opsteira.sh", "scripts/uninstall.sh", "scripts/tb", "ansible/playbooks/tasks/nome.yml", "ansible/roles/common/tasks/main.yml",
           "ansible/roles/monitoring/tasks/main.yml"}
ALLOWED_MID = ALLOWED | {"scripts/install.sh", "ansible/roles/backup/tasks/main.yml", "ansible/roles/backup/templates/opsteira-backup.sh.j2",
                         "ansible/roles/backup/templates/opsteira-restore.sh.j2", "tests/panel/test_legacy.py"}


@pytest.fixture
def reopen(panel, engine, monkeypatch):
    """Fecha o painel e abre de novo como se o banco fosse de uma versão anterior. `noted`: o que a primeira mudança de nome anotou (None = nem passou por ela)."""
    def run(before=lambda db: None, noted=None, **over):
        panel.db.x("DELETE FROM settings WHERE key IN ('old_names','born_as')")
        if noted is not None:
            panel.db.set_setting("old_names", noted)
        before(panel.db)
        return Panel(Config(data_dir=panel.cfg.data_dir, allow_local_repos=True, background=False, **over), engine)
    return run


def test_the_old_name_is_only_where_it_is_needed():
    if not shutil.which("git") or not (ROOT / ".git").exists():
        pytest.skip("só num clone do git")
    files = [f for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines() if (ROOT / f).is_file()]
    assert [f for f in files if OLD in f.lower() or MID in f.lower()] == ["scripts/opshub.sh"]
    for name, allowed in ((OLD, ALLOWED), (MID, ALLOWED_MID)):
        assert {f for f in files if name in (ROOT / f).read_text(errors="ignore").lower()} - {"tests/panel/test_legacy.py"} == allowed - {"tests/panel/test_legacy.py"}


def test_new_install_never_uses_the_old_name(panel, admin, repo):
    deploy(panel, new_app(panel, admin, repo))
    assert panel.cfg.network == "opsteira" and not legacy.is_old(panel.db)
    for name in (OLD, MID):
        assert name not in panel.prometheus_text() and name not in "\n".join(panel.db.conn.iterdump())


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
    assert (new.ns, new.mark) == ("opsteira", "opsteira")
    old = reopen(lambda db: db.x("UPDATE servers SET kube_namespace=''"))
    eng = KubeEngine(old.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    dep = next(i for i in eng.manifests("tb-loja", "loja:1", {}, 3000, {}, "512m", "1", [], None, {"replicas": 1})["items"] if i["kind"] == "Deployment")
    assert eng.ns == OLD and dep["spec"]["selector"]["matchLabels"] == {f"{OLD}.workload": "tb-loja"}
    assert dep["metadata"]["labels"]["app.kubernetes.io/managed-by"] == OLD and "opsteira" not in json.dumps(dep)
    old.add_cluster(admin, {"name": "novo-k8s", "context": "kind-novo", "load_mode": "none"})
    assert KubeEngine(old.db.one("SELECT * FROM servers WHERE name='novo-k8s'")).mark == "opsteira"            # cluster cadastrado depois já nasce com o nome novo


def test_old_registry_keeps_its_user(reopen):
    def before(db):
        db.set_setting("ansible_values", json.dumps({"registry_enabled": True}))
        db.set_setting("migration_prefix", OLD)
    p = reopen(before)
    assert p._ans_values()["registry_user"] == OLD and p.migration_settings()["prefix"] == "opsteira"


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
    assert both[len(current):] == "".join(ln.replace("opsteira_", f"{name}_", 1) + "\n" for name in (MID, OLD) for ln in current.splitlines())
    assert "names: [opsteira]" in (ROOT / "monitoring/prometheus.yml").read_text()
    row = observability.ObservabilityMixin._scrapes({"data": {"activeTargets": [{"labels": {"job": legacy.METRICS_JOBS[0]}, "health": "up"}]}})[0]
    assert row["name"] == "Painel Opsteira"


# ------------------------------------------------------------------ dados no disco
def test_reinstalling_finds_the_data_left_in_the_old_folder(panel, admin, disk):  # noqa: F811
    lid = add(panel, admin, disk)
    kept = Path(disk["path"], OLD, "db-loja", "data")
    kept.mkdir(parents=True)
    did = panel.create_database(admin, "loja", "postgres", storage_id=lid)
    assert panel.db.one("SELECT data_base FROM databases WHERE id=?", (did,))["data_base"] == str(kept.parent)
    panel.create_database(admin, "nova", "postgres", storage_id=lid)
    assert Path(disk["path"], "opsteira", "db-nova", "data").is_dir()
    panel.delete_database(admin, did, delete_data=True)
    assert not kept.exists()


def test_own_folder_accepts_only_what_the_panel_created():
    assert legacy.own_folder("/dados", f"/dados/{OLD}/svc-x", "svc-x") == f"{OLD}/svc-x"
    assert legacy.own_folder("/dados", "/dados/opsteira/db-x", "db-x", "svc-x") == "opsteira/db-x"
    assert legacy.own_folder("/dados", "/dados/fotos/svc-x", "svc-x") is None and legacy.own_folder("/dados", "", "svc-x") is None
    assert legacy.is_data_folder(f"{OLD}/svc-x", "svc-") and not legacy.is_data_folder("opsteira/db-x", "svc-") and not legacy.is_data_folder("opsteira/../x")


# ------------------------------------------------------------------ repositórios, exportações e rótulos
def test_old_config_file_is_still_read(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("nome antigo", **{legacy.REPO_FILES[-1]: '[release]\ncommand = "node antigo.js"\n'})
    d = deploy(panel, aid)
    assert panel.get_app(aid)["release_command"] == "node antigo.js" and panel.pipeline_code_get(aid)["repo_overrides"]
    log = "\n".join(r["log"] or "" for r in panel.db.q("SELECT log FROM stages WHERE deployment_id=?", (d["id"],)))
    assert f"o arquivo {legacy.REPO_FILES[-1]} continua valendo; quando puder, renomeie para opsteira.toml" in log
    repo.commit("nome novo", **{"opsteira.toml": '[release]\ncommand = "node novo.js"\n'})        # com os dois, vale o atual
    deploy(panel, aid)
    assert panel.get_app(aid)["release_command"] == "node novo.js"


def test_error_names_the_file_that_is_in_the_repository(tmp_path):
    (tmp_path / legacy.REPO_FILES[-1]).write_text("[app\n")
    with pytest.raises(repoconfig.ConfigError, match=legacy.REPO_FILES[-1]):
        repoconfig.load(tmp_path)


def test_old_export_file_can_be_imported(panel, admin, repo):
    data = panel.export_app(admin, new_app(panel, admin, repo))
    assert data.pop("opsteira_export") == 1
    assert panel.import_app(admin, {**data, f"{OLD}_export": 1}, name="copia")["id"]
    with pytest.raises(panel.Error):
        panel.import_app(admin, data, name="outra")


def test_networks_and_compose_services_marked_before_are_recognised(monkeypatch):
    cli = NetworksCliMixin()
    monkeypatch.setattr(cli, "_inspect_all", lambda *a: [{"Name": n, "Labels": {k: "1"}} for n, k in (("a", f"{OLD}.custom"), ("b", "opsteira.custom"), ("c", "outra.custom"))], raising=False)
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
    assert tb.load() == ("http://outro", "t1") and tb.CFG == str(tmp_path / "opsteira" / "config.json")
    monkeypatch.setattr(tb, "call", lambda *a, **k: {})
    tb.cmd_logout(None)
    assert tb.load() == ("", "") and not list(tmp_path.rglob("*.json"))


def test_installer_uses_the_folder_that_already_exists(tmp_path):
    script = str(ROOT / "scripts/opsteira.sh")

    def password():
        return subprocess.run(["bash", script, "password"], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert password().returncode != 0
    for folder, pw in ((f".{OLD}", "antiga"), (".opsteira", "nova")):        # com as duas, vale a atual
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "panel.env").write_text(f"PANEL_ADMIN_PASSWORD={pw}\nGRAFANA_ADMIN_PASSWORD=g\n")
        assert f"admin / {pw}" in password().stdout



# ------------------------------------------------------------------ instalações feitas com o nome do meio
@pytest.mark.parametrize("noted,born", [("", MID), ("1", OLD)])
def test_second_change_keeps_what_was_in_use(panel, admin, reopen, noted, born):
    sid = panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-lab", "load_mode": "none"})

    def before(db):
        db.x("UPDATE servers SET kube_mark='', kube_namespace=? WHERE id=?", (MID, sid))
        db.set_setting("ansible_values", json.dumps({"registry_enabled": True}))
        db.set_setting("migration_prefix", MID)
        db.x("INSERT INTO infra_workspaces(name,path,vars,last_plan_id) VALUES('nuvem',?,'{}',1)", (str(ROOT / "infra/tofu"),))
    p = reopen(before, noted=noted)
    assert p.cfg.network == born
    eng = KubeEngine(p.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    assert (eng.ns, eng.mark) == (MID, MID)
    assert p._ans_values()["registry_user"] == MID and p.migration_settings()["prefix"] == "opsteira"
    assert json.loads(p.db.one("SELECT vars FROM infra_workspaces WHERE name='nuvem'")["vars"])["name"] == MID
    text = p.prometheus_text()
    assert f"{MID}_apps " in text and (f"{OLD}_apps " in text) == (born == OLD)
    assert Panel(Config(data_dir=p.cfg.data_dir, background=False), p.engine).cfg.network == born


def test_files_and_marks_of_the_middle_name_are_recognised(tmp_path, monkeypatch):
    (tmp_path / f"{MID}.toml").write_text("")
    assert repoconfig.file_in(tmp_path) == f"{MID}.toml"
    (tmp_path / MID / "db-loja").mkdir(parents=True)
    assert legacy.data_folder(tmp_path, "db-loja") == f"{MID}/db-loja" and legacy.data_folder(tmp_path, "db-nova") == "opsteira/db-nova"
    assert legacy.label({f"{MID}.main": "true"}, "main") == "true"
    cli, asked = NetworksCliMixin(), []
    monkeypatch.setattr(cli, "_run", lambda args, timeout=0: asked.append(args[-1]) or (0, "abc\n" if MID in args[-1] else ""), raising=False)
    assert cli._marked("ps", "test") == ["abc"] and asked == ["label=opsteira.test=1", f"label={MID}.test=1", f"label={OLD}.test=1"]


@pytest.mark.parametrize("there,used", [(("/opsteira-historico",), "/opsteira-historico"), (("/opshub-historico",), "/opshub-historico")])
def test_database_already_running_keeps_its_history_folder(tmp_path, there, used):
    """O container de um banco não muda enquanto está no ar: a pasta continua montada com o nome da época."""
    for d in there:
        (tmp_path / d[1:]).mkdir()
    find = enginepitr._FIND.replace(" /", f" {tmp_path}/")
    assert subprocess.run(["sh", "-c", f'{find}; echo "$h"'], capture_output=True, text=True).stdout.strip() == f"{tmp_path}{used}"


def test_reader_account_is_renamed_not_duplicated():
    d = {"db_name": "loja", "db_user": "loja", "db_password": "x"}
    assert f"ALTER ROLE {MID}_leitura RENAME TO opsteira_leitura" in dbquery.prepare_reader({**d, "engine": "postgres"})[1]
    assert dbquery.prepare_reader({**d, "engine": "mysql"})[1].startswith(f"DROP USER IF EXISTS '{MID}_leitura'@'localhost'; CREATE USER IF NOT EXISTS 'opsteira_leitura'")


def test_old_command_still_works(tmp_path):
    """Quem atualiza pelo comando antigo termina a atualização por ele."""
    (tmp_path / f".{MID}").mkdir()
    (tmp_path / f".{MID}" / "panel.env").write_text("PANEL_ADMIN_PASSWORD=do-meio\nGRAFANA_ADMIN_PASSWORD=g\n")
    r = subprocess.run(["bash", str(ROOT / "scripts/opshub.sh"), "password"], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert "admin / do-meio" in r.stdout
