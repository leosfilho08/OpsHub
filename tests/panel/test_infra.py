"""Integração OpenTofu/Terraform: workspaces, variáveis, plan→apply com gate, segurança."""
import json
import re
from pathlib import Path

import pytest

from panel import infra
from panel.service import PanelError

PROJECT = Path(__file__).resolve().parents[2] / "infra" / "tofu"

PLAN_JSON = {"resource_changes": [
    {"address": "aws_vpc.main", "type": "aws_vpc", "change": {"actions": ["create"]}},
    {"address": "aws_instance.worker[0]", "type": "aws_instance", "change": {"actions": ["create"]}},
    {"address": "aws_s3_bucket.b", "type": "aws_s3_bucket", "change": {"actions": ["update"]}},
    {"address": "aws_lb.old", "type": "aws_lb", "change": {"actions": ["delete", "create"]}},
    {"address": "aws_x.same", "type": "aws_x", "change": {"actions": ["no-op"]}}]}


class FakeTofu:
    """Simula o OpenTofu: grava o arquivo de plan e registra cada comando e as variáveis de ambiente recebidas."""
    def __init__(self):
        self.calls, self.envs, self.fail_on, self.plan_rc, self.state = [], [], None, 2, False
        self.outputs = {"worker_public_ips": {"value": ["10.0.0.5", "10.0.0.6"], "type": "list"}, "db_password": {"value": "x", "sensitive": True}, "alb_dns_name": {"value": "alb.example", "type": "string"}}

    def __call__(self, cmd, cwd, env, timeout, on_line):
        args = [a for a in cmd[2:]] if len(cmd) > 2 else cmd[1:]
        self.calls.append(cmd)
        self.envs.append(env)
        verb = args[0] if args else "version"
        if cmd[1:2] == ["version"]:
            on_line("OpenTofu v1.8.0")
            return 0
        if self.fail_on == verb:
            on_line(f"Error: {verb} falhou")
            return 1
        if verb == "init":
            on_line("Initializing...")
            (Path(env["TF_DATA_DIR"])).mkdir(parents=True, exist_ok=True)
            return 0
        if verb == "validate":
            on_line("Success! The configuration is valid.")
            return 0
        if verb == "plan":
            out = [a for a in args if a.startswith("-out=")][0][5:]
            Path(out).write_text("PLAN" + out + ("-destroy" if "-destroy" in args else ""))
            on_line("Plan: 3 to add")
            on_line("senha-super-secreta aparece aqui")
            return self.plan_rc
        if verb == "show":
            on_line(json.dumps(PLAN_JSON))
            return 0
        if verb == "apply":
            on_line("Apply complete!")
            st = [a for a in args if a.startswith("-state=")][0][7:]
            Path(st).write_text('{"version":4,"resources":[{"type":"aws_vpc"}], "pad":"' + "x" * 300 + '"}')
            self.state = True
            return 0
        if verb == "output":
            on_line(json.dumps(self.outputs))
            return 0
        if verb == "state":
            on_line("aws_vpc.main")
            return 0
        return 0


@pytest.fixture
def tofu(panel, monkeypatch):
    f = FakeTofu()
    panel.infra_runner = f
    panel.infra_bin_override = "/usr/bin/tofu"
    return f


@pytest.fixture
def ws(panel, admin, tofu):
    return panel.infra_create(admin, {"name": "lab", "path": str(PROJECT), "var_file": "envs/floci.tfvars"})


def test_parse_variables_from_real_code():
    text = "\n".join(f.read_text() for f in sorted(PROJECT.glob("*.tf")))
    vs = {v["name"]: v for v in infra.parse_variables(text)}
    assert vs["worker_count"]["type"] == "number" and vs["worker_count"]["default"] == "1" and vs["worker_count"]["validation"]
    assert "0 e 10" in vs["worker_count"]["validation_msg"]
    assert vs["ssh_public_key"]["required"] is True
    assert vs["use_emulator"]["type"] == "bool" and vs["region"]["description"] == ""
    assert vs["tags"]["type"].startswith("map")
    outs = {o["name"] for o in infra.parse_outputs(text)}
    assert {"worker_public_ips", "alb_dns_name", "control_public_ip"} <= outs
    assert any(r["type"] == "aws_vpc" for r in infra.parse_resources(text))


def test_coerce_types():
    assert infra.coerce("3", "number") == 3 and infra.coerce("true", "bool") is True and infra.coerce("2.5", "number") == 2.5
    assert infra.coerce('{"a":"b"}', "map(string)") == {"a": "b"} and infra.coerce('["x"]', "list(string)") == ["x"]
    for bad, t in (("abc", "number"), ("talvez", "bool"), ("[1]", "map(string)"), ("{}", "list(string)"), ("a\nb", "string")):
        with pytest.raises(Exception):
            infra.coerce(bad, t)


def test_discover_and_create_rules(panel, admin, tofu, tmp_path):
    found = panel.infra_discover(admin)
    assert any(f["path"] == str(PROJECT) for f in found)
    with pytest.raises(PanelError):
        panel.infra_create(admin, {"name": "fora", "path": str(tmp_path)})  # fora das raízes permitidas
    with pytest.raises(PanelError):
        panel.infra_create(admin, {"name": "x", "path": str(PROJECT)})
    with pytest.raises(PanelError):
        panel.infra_create(admin, {"name": "ok-nome", "path": str(PROJECT), "var_file": "../../etc/passwd"})
    with pytest.raises(PanelError):
        panel.infra_create(admin, {"name": "ok-nome", "path": str(PROJECT / ".." / ".." / "etc")})
    c = panel.infra_create(admin, {"name": "copia", "copy_from": str(PROJECT)})
    assert Path(c["path"]).parent.name == "infra-workspaces" and "main.tf" in c["files"]


def test_view_has_variables_and_files(panel, admin, ws):
    v = panel.infra_view(ws["id"])
    names = {x["name"] for x in v["variables"]}
    assert {"worker_count", "ssh_public_key", "use_emulator"} <= names
    assert "envs/floci.tfvars" in v["var_files"] and "main.tf" in v["files"]
    assert v["initialized"] is False and v["plan_ready"] is None


def test_set_vars_validates_and_hides_secrets(panel, admin, ws):
    v = panel.infra_set_vars(admin, ws["id"], {"values": {"worker_count": "3", "ssh_public_key": "ssh-ed25519 AAAA"}})
    wc = [x for x in v["variables"] if x["name"] == "worker_count"][0]
    assert wc["value"] == 3 and wc["set"]
    with pytest.raises(PanelError):
        panel.infra_set_vars(admin, ws["id"], {"values": {"nao_existe": "1"}})
    with pytest.raises(PanelError):
        panel.infra_set_vars(admin, ws["id"], {"values": {"worker_count": "muitos"}})
    # limpar com vazio
    v = panel.infra_set_vars(admin, ws["id"], {"values": {"worker_count": ""}})
    assert [x for x in v["variables"] if x["name"] == "worker_count"][0]["set"] is False
    panel.create_user(admin, "dev1", "Devs-Teste-12345", "dev")
    d = panel.auth(panel.login("dev1", "Devs-Teste-12345")[0])
    with pytest.raises(PanelError):
        panel.infra_set_vars(d, ws["id"], {"values": {"worker_count": "2"}})


def run(panel, admin, ws, action, **kw):
    r = panel.infra_action(admin, ws["id"], action, {"wait": True, **kw})
    return panel.infra_run(admin, r["run_id"])


def test_plan_apply_flow_with_gate(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "ssh-ed25519 AAAA"}})
    assert run(panel, admin, ws, "init")["status"] == "success"
    # apply sem plan é recusado
    with pytest.raises(PanelError):
        panel.infra_action(admin, ws["id"], "apply", {})
    p = run(panel, admin, ws, "plan")
    assert p["status"] == "success"
    s = p["summary"]
    assert (s["add"], s["change"], s["destroy"]) == (3, 1, 1)
    assert {c["action"] for c in s["changes"]} == {"create", "update", "replace"} and len(s["changes"]) == 4
    assert panel.infra_view(ws["id"])["plan_ready"]["id"] == p["id"]
    a = run(panel, admin, ws, "apply", plan_id=p["id"])
    assert a["status"] == "success"
    applied_cmd = [c for c in tofu.calls if "apply" in c][0]
    assert applied_cmd[-1].endswith(f"plan-{p['id']}.tfplan") and "-auto-approve" in applied_cmd
    # o mesmo plan não pode ser aplicado duas vezes
    with pytest.raises(PanelError):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p["id"]})
    assert panel.infra_view(ws["id"])["has_state"]


def test_apply_blocked_when_inputs_change_or_plan_tampered(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    p = run(panel, admin, ws, "plan")
    panel.infra_set_vars(admin, ws["id"], {"values": {"worker_count": "5"}})
    with pytest.raises(PanelError, match="variáveis mudaram"):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p["id"]})
    p2 = run(panel, admin, ws, "plan")
    (panel.cfg.data_dir / "infra" / str(ws["id"]) / f"plan-{p2['id']}.tfplan").write_text("adulterado")
    with pytest.raises(PanelError, match="mudou"):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p2["id"]})
    p3 = run(panel, admin, ws, "plan")
    p4 = run(panel, admin, ws, "plan")
    with pytest.raises(PanelError, match="mais nova"):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p3["id"]})
    assert p4["status"] == "success"


def test_apply_requires_admin_and_plan_expires(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    p = run(panel, admin, ws, "plan")
    panel.create_user(admin, "dev1", "Devs-Teste-12345", "dev")
    d = panel.auth(panel.login("dev1", "Devs-Teste-12345")[0])
    assert panel.infra_action(d, ws["id"], "plan", {"wait": True})["run_id"]  # dev pode planejar
    with pytest.raises(PanelError):
        panel.infra_action(d, ws["id"], "apply", {"plan_id": p["id"]})
    with pytest.raises(PanelError):
        panel.infra_action(d, ws["id"], "plan-destroy", {})
    panel.db.x("UPDATE infra_runs SET started_at=started_at-100000 WHERE id=?", (p["id"],))
    with pytest.raises(PanelError):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p["id"]})


def test_destroy_needs_name_confirmation(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    p = run(panel, admin, ws, "plan-destroy")
    assert p["summary"]["mode"] == "destroy" and "-destroy" in [c for c in tofu.calls if "plan" in c][-1]
    with pytest.raises(PanelError, match="digite o nome"):
        panel.infra_action(admin, ws["id"], "apply", {"plan_id": p["id"], "confirm": "errado"})
    assert run(panel, admin, ws, "apply", plan_id=p["id"], confirm="lab")["status"] == "success"


def test_missing_required_variable_blocks_plan(panel, admin, ws, monkeypatch):
    monkeypatch.delenv("TF_VAR_ssh_public_key", raising=False)
    with pytest.raises(PanelError, match="ssh_public_key"):
        panel.infra_action(admin, ws["id"], "plan", {})
    assert ("infra", ws["id"]) not in panel._running  # não deixa o lock preso


def test_secret_vars_via_env_never_in_files_or_logs(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k", "db_password": "senha-super-secreta"}}) if any(
        v["name"] == "db_password" for v in panel.infra_view(ws["id"])["variables"]) else None
    # cria um workspace com variável sensível própria
    src = panel.cfg.data_dir / "infra-workspaces" / "sec"
    src.mkdir(parents=True)
    (src / "main.tf").write_text('variable "db_password" {\n  type = string\n  sensitive = true\n}\nvariable "nome" {\n  type = string\n  default = "x"\n}\n')
    w = panel.infra_create(admin, {"name": "sec", "path": str(src)})
    v = panel.infra_set_vars(admin, w["id"], {"values": {"db_password": "senha-super-secreta", "nome": "abc"}})
    dp = [x for x in v["variables"] if x["name"] == "db_password"][0]
    assert dp["secret"] and dp["value"] == "" and dp["value_hint"] == "definido"
    r = panel.infra_action(admin, w["id"], "plan", {"wait": True})
    log = panel.infra_run(admin, r["run_id"])["log"]
    assert "senha-super-secreta" not in log
    assert panel.infra_run(admin, r["run_id"])["status"] == "success"
    plan_env = tofu.envs[-2] if "show" in tofu.calls[-1] else tofu.envs[-1]
    assert any(e.get("TF_VAR_db_password") == "senha-super-secreta" for e in tofu.envs)
    vf = panel.cfg.data_dir / "infra" / str(w["id"]) / "terraform.tfvars.json"
    assert "senha-super-secreta" not in vf.read_text() and json.loads(vf.read_text()) == {"nome": "abc"}
    assert not any("senha-super-secreta" in " ".join(c) for c in tofu.calls)  # nunca na linha de comando


def test_failed_command_marks_run_and_frees_lock(panel, admin, ws, tofu):
    tofu.fail_on = "init"
    r = run(panel, admin, ws, "init")
    assert r["status"] == "failed" and "falhou" in r["log"]
    assert ("infra", ws["id"]) not in panel._running
    tofu.fail_on = None
    assert run(panel, admin, ws, "init")["status"] == "success"


def test_no_changes_plan(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    tofu.plan_rc = 0
    p = run(panel, admin, ws, "plan")
    assert p["status"] == "success"


def test_concurrent_run_rejected(panel, admin, ws):
    panel._running.add(("infra", ws["id"]))
    with pytest.raises(PanelError, match="em andamento"):
        panel.infra_action(admin, ws["id"], "init", {})
    panel._running.discard(("infra", ws["id"]))


def test_no_binary_gives_install_hint(panel, admin, ws):
    panel.infra_bin_override = ""
    st = panel.infra_status()
    assert st["ready"] is False and "snap install opentofu" in st["hint"]
    with pytest.raises(PanelError, match="não está instalado"):
        panel.infra_action(admin, ws["id"], "init", {})


def test_outputs_mask_sensitive_and_register_servers(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    p = run(panel, admin, ws, "plan")
    run(panel, admin, ws, "apply", plan_id=p["id"])
    o = {x["name"]: x for x in panel.infra_outputs(ws["id"])["outputs"]}
    assert o["db_password"]["value"] is None and o["db_password"]["sensitive"]
    assert o["alb_dns_name"]["value"] == "alb.example"
    r = panel.infra_register_servers(admin, ws["id"], {})
    assert [a["host"] for a in r["added"]] == ["10.0.0.5", "10.0.0.6"]
    assert panel.infra_register_servers(admin, ws["id"], {})["added"] == []  # sem duplicar
    assert any(s["host"] == "10.0.0.5" for s in panel.servers())
    assert panel.infra_resources(admin, ws["id"])["resources"] == ["aws_vpc.main"]


def test_file_viewer_is_sandboxed(panel, admin, ws):
    assert "resource" in panel.infra_file(admin, ws["id"], "main.tf")["content"]
    for bad in ("../../panel/service.py", "/etc/passwd", "main.tf/../../../x.tf", "nao-existe.tf"):
        with pytest.raises(PanelError):
            panel.infra_file(admin, ws["id"], bad)


def test_delete_workspace_guard(panel, admin, ws, tofu):
    panel.infra_set_vars(admin, ws["id"], {"values": {"ssh_public_key": "k"}})
    p = run(panel, admin, ws, "plan")
    run(panel, admin, ws, "apply", plan_id=p["id"])
    with pytest.raises(PanelError, match="gerencia recursos"):
        panel.infra_delete(admin, ws["id"])


def test_default_runner_streams_output(tmp_path):
    lines = []
    rc = infra.default_runner(["python3", "-c", "print('a'); print('b')"], str(tmp_path), {"PATH": "/usr/bin:/usr/local/bin"}, 20, lines.append)
    assert rc == 0 and lines == ["a", "b"]
