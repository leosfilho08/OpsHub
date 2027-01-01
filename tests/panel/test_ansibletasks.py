"""Ansible: repositórios de playbooks, modelos de tarefa, agenda e sequência."""
import json
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from helpers import Repo
from panel import ansiblerepos as R
from panel import jobs
from panel.ansiblejobs import typed
from panel.service import PanelError
from test_ansiblecfg import dev, FakeRun, ready, viewer, wait_job  # noqa: F401  (fixtures)

WEB = "---\n- name: Páginas\n  hosts: web\n  tasks:\n    - ansible.builtin.ping:\n"
ALL = "- hosts: all\n  tasks: []\n"


@pytest.fixture(autouse=True)
def _have_ansible(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: "/usr/bin/" + n)


@pytest.fixture
def books(tmp_path):
    r = Repo(tmp_path / "playbooks")
    (r.path / "roles/x/tasks").mkdir(parents=True)
    r.commit("playbooks", **{"web.yml": WEB, "tudo.yml": ALL, "vars.yml": "a: 1\n", "roles/x/tasks/main.yml": "- hosts: nada\n"})
    return r


@pytest.fixture
def repo_id(panel, admin, books):
    ready(panel, admin)
    return panel.ansible_repo_add(admin, {"name": "Meus", "url": str(books.path)})["id"]


def idle(panel, admin, timeout=10):
    """Espera a execução e a fila terminarem."""
    end = time.time() + timeout
    while time.time() < end:
        if not panel.ansible_jobs(admin)["running"] and not panel.db.q("SELECT 1 FROM ansible_queue") and not panel._ans_lock.locked():
            return panel.ansible_jobs(admin)["jobs"]
        time.sleep(0.03)
    raise AssertionError("não terminou")


def task(panel, admin, **d):
    return panel.ansible_task_save(admin, None, {"name": "Tarefa", "playbook": "site", "mode": "check", **d})["id"]


# ------------------------------------------------------------------ repositórios
def test_descobre_playbooks_e_grupos(panel, admin, repo_id):
    r = panel.ansible_repos(admin)[0]
    assert [(p["path"], p["title"], p["needs"]) for p in r["playbooks"]] == [("tudo.yml", "", []), ("web.yml", "Páginas", ["web"])]
    assert len(r["sha"]) == 40 and not r["runs_local"]


@pytest.mark.parametrize("text,hosts", [("- hosts: web:db\n", ["web", "db"]), ("- name: a\n  hosts: [web, 'db']\n", ["web", "db"]), ("- hosts:\n    - web\n    - db\n  tasks: []\n", ["web", "db"]),
                                        ("- hosts: web:!db  # nota\n", ["web"]), ("- hosts: \"{{ alvo }}\"\n", [])])
def test_leitura_de_hosts(text, hosts):
    assert R._hosts_of(text) == hosts


def test_marca_repositorio_que_roda_na_maquina_do_painel(tmp_path):
    (tmp_path / "a.yml").write_text("- hosts: all\n  tasks:\n    - command: id\n      delegate_to: localhost\n")
    assert R.find_playbooks(tmp_path)[1] is True


def test_atalho_para_fora_do_repositorio_e_ignorado(tmp_path):
    (tmp_path / "fora.yml").write_text(ALL)
    (tmp_path / "r").mkdir()
    (tmp_path / "r/x.yml").symlink_to(tmp_path / "fora.yml")
    assert R.find_playbooks(tmp_path / "r")[0] == []


def test_so_administrador_mexe_em_repositorio(panel, admin, dev, repo_id):  # noqa: F811
    for call in (lambda: panel.ansible_repo_add(dev, {}), lambda: panel.ansible_repo_update(dev, repo_id, {}), lambda: panel.ansible_repo_sync(dev, repo_id, {}),
                 lambda: panel.ansible_repo_news(dev, repo_id), lambda: panel.ansible_repo_delete(dev, repo_id)):
        with pytest.raises(PanelError) as e:
            call()
        assert e.value.status == 403


def test_repositorio_que_nao_abre_nao_fica_cadastrado(panel, admin, tmp_path):
    with pytest.raises(PanelError):
        panel.ansible_repo_add(admin, {"name": "Ruim", "url": str(tmp_path / "nada")})
    assert panel.ansible_repos(admin) == []


def test_credenciais_cifradas_mascaradas_e_presas_ao_endereco(panel, admin, books, repo_id, tmp_path):
    falso = "x" * 20
    panel.ansible_repo_update(admin, repo_id, {"token": falso, "vault_password": "cofre-forte"})
    raw = panel.db.conn.execute("SELECT token, vault_password FROM ansible_repos").fetchone()
    assert all(v.startswith("enc:") for v in raw)
    assert falso not in json.dumps(panel.ansible_repos(admin)) and panel.ansible_repos(admin)[0]["token_set"]
    outro = Repo(tmp_path / "outro")
    panel.ansible_repo_update(admin, repo_id, {"url": str(outro.path)})
    assert panel._ans_repo(repo_id)["token"] == ""          # o token do endereço antigo não vai para o novo
    with pytest.raises(PanelError):
        panel.ansible_repo_add(admin, {"name": "Senha na URL", "url": "https://u:p@exemplo.com/x.git"})


def test_novidades_so_valem_depois_de_atualizar(panel, admin, books, repo_id):
    old = panel.ansible_repos(admin)[0]["sha"]
    new = books.commit("troca o playbook", **{"tudo.yml": ALL + "# novo\n"})
    n = panel.ansible_repo_news(admin, repo_id)
    assert n["head"] == new and [c["subject"] for c in n["commits"]] == ["troca o playbook"]
    panel.ansible_runner = run = FakeRun()
    seen = []
    panel.ansible_runner = lambda argv, *a: seen.append(Path(argv[1]).read_text()) or run(argv, *a)
    wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml"})["id"])
    idle(panel, admin)
    assert panel.ansible_repos(admin)[0]["sha"] == old and "# novo" not in seen[0]
    panel.ansible_repo_sync(admin, repo_id, {"sha": new})
    wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml"})["id"])
    assert "# novo" in seen[1]


def test_dependencias_do_repositorio(panel, admin, books, repo_id):
    calls = []
    panel.ansible_galaxy = lambda argv, env, cwd: calls.append(argv) or (0, "")
    books.commit("req", **{"requirements.yml": "collections:\n  - name: a.b\nroles:\n  - name: c.d\n"})
    panel.ansible_repo_sync(admin, repo_id, {})
    assert [c[1] for c in calls] == ["collection", "role"]
    panel.ansible_galaxy = lambda *a: (1, "sem rede")
    assert "sem rede" in panel.ansible_repo_sync(admin, repo_id, {})["deps_error"]


# ------------------------------------------------------------------ execução de playbooks de fora
def test_playbook_de_fora_nao_recebe_segredos_nem_variaveis_do_opsteira(panel, admin, repo_id):
    panel.ansible_repo_update(admin, repo_id, {"vault_password": "cofre-forte"})
    seen = {}
    fake = FakeRun(changed=2, lines=["senha: valor-secreto cofre-forte"])

    def run(argv, env, cwd, *a):
        seen.update(vars=Path(next(x[1:] for x in argv if x.endswith("vars.json"))).read_text(), inv=json.loads(Path(argv[argv.index("-i") + 1]).read_text()), env=env, cwd=cwd, argv=argv,
                    vault=Path(argv[argv.index("--vault-password-file") + 1]).read_text())
        return fake(argv, env, cwd, *a)
    panel.ansible_runner = run
    tid = task(panel, admin, repo=repo_id, playbook="web.yml", mode="apply", groups={"web": ["worker1"]}, tags=["a"], vars=[{"name": "porta", "value": "8080"}, {"name": "senha", "value": "valor-secreto", "secret": True}])
    jid = panel.ansible_task_run(admin, tid)["id"]
    j = wait_job(panel, admin, jid)
    idle(panel, admin)
    assert j["status"] == "success" and j["task"] == "Tarefa" and j["repo"] == "Meus" and len(j["sha"]) == 40
    assert json.loads(seen["vars"]) == {"porta": 8080} and json.loads(fake.calls[0]["secret_text"]) == {"senha": "valor-secreto"}
    assert seen["inv"]["all"]["children"]["web"] == {"hosts": {"worker1": {}}} and seen["vault"] == "cofre-forte"
    assert "/repos/" in seen["cwd"] and "/repos/" in seen["env"]["ANSIBLE_ROLES_PATH"]
    assert "valor-secreto" not in j["log"] and "cofre-forte" not in j["log"] and "valor-secreto" not in " ".join(seen["argv"])
    left = {f.name for f in (Path(panel.cfg.data_dir) / "ansible/runs" / str(jid)).iterdir()}
    assert not left & {"vault.txt", "secrets.json", "vars.json", "inventory.yml"}


def test_mudanca_em_playbook_de_fora_nao_vira_desvio_do_opsteira(panel, admin, repo_id):
    panel.ansible_runner = FakeRun(changed=3)
    wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml"})["id"])
    idle(panel, admin)
    o = panel.ansible_overview()
    assert o["runs"][0]["playbook"] == "Meus: tudo.yml" and o["alerts"] == []


def test_dev_so_simula_playbook_de_fora_por_modelo(panel, admin, dev, repo_id):  # noqa: F811
    panel.ansible_runner = FakeRun()
    with pytest.raises(PanelError) as e:
        panel.ansible_start(dev, {"repo": repo_id, "playbook": "tudo.yml", "mode": "check"})
    assert e.value.status == 403
    tid = task(panel, admin, repo=repo_id, playbook="tudo.yml")
    assert wait_job(panel, admin, panel.ansible_task_run(dev, tid)["id"])["status"] == "success"


@pytest.mark.parametrize("d,msg", [({"playbook": "../../etc/x.yml"}, "não existe"), ({"playbook": "vars.yml"}, "não existe"), ({"playbook": "web.yml"}, "web"),
                                   ({"playbook": "web.yml", "groups": {"web": ["outro"]}}, "desconhecido"), ({"playbook": "tudo.yml", "tags": ["-e x"]}, "tag"), ({"playbook": "tudo.yml", "mode": "ping"}, "conexão")])
def test_pedidos_recusados(panel, admin, repo_id, d, msg):
    with pytest.raises(PanelError, match=msg):
        panel.ansible_start(admin, {"repo": repo_id, **d})


def test_variaveis_nao_vem_do_pedido_da_tela(panel, admin, repo_id):
    seen = []
    fake = FakeRun()
    panel.ansible_runner = lambda argv, *a: seen.append(Path(next(x[1:] for x in argv if x.endswith("vars.json"))).read_text()) or fake(argv, *a)
    wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml", "vars": [{"name": "x", "value": "1", "secret": False}]})["id"])
    assert seen == ["{}"]


def test_nenhum_servidor_atingido_nao_conta_como_sucesso(panel, admin, repo_id):
    panel.ansible_runner = lambda *a: 0          # terminou bem, mas sem relatório de nenhum servidor
    assert wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml"})["id"])["status"] == "nohosts"


def test_copia_local_some_e_volta_no_mesmo_commit(panel, admin, books, repo_id):
    sha = panel.ansible_repos(admin)[0]["sha"]
    books.commit("mais novo")
    shutil.rmtree(panel._ans_repo_dir(repo_id))
    panel.ansible_runner = FakeRun()
    j = wait_job(panel, admin, panel.ansible_start(admin, {"repo": repo_id, "playbook": "tudo.yml"})["id"])
    assert j["status"] == "success" and j["sha"] == sha


# ------------------------------------------------------------------ modelos
def test_modelo_guarda_segredo_cifrado_e_nao_devolve(panel, admin, dev, repo_id):  # noqa: F811
    d = {"name": "Com segredo", "repo": repo_id, "playbook": "tudo.yml", "mode": "check", "vars": [{"name": "senha", "value": "muito-secreta", "secret": True}, {"name": "url", "value": "http://interno"}]}
    tid = panel.ansible_task_save(admin, None, d)["id"]
    assert "muito-secreta" not in json.dumps(panel.ansible_tasks(admin)) and "interno" not in json.dumps(panel.ansible_tasks(dev))
    assert panel.db.conn.execute("SELECT vars FROM ansible_tasks").fetchone()[0].startswith("enc:")
    panel.ansible_task_save(admin, tid, {**d, "vars": [{"name": "senha", "value": "", "secret": True}]})        # em branco mantém o que estava
    assert panel._ans_task(tid)["vars"] == [{"name": "senha", "value": "muito-secreta", "secret": True}]


@pytest.mark.parametrize("d", [{"name": ""}, {"playbook": "outro"}, {"mode": "ping"}, {"schedule": "99 * * * *"}, {"schedule": "0 0 31 2 *"}, {"tags": ["nada"]}, {"limit": ["nada"]}, {"next_id": 999}])
def test_modelo_invalido_nao_salva(panel, admin, d):
    ready(panel, admin)
    with pytest.raises(PanelError):
        task(panel, admin, **d)
    assert panel.ansible_tasks(admin)["tasks"] == []


@pytest.mark.parametrize("v", [{"name": "1x", "value": "a"}, {"name": "x", "value": "{{ lookup('pipe','id') }}"}, {"name": "x", "value": "a\nb"}, {"name": "x", "value": "abc", "secret": True}, {"name": "x", "value": "", "secret": True}])
def test_variavel_invalida(panel, admin, repo_id, v):
    with pytest.raises(PanelError):
        task(panel, admin, repo=repo_id, playbook="tudo.yml", vars=[v])


def test_tipos_das_variaveis():
    assert [typed(x) for x in ("true", "8080", "1.10", "007", '["a", 1]', "[quebrado", "")] == [True, 8080, "1.10", "007", ["a", 1], "[quebrado", ""]


def test_permissoes_dos_modelos(panel, admin, dev, viewer):  # noqa: F811
    ready(panel, admin)
    aplica = task(panel, admin, name="Aplica", mode="apply")
    simula = task(panel, admin, name="Simula", next_id=aplica)
    for call in (lambda: panel.ansible_task_save(dev, None, {}), lambda: panel.ansible_task_delete(dev, simula), lambda: panel.ansible_task_schedule(dev, simula, True),
                 lambda: panel.ansible_task_run(dev, aplica), lambda: panel.ansible_task_run(dev, simula), lambda: panel.ansible_task_run(viewer, simula)):       # a simulação puxaria a aplicação
        with pytest.raises(PanelError) as e:
            call()
        assert e.value.status == 403


# ------------------------------------------------------------------ sequência
def test_sequencia_roda_em_ordem_e_para_na_falha(panel, admin):
    ready(panel, admin)
    c = task(panel, admin, name="C", mode="apply")
    b = task(panel, admin, name="B", next_id=c)
    a = task(panel, admin, name="A", next_id=b)
    panel.ansible_runner = FakeRun(changed=1)
    panel.ansible_task_run(admin, a)
    assert [(j["task"], j["status"], j["trigger"], j["actor"]) for j in reversed(idle(panel, admin))] == [("A", "drift", "manual", "admin"), ("B", "drift", "sequencia", "admin"), ("C", "success", "sequencia", "admin")]
    panel.ansible_runner = FakeRun(rc=2)
    panel.ansible_task_run(admin, a)
    assert [j["task"] for j in idle(panel, admin)[:2]] == ["A", "C"]
    assert panel.ansible_tasks(admin)["tasks"][0]["sequence"] == ["B", "C"]


def test_sequencia_nao_pode_dar_volta_e_apagar_desliga(panel, admin):
    ready(panel, admin)
    b = task(panel, admin, name="B")
    a = task(panel, admin, name="A", next_id=b)
    with pytest.raises(PanelError, match="nunca terminaria"):
        panel.ansible_task_save(admin, b, {"name": "B", "playbook": "site", "mode": "check", "next_id": a})
    panel.ansible_task_delete(admin, b)
    assert panel._ans_task(a)["next_id"] is None


# ------------------------------------------------------------------ agenda
SUNDAY = datetime(2026, 12, 27, 3, 0, 5)


def test_agenda_roda_uma_vez_no_minuto_certo(panel, admin):
    ready(panel, admin)
    tid = task(panel, admin, schedule="0 3 * * 0")
    panel.ansible_runner = FakeRun()
    panel.ansible_schedule_tick(SUNDAY.replace(minute=1))
    assert idle(panel, admin) == []
    panel.ansible_schedule_tick(SUNDAY)
    panel.ansible_schedule_tick(SUNDAY.replace(second=45))
    done = idle(panel, admin)
    assert [(j["task"], j["trigger"], j["actor"]) for j in done] == [("Tarefa", "agenda", "agenda")]
    t = panel.ansible_tasks(admin)["tasks"][0]
    assert t["schedule_text"] == "todo domingo às 03:00" and t["next_run_text"].endswith("03:00")
    panel.ansible_task_schedule(admin, tid, False)
    panel.ansible_schedule_tick(SUNDAY.replace(day=20))
    assert len(idle(panel, admin)) == 1


def test_agenda_espera_a_vez_quando_esta_ocupado(panel, admin):
    ready(panel, admin)
    task(panel, admin, schedule="0 3 * * *")
    hold = threading.Event()
    panel.ansible_runner = FakeRun(hold=hold)
    panel.ansible_start(admin, {"mode": "check"})
    panel.ansible_schedule_tick(SUNDAY)
    assert panel.ansible_tasks(admin)["tasks"][0]["queued"] and len(panel.ansible_jobs(admin)["jobs"]) == 1
    hold.set()
    assert [j["trigger"] for j in idle(panel, admin)] == ["agenda", "manual"]


def test_agendada_que_nao_comeca_aparece_no_historico_e_avisa(panel, admin):
    ready(panel, admin)
    task(panel, admin, schedule="0 3 * * *", limit=["worker1"])
    panel.ansible_save_config(admin, {"values": {}, "inventory": [{"name": "painel", "host": "203.0.113.10", "group": "control", "user": "ubuntu", "port": 22}]})
    assert "desconhecido" in panel.ansible_tasks(admin)["tasks"][0]["problem"]
    panel.ansible_schedule_tick(SUNDAY)
    j = panel.ansible_jobs(admin)["jobs"][0]
    assert j["status"] == "failed" and "Não começou" in panel.ansible_jobs(admin, j["id"])["log"]
    assert panel.db.one("SELECT 1 FROM inbox WHERE event='ansible.failed'") and not panel.db.q("SELECT 1 FROM ansible_queue")


def test_textos_e_proximas_datas_da_agenda():
    assert [jobs.describe(x) for x in ("0 3 * * 1,5", "30 4 1 * *")] == ["toda segunda-feira e sexta-feira às 03:00", "todo dia 1 do mês às 04:30"]
    after = datetime(2026, 12, 25, 10, 0)
    assert jobs.next_runs("0 3 * * 0", after, 2) == [datetime(2026, 12, 27, 3), datetime(2027, 1, 3, 3)]
    assert jobs.next_runs("*/30 10 * * *", after, 2) == [datetime(2026, 12, 25, 10, 30), datetime(2026, 12, 26, 10, 0)]


# ------------------------------------------------------------------ reinício do painel
def test_execucao_interrompida_pelo_reinicio(panel, admin):
    jid = panel.db.x("INSERT INTO ansible_jobs(status,mode,playbook,actor,started_at,log) VALUES('running','apply','site','admin',1,'x')")
    d = Path(panel.cfg.data_dir) / "ansible/runs" / str(jid)
    d.mkdir(parents=True)
    (d / "secrets.json").write_text("{}")
    panel.ansible_recover()
    j = panel.ansible_jobs(admin, jid)
    assert j["status"] == "failed" and "reiniciou" in j["log"] and not (d / "secrets.json").exists()


# ------------------------------------------------------------------ Semaphore no catálogo
def test_semaphore_no_catalogo_com_senha_gerada(panel):
    i = next(x for x in panel.catalog_search("Semaphore") if x["source"] == "embutido")
    env, generated = panel._resolve_env(panel.catalog_item(i["id"]), "sem", {})
    assert env["SEMAPHORE_DB_DIALECT"] == "sqlite" and list(generated) == ["SEMAPHORE_ADMIN_PASSWORD"] and not i["is_db"]


def test_pastas_sao_do_usuario_da_imagem():
    from panel.engine import DockerEngine
    e, calls = DockerEngine.__new__(DockerEngine), []
    e._run = lambda args, **k: calls.append(args) or (0, "1001\n" if args[0] == "image" else "")
    assert e.ensure_dirs("/dados", ["opsteira/svc-x/1"], "img:1")[0]
    assert calls[1][:5] == ["run", "--rm", "--user", "0", "--entrypoint"] and calls[1][-2:] == ["1001", "/b/opsteira/svc-x/1"]
