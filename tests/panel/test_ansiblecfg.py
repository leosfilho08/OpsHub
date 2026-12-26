"""Configuração gráfica do Ansible: catálogo x papéis, validação, segredos, inventário, execução (runner simulado) e histórico."""
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from helpers import ADMIN_PW
from panel import ansiblecfg as A
from panel import ansiblejobs
from panel.service import PanelError

ROOT = Path(__file__).resolve().parents[2] / "ansible"


def role_defaults():
    import yaml
    out = {}
    for f in list((ROOT / "roles").glob("*/defaults/main.yml")) + [ROOT / "playbooks/group_vars/all/main.yml"]:
        d = yaml.safe_load(f.read_text()) or {}
        for k, v in d.items():
            out.setdefault(k, v)
    return out


@pytest.fixture
def dev(panel, admin):
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    return panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])


@pytest.fixture
def viewer(panel, admin):
    panel.create_user(admin, "view1", "View-Senha-12345", "viewer")
    return panel.auth(panel.login("view1", "View-Senha-12345")[0])


GOOD_INV = [{"name": "painel", "host": "203.0.113.10", "group": "control", "user": "ubuntu", "port": 22},
            {"name": "worker1", "host": "203.0.113.21", "group": "workers", "user": "ubuntu", "port": 22}]


def ready(panel, admin, **over):
    """Configuração mínima válida: CIDR, servidores e segredos obrigatórios."""
    vals = {"admin_cidr": "198.51.100.7/32", **over}
    panel.ansible_save_config(admin, {"values": vals, "inventory": GOOD_INV})
    panel.ansible_set_secrets(admin, {"set": {"panel_admin_password": "Painel-Forte-123", "grafana_admin_password": "Graf-Forte-123"}})


class FakeRun:
    """Runner de mentira: guarda o que foi chamado e escreve o relatório como o plugin de callback faria."""
    def __init__(self, rc=0, changed=0, lines=(), hold=None):
        self.rc, self.changed, self.lines, self.hold, self.calls = rc, changed, lines, hold, []

    def __call__(self, argv, env, cwd, on_line, timeout, holder):
        sec = next(a[1:] for a in argv if a.startswith("@") and a.endswith("secrets.json"))
        self.calls.append({"argv": list(argv), "env": dict(env), "cwd": cwd, "secret_mode": oct(os.stat(sec).st_mode & 0o777), "secret_exists": Path(sec).exists(), "secret_text": Path(sec).read_text()})
        for ln in self.lines:
            on_line(ln)
        if self.hold:
            self.hold.wait(10)
        if env.get("TB_REPORT_FILE") and argv[0] == "ansible-playbook" and "--syntax-check" not in argv:
            Path(env["TB_REPORT_FILE"]).write_text(json.dumps({"playbook": "site.yml", "started_at": time.time(), "duration": 1.2, "ok": 10, "changed": self.changed, "failed": 0 if not self.rc else 1,
                                                               "unreachable": 0, "skipped": 0, "hosts": [{"name": "painel", "ok": 10, "changed": self.changed, "failed": 0, "unreachable": 0, "skipped": 0}], "failures": []}))
        return self.rc


def wait_job(panel, admin, jid, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        j = panel.ansible_jobs(admin, jid)
        if j["status"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("a execução não terminou")


@pytest.fixture(autouse=True)
def _have_ansible(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in ("ansible-playbook", "ansible") else None)


# ------------------------------------------------------------------ catálogo x playbooks
def test_catalogo_bate_com_os_papeis():
    """Toda variável do catálogo existe nos papéis/group_vars e tem o mesmo valor padrão; nada é gravado com nome errado."""
    d = role_defaults()
    assert d["registry_user"] == "{{ opshub_name }}" and "remote.origin.url" in d["panel_repo_url"]       # os dois dependem do servidor; o painel manda o valor
    d.update(registry_user=d["opshub_name"], panel_repo_url="")
    miss = [k for k, f in A.FIELDS.items() if not f.get("panel_only") and k not in d]
    assert not miss, f"variáveis do catálogo sem equivalente no Ansible: {miss}"
    diff = {k: (f["default"], d[k]) for k, f in A.FIELDS.items() if k in d and not f.get("panel_only") and d[k] != f["default"] and k != "admin_cidr"}
    assert not diff, f"padrões diferentes entre o catálogo e o Ansible: {diff}"
    blob = "\n".join(p.read_text() for p in ROOT.rglob("*") if p.suffix in (".yml", ".j2"))
    for s in A.SECRETS:
        assert s["key"] in blob, s["key"]
    for t in A.TAGS:
        assert f"tags: [{t}]" in blob, f"tag {t} não existe nos playbooks"


def test_nenhum_campo_aceita_injecao():
    for k, f in A.FIELDS.items():
        if f["type"] == "text":
            for bad in ("{{ lookup('pipe','id') }}", "a'b", 'a"b', "a\nb", "a`id`", "$(id)", "a\\b"):
                with pytest.raises(ValueError):
                    A.clean_value(f, bad)
    for s in A.SECRETS:
        for bad in ("abc{{x}}12345678", "abc'12345678AA", "abc$12345678AA", "abc 12345678AA", "abc\n12345678AA", "abc`id`12345678"):
            with pytest.raises(ValueError):
                A.clean_secret(s, bad)


def test_validacao_de_tipos():
    f = A.FIELDS
    assert A.clean_value(f["admin_cidr"], "203.0.113.7") == "203.0.113.7/32"
    assert A.clean_value(f["admin_cidr"], "10.0.0.0/8") == "10.0.0.0/8"
    with pytest.raises(ValueError):
        A.clean_value(f["admin_cidr"], "999.1.1.1")
    assert A.clean_value(f["common_public_ports"], "80\n443, 8000:8100") == ["80", "443", "8000:8100"]
    with pytest.raises(ValueError):
        A.clean_value(f["common_public_ports"], "80; rm -rf /")
    assert A.clean_value(f["ssh_max_auth_tries"], "4") == 4
    for bad in (0, 11, "x", True, "1.5"):
        with pytest.raises(ValueError):
            A.clean_value(f["ssh_max_auth_tries"], bad)
    assert A.clean_value(f["docker_install_method"], "apt") == "apt"
    with pytest.raises(ValueError):
        A.clean_value(f["docker_install_method"], "curl|sh")
    assert A.clean_value(f["allow_open_ssh"], "sim") is True
    with pytest.raises(ValueError):
        A.clean_value(f["allow_open_ssh"], "talvez")
    for bad in ("exemplo", "a b.com", "-x.com"):
        with pytest.raises(ValueError):
            A.clean_value(f["caddy_domain"], bad)
    assert A.clean_value(f["caddy_domain"], "opshub.empresa.com.br") == "opshub.empresa.com.br"


def test_inventario_validacao():
    ok = A.clean_host({"name": "Worker1", "host": "10.0.0.5", "group": "workers", "user": "ubuntu", "port": "2222"})
    assert ok == {"name": "worker1", "host": "10.0.0.5", "group": "workers", "user": "ubuntu", "port": 2222}
    assert A.clean_host({"name": "w", "host": "srv.empresa.com", "group": "control"})["host"] == "srv.empresa.com"
    for bad in ({"name": "w 1", "host": "1.1.1.1", "group": "workers"}, {"name": "w", "host": "1.1.1.1;id", "group": "workers"}, {"name": "w", "host": "a..b", "group": "workers"},
                {"name": "w", "host": "1.1.1.1", "group": "outro"}, {"name": "w", "host": "1.1.1.1", "group": "workers", "port": 70000}, {"name": "w", "host": "1.1.1.1", "group": "workers", "user": "Root;x"},
                {"name": "w", "host": "1.1.1.1\nansible_become=yes", "group": "workers"}):
        with pytest.raises(ValueError):
            A.clean_host(bad)


# ------------------------------------------------------------------ gravação e permissões
def test_somente_admin_edita(panel, admin, dev, viewer):
    for u in (dev, viewer):
        with pytest.raises(PanelError) as e:
            panel.ansible_save_config(u, {"values": {"timezone": "America/Recife"}})
        assert e.value.args and "permissão" in str(e.value)
        with pytest.raises(PanelError):
            panel.ansible_set_secrets(u, {"set": {"k3s_token": "x" * 20}})
        with pytest.raises(PanelError):
            panel.ansible_generate_secret(u, {"key": "k3s_token"})
        with pytest.raises(PanelError):
            panel.ansible_reveal_secret(u, "k3s_token")
    assert panel.ansible_config(viewer)["can_edit"] is False
    assert panel.ansible_config(admin)["can_edit"] is True


def test_salvar_guarda_so_o_que_difere_do_padrao_e_recusa_erros(panel, admin):
    r = panel.ansible_save_config(admin, {"values": {"admin_cidr": "198.51.100.7", "fail2ban_maxretry": 4}, "inventory": GOOD_INV, "note": "primeira"})
    assert set(r["changed"]) == {"admin_cidr", "fail2ban_maxretry"}
    saved = json.loads(panel.db.setting("ansible_values"))
    assert saved == {"admin_cidr": "198.51.100.7/32", "fail2ban_maxretry": 4}
    cfg = panel.ansible_config(admin)
    assert cfg["values"]["admin_cidr"] == "198.51.100.7/32" and cfg["values"]["timezone"] == "America/Recife"
    with pytest.raises(PanelError) as e:
        panel.ansible_save_config(admin, {"values": {"ssh_max_auth_tries": 99, "caddy_domain": "{{x}}"}})
    assert "corrija" in str(e.value)
    with pytest.raises(PanelError):
        panel.ansible_save_config(admin, {"values": {"variavel_inventada": 1}})
    with pytest.raises(PanelError):
        panel.ansible_save_config(admin, {"values": {}, "inventory": GOOD_INV + [GOOD_INV[0]]})
    assert json.loads(panel.db.setting("ansible_values")) == saved       # recusado = nada mudou


def test_avisos_do_que_falta_e_do_que_e_arriscado(panel, admin):
    f = panel.ansible_config(admin)["findings"]
    msgs = " ".join(x["msg"] for x in f if x["level"] == "error")
    assert "admin_cidr" in msgs and "servidor de controle" in msgs and "Senha do administrador" in msgs
    panel.ansible_save_config(admin, {"values": {"admin_cidr": "0.0.0.0/0"}, "inventory": GOOD_INV})
    assert any("aberto ao mundo" in x["msg"] and x["level"] == "error" for x in panel.ansible_config(admin)["findings"])
    panel.ansible_save_config(admin, {"values": {"allow_open_ssh": True}})
    lv = {x["key"]: x["level"] for x in panel.ansible_config(admin)["findings"]}
    assert lv["allow_open_ssh"] == "warn"
    # AllowUsers sem o usuário do Ansible trancaria todos para fora
    panel.ansible_save_config(admin, {"values": {"ssh_allow_users": ["alguem"]}})
    assert any("perderia o acesso" in x["msg"] for x in panel.ansible_config(admin)["findings"])
    # recursos ligados exigem seus campos e segredos
    panel.ansible_save_config(admin, {"values": {"caddy_enabled": True, "backup_enabled": True, "k3s_enabled": True}})
    m = " ".join(x["msg"] for x in panel.ansible_config(admin)["findings"] if x["level"] == "error")
    assert "HTTPS ligado sem domínio" in m and "sem destino" in m and "Kubernetes: servidor" in m and "Token do cluster" in m and "repositório de backup" in m


def test_validar_ao_vivo_nao_grava(panel, admin, viewer):
    r = panel.ansible_validate(viewer, {"values": {"admin_cidr": "xx"}})
    assert r["findings"][0]["level"] == "error"
    r = panel.ansible_validate(viewer, {"values": {"admin_cidr": "198.51.100.7/32"}, "inventory": GOOD_INV})
    assert not any(x["key"] == "admin_cidr" and x["level"] == "error" for x in r["findings"])
    assert not panel.db.setting("ansible_values")


# ------------------------------------------------------------------ segredos
def test_segredos_sao_so_de_escrita_e_cifrados(panel, admin):
    panel.ansible_set_secrets(admin, {"set": {"panel_admin_password": "Painel-Forte-123"}})
    cfg = panel.ansible_config(admin)
    assert "Painel-Forte-123" not in json.dumps(cfg)
    assert next(s for s in cfg["secrets"] if s["key"] == "panel_admin_password")["set"] is True
    raw = panel.db.conn.execute("SELECT value FROM settings WHERE key='ansible_secrets'").fetchone()[0]
    assert raw.startswith("enc:") and "Painel-Forte" not in raw
    assert "Painel-Forte-123" not in json.dumps(panel.audit_log())
    # vazio não apaga; "clear" apaga
    panel.ansible_set_secrets(admin, {"set": {"panel_admin_password": ""}})
    assert panel.ansible_reveal_secret(admin, "panel_admin_password")["value"] == "Painel-Forte-123"
    assert any(a["action"] == "ansible.segredo.revelado" for a in panel.audit_log())
    panel.ansible_set_secrets(admin, {"clear": ["panel_admin_password"]})
    with pytest.raises(PanelError):
        panel.ansible_reveal_secret(admin, "panel_admin_password")
    for bad in ({"panel_admin_password": "curta1A"}, {"panel_admin_password": "semnumeroAAAAAA"}, {"k3s_token": "x{{y}}" * 4}, {"inventado": "x"}):
        with pytest.raises(PanelError):
            panel.ansible_set_secrets(admin, {"set": bad})


def test_gerar_segredo_forte_devolve_uma_vez(panel, admin):
    r = panel.ansible_generate_secret(admin, {"key": "backup_restic_password"})
    v = r["value"]
    assert len(v) >= 20 and re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v)
    assert A.clean_secret(next(s for s in A.SECRETS if s["key"] == "backup_restic_password"), v) == v
    assert v not in json.dumps(panel.ansible_config(admin))
    assert any(a["action"] == "ansible.segredo.gerado" for a in panel.audit_log()) and v not in json.dumps(panel.audit_log())
    with pytest.raises(PanelError):
        panel.ansible_generate_secret(admin, {"key": "backup_s3_secret_key"})


# ------------------------------------------------------------------ arquivos gerados
def test_preview_sem_segredos_e_sem_campos_so_do_painel(panel, admin):
    ready(panel, admin, ssh_key_path="/var/lib/opshub/.ssh/id_ed25519", drift_every_days=7, caddy_domain="x.empresa.com", docker_log_max_size="20m")
    p = panel.ansible_preview(admin)
    assert 'admin_cidr: "198.51.100.7/32"' in p["vars_yaml"] and 'docker_log_max_size: "20m"' in p["vars_yaml"]
    assert "ssh_key_path" not in p["vars_yaml"] and "drift_every_days" not in p["vars_yaml"]
    assert "caddy_domain" not in p["vars_yaml"]                       # caddy desligado: variáveis dependentes ficam de fora
    blob = json.dumps(p)
    assert "Painel-Forte-123" not in blob and "Graf-Forte-123" not in blob
    assert "[control]" in p["inventory"] and "worker1 ansible_host=203.0.113.21" in p["inventory"]
    assert set(p["secrets_defined"]) == {"panel_admin_password", "grafana_admin_password"}
    import yaml
    assert yaml.safe_load(p["vars_yaml"])["common_public_ports"] == ["80", "443"]


def test_yaml_nao_vira_booleano_nem_numero_por_engano():
    import yaml
    d = {"a": "no", "b": "1e3", "c": "yes", "d": "003", "e": ["80", "443"], "f": True, "g": 5, "h": ""}
    assert yaml.safe_load(A.to_yaml(d)) == d


# ------------------------------------------------------------------ execução
def test_simular_nao_vaza_segredos_e_registra_desvio(panel, admin, dev):
    ready(panel, admin)
    fake = FakeRun(changed=3, lines=["TASK [x] ***", "senha Painel-Forte-123 apareceu por engano", "token ghp_" + "a" * 36])
    panel.ansible_runner = fake
    r = panel.ansible_start(dev, {"mode": "check", "playbook": "site", "tags": ["common", "docker"], "limit": ["worker1"]})     # dev pode simular
    j = wait_job(panel, admin, r["id"])
    c = fake.calls[0]
    assert j["status"] == "drift" and j["summary"]["changed"] == 3
    assert "--check" in c["argv"] and "--diff" in c["argv"] and c["argv"][c["argv"].index("--tags") + 1] == "common,docker" and c["argv"][c["argv"].index("--limit") + 1] == "worker1"
    flat = " ".join(c["argv"]) + json.dumps(c["env"])
    assert "Painel-Forte-123" not in flat and "Graf-Forte-123" not in flat                  # nada de segredo em argv nem env
    assert c["secret_mode"] == "0o600" and json.loads(c["secret_text"])["panel_admin_password"] == "Painel-Forte-123"
    log = j["log"]
    assert "Painel-Forte-123" not in log and "***" in log and "ghp_" not in log
    run_dir = Path(panel.cfg.data_dir) / "ansible" / "runs" / str(r["id"])
    assert not (run_dir / "secrets.json").exists() and not (run_dir / "vars.json").exists()     # segredos não ficam em disco
    runs = panel.ansible_overview()["runs"]
    assert runs and runs[0]["check_mode"] is True and runs[0]["changed"] == 3 and runs[0]["source"] == "painel:dev1"
    assert any(a["key"] == "ansible.drift" for a in panel.ansible_overview()["alerts"])


def test_aplicar_exige_admin_e_configuracao_valida(panel, admin, dev):
    with pytest.raises(PanelError) as e:
        panel.ansible_start(admin, {"mode": "apply", "playbook": "site"})
    assert "resolva antes" in str(e.value)                            # sem CIDR/segredos/servidores
    ready(panel, admin)
    with pytest.raises(PanelError) as e:
        panel.ansible_start(dev, {"mode": "apply", "playbook": "site"})
    assert "permissão" in str(e.value)
    panel.ansible_runner = FakeRun()
    r = panel.ansible_start(admin, {"mode": "apply", "playbook": "site"})
    j = wait_job(panel, admin, r["id"])
    assert j["status"] == "success" and "--check" not in panel_calls(panel)
    ev = json.loads(json.dumps(panel.ansible_overview()["runs"][0]))
    assert ev["check_mode"] is False and ev["status"] == "ok"
    for bad in ({"mode": "rm"}, {"mode": "apply", "playbook": "../x"}, {"mode": "check", "tags": ["x;id"]}, {"mode": "check", "limit": ["desconhecido"]}, {"mode": "check", "playbook": "update", "version": "a;b"}):
        with pytest.raises(PanelError):
            panel.ansible_start(admin, bad)


def panel_calls(panel):
    return " ".join(panel.ansible_runner.calls[-1]["argv"])


def test_uma_execucao_por_vez_e_cancelar(panel, admin):
    ready(panel, admin)
    hold = threading.Event()
    panel.ansible_runner = FakeRun(hold=hold)
    r = panel.ansible_start(admin, {"mode": "check", "playbook": "site"})
    time.sleep(0.2)
    with pytest.raises(PanelError) as e:
        panel.ansible_start(admin, {"mode": "check", "playbook": "site"})
    assert e.value.args[0] and "em andamento" in str(e.value)
    assert panel.ansible_jobs(admin)["running"] is True
    hold.set()
    wait_job(panel, admin, r["id"])
    assert panel.ansible_jobs(admin)["running"] is False
    with pytest.raises(PanelError):
        panel.ansible_cancel(admin, r["id"])                          # já terminou
    # cancelar de verdade: o runner de mentira respeita holder["kill"]
    hold2 = threading.Event()

    def runner(argv, env, cwd, on_line, timeout, holder):
        orig = holder["kill"]
        holder["kill"] = lambda: (orig(), hold2.set())
        hold2.wait(10)
        return 143
    panel.ansible_runner = runner
    r2 = panel.ansible_start(admin, {"mode": "check", "playbook": "site"})
    time.sleep(0.2)
    panel.ansible_cancel(admin, r2["id"])
    assert wait_job(panel, admin, r2["id"])["status"] == "cancelled"


def test_falha_vira_alerta_e_notificacao(panel, admin):
    ready(panel, admin)
    panel.ansible_runner = FakeRun(rc=2)
    r = panel.ansible_start(admin, {"mode": "apply", "playbook": "site"})
    assert wait_job(panel, admin, r["id"])["status"] == "failed"
    assert any(a["key"] == "ansible.failed" for a in panel.ansible_overview()["alerts"])


def test_atualizar_painel_so_precisa_do_servidor_de_controle(panel, admin):
    panel.ansible_save_config(admin, {"values": {}, "inventory": GOOD_INV})                # sem CIDR e sem segredos: não importa para o update
    fake = FakeRun()
    panel.ansible_runner = fake
    r = panel.ansible_start(admin, {"mode": "check", "playbook": "update", "version": "v1.2.3"})
    wait_job(panel, admin, r["id"])
    a = fake.calls[0]["argv"]
    assert a[1].endswith("playbooks/update.yml") and "--tags" not in a


def test_ping_usa_modulo_ansible(panel, admin, dev):
    panel.ansible_save_config(admin, {"values": {}, "inventory": GOOD_INV})
    fake = FakeRun()
    panel.ansible_runner = fake
    r = panel.ansible_start(dev, {"mode": "ping"})
    wait_job(panel, admin, r["id"])
    a = fake.calls[0]["argv"]
    assert a[:5] == ["ansible", "all", "-m", "ansible.builtin.ping", "-i"]


def test_sem_ansible_instalado_explica_como_instalar(panel, admin, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    with pytest.raises(PanelError) as e:
        panel.ansible_start(admin, {"mode": "syntax"})
    assert "apt install" in str(e.value)


def test_inventario_do_ansible_tem_chave_e_politica_ssh(panel, admin):
    ready(panel, admin, ssh_key_path="/var/lib/opshub/.ssh/id_ed25519", ssh_host_key_policy="yes")
    doc = panel._ans_inventory_doc(panel._ans_inventory(), panel._ans_values())
    assert doc["all"]["children"]["control"]["hosts"]["painel"]["ansible_host"] == "203.0.113.10"
    assert doc["all"]["vars"]["ansible_ssh_private_key_file"] == "/var/lib/opshub/.ssh/id_ed25519"
    assert "StrictHostKeyChecking=yes" in doc["all"]["vars"]["ansible_ssh_common_args"] and "BatchMode=yes" in doc["all"]["vars"]["ansible_ssh_common_args"]


def test_desvio_agendado(panel, admin):
    ready(panel, admin, drift_every_days=7)
    fake = FakeRun(changed=1)
    panel.ansible_runner = fake
    panel.ansible_drift_tick()
    time.sleep(0.5)
    deadline = time.time() + 10
    while panel.ansible_jobs(admin)["running"] and time.time() < deadline:
        time.sleep(0.05)
    jobs = panel.ansible_jobs(admin)["jobs"]
    assert len(jobs) == 1 and jobs[0]["actor"] == "agendador" and jobs[0]["mode"] == "check"
    panel.ansible_drift_tick()                                         # ainda dentro dos 7 dias: não roda de novo
    time.sleep(0.3)
    assert len(panel.ansible_jobs(admin)["jobs"]) == 1


def test_desvio_desligado_por_padrao(panel, admin):
    ready(panel, admin)
    panel.ansible_runner = FakeRun()
    panel.ansible_drift_tick()
    assert panel.ansible_jobs(admin)["jobs"] == []


# ------------------------------------------------------------------ versões
def test_versoes_diff_e_restaurar(panel, admin):
    panel.ansible_save_config(admin, {"values": {"fail2ban_maxretry": 4}, "inventory": GOOD_INV, "note": "v1"})
    panel.ansible_save_config(admin, {"values": {"fail2ban_maxretry": 6, "docker_log_max_size": "20m"}, "note": "v2"})
    panel.ansible_save_config(admin, {"values": {"fail2ban_maxretry": 6}})                  # sem mudança: não cria versão
    vs = panel.ansible_versions(admin)
    assert len(vs) == 2 and vs[0]["note"] == "v2"
    ch = {c["key"]: (c["from"], c["to"]) for c in vs[0]["changes"]}
    assert ch["fail2ban_maxretry"] == (4, 6) and ch["docker_log_max_size"] == ("10m", "20m")
    panel.ansible_restore_version(admin, vs[1]["id"])
    v = panel.ansible_config(admin)["values"]
    assert v["fail2ban_maxretry"] == 4 and v["docker_log_max_size"] == "10m"
    assert any("restaurou" in x["note"] for x in panel.ansible_versions(admin))
    with pytest.raises(PanelError):
        panel.ansible_restore_version(admin, 9999)


def test_versoes_nao_guardam_segredos(panel, admin):
    ready(panel, admin)
    rows = panel.db.q("SELECT values_json, inventory FROM ansible_cfg_versions")
    assert rows and "Painel-Forte-123" not in json.dumps(rows) and "Graf-Forte" not in json.dumps(rows)


def test_importar_servidores_do_painel(panel, admin):
    panel.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at) VALUES('Worker A','10.1.1.9','deploy',2200,?)", (time.time(),))
    r = panel.ansible_import_servers(admin)
    assert r["servers"] == [{"name": "worker-a", "host": "10.1.1.9", "group": "workers", "user": "deploy", "port": 2200}]
    panel.ansible_save_config(admin, {"values": {}, "inventory": r["servers"]})
    assert panel.ansible_import_servers(admin)["servers"] == []        # já está no inventário


def test_perfis_prontos(panel, admin):
    r = panel.ansible_apply_preset(admin, {"preset": "producao"})
    assert r["values"]["backup_enabled"] is True and r["values"]["allow_open_ssh"] is False
    for p in A.PRESETS.values():
        for k, v in p["values"].items():
            assert A.clean_value(A.FIELDS[k], v) == v, k
    with pytest.raises(PanelError):
        panel.ansible_apply_preset(admin, {"preset": "inexistente"})


# ------------------------------------------------------------------ HTTP e Ansible de verdade
def test_http_rotas_e_permissoes(panel, admin, dev, viewer):
    import urllib.request
    from http.server import ThreadingHTTPServer
    from panel.api import make_handler
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def call(user, method, path, body=None):
            tok = panel.login(user["username"], {"admin": ADMIN_PW, "dev1": "Dev-Senha-12345", "view1": "View-Senha-12345"}[user["username"]])[0]
            req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
        assert call(viewer, "GET", "/api/ansible/config")[0] == 200
        assert call(viewer, "PUT", "/api/ansible/config", {"values": {}})[0] == 403
        assert call(dev, "PUT", "/api/ansible/secrets", {"set": {"k3s_token": "x" * 20}})[0] == 403
        assert call(viewer, "POST", "/api/ansible/start", {"mode": "check"})[0] == 403
        assert call(admin, "PUT", "/api/ansible/config", {"values": {"admin_cidr": "198.51.100.7/32"}, "inventory": GOOD_INV})[0] == 200
        s, body = call(viewer, "GET", "/api/ansible/preview")
        assert s == 200 and "198.51.100.7" in body["vars_yaml"]
        assert call(viewer, "GET", "/api/ansible/secrets/k3s_token")[0] == 403
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.skipif(not shutil.which("ansible-playbook") or not Path("/usr/local/bin/ansible-playbook").exists() and not Path("/usr/bin/ansible-playbook").exists(), reason="Ansible não instalado")
def test_ansible_de_verdade_valida_a_sintaxe(panel, admin, monkeypatch):
    monkeypatch.undo()                                                # volta o shutil.which real
    if not shutil.which("ansible-playbook"):
        pytest.skip("Ansible não instalado")
    ready(panel, admin)
    panel.ansible_runner = ansiblejobs.default_runner
    r = panel.ansible_start(admin, {"mode": "syntax", "playbook": "site"})
    j = wait_job(panel, admin, r["id"], 120)
    assert j["status"] == "success", j["log"][-1500:]
    assert "playbook:" in j["log"]
    r = panel.ansible_start(admin, {"mode": "syntax", "playbook": "update"})
    assert wait_job(panel, admin, r["id"], 120)["status"] == "success"


# ------------------------------------------------------------------ hospedagem gratuita / pouca memória
def test_hosting_section_preset_and_roles_files():
    assert {"cloud_provider", "common_swap_mb", "common_swappiness"} <= set(A.FIELDS)
    p = A.PRESETS["pouca_ram"]["values"]
    assert p["common_swap_mb"] == 2048 and p["common_auditd"] is False
    for k, v in p.items():
        assert k in A.FIELDS, k
    base = ansiblejobs.PROJECT_ANSIBLE / "roles" / "common" / "tasks"
    main = (base / "main.yml").read_text()
    assert "swap.yml" in main and "oracle.yml" in main and "cloud_provider" in main
    swap = (base / "swap.yml").read_text()
    assert "0600" in swap and "swaptotal_mb" in swap and "fstab" in swap.lower() and "memtotal_mb" in swap
    assert "iptables" in (base / "oracle.yml").read_text()


def test_docker_repo_follows_cpu_architecture_for_arm():
    docker = (Path(__file__).resolve().parents[2] / "ansible/roles/docker/tasks/main.yml").read_text()
    assert "aarch64" in docker and "arm64" in docker and "amd64" in docker
