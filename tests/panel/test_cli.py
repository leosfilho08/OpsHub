"""CLI `tb`: login com token de API, comandos de rotina contra o servidor HTTP real do painel (motores simulados) e terminal via WebSocket."""
import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import ADMIN_PW, deploy, new_app
from test_hardening import serve

ROOT = Path(__file__).resolve().parents[2]
TB = str(ROOT / "scripts" / "tb")


def load_tb():
    loader = importlib.machinery.SourceFileLoader("tb_cli", TB)
    spec = importlib.util.spec_from_loader("tb_cli", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


@pytest.fixture
def env(panel, admin, repo, tmp_path, monkeypatch):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("TB_URL", raising=False)
    monkeypatch.delenv("TB_TOKEN", raising=False)
    monkeypatch.setenv("TB_PASSWORD", ADMIN_PW)
    yield {"base": base, "aid": aid, "cfg": tmp_path / "cfg" / "opsteira" / "config.json"}
    srv.shutdown()


def run(args, **kw):
    e = {**os.environ, **kw.pop("env", {})}
    return subprocess.run([sys.executable, TB, *args], capture_output=True, text=True, timeout=120, env=e, **kw)


def test_login_stores_api_token_0600_and_revokes_login_session(panel, env):
    before = panel.db.one("SELECT COUNT(*) n FROM tokens WHERE kind='session'")["n"]
    r = run(["login", env["base"], "--user", "admin"])
    assert r.returncode == 0, r.stderr
    cfg = json.loads(env["cfg"].read_text())
    assert cfg["url"] == env["base"] and len(cfg["token"]) > 20
    assert stat.S_IMODE(env["cfg"].stat().st_mode) == 0o600
    kinds = [x["kind"] for x in panel.db.q("SELECT kind FROM tokens WHERE kind='api'")]
    assert kinds == ["api"] and panel.db.one("SELECT COUNT(*) n FROM tokens WHERE kind='session'")["n"] == before                                                    # a sessão usada só para entrar foi encerrada
    assert ADMIN_PW not in r.stdout + r.stderr
    assert "admin" in run(["whoami"]).stdout


def test_wrong_password_and_no_login(env):
    r = run(["login", env["base"], "--user", "admin"], env={"TB_PASSWORD": "errada-errada-123"})
    assert r.returncode == 1 and "inválidos" in r.stderr and not env["cfg"].exists()
    r = run(["apps"])
    assert r.returncode == 1 and "tb login" in r.stderr


def test_routine_commands(panel, env):
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    out = run(["apps"]).stdout
    assert "demo-app" in out and "sim" in out
    st = run(["status", "demo-app"]).stdout
    assert "demo-app" in st and "success" in st
    assert run(["status", "999"]).returncode == 1
    assert run(["restart", str(env["aid"])]).returncode == 0
    panel.set_env(panel.auth(json.loads(env["cfg"].read_text())["token"]), env["aid"], [{"key": "SEGREDO", "value": "xyz-123", "secret": True}, {"key": "MODO", "value": "prod", "secret": False}])
    e = run(["env", "demo-app"]).stdout
    assert "MODO=prod" in e and "SEGREDO=" in e and "xyz-123" not in e


def test_deploy_follow_scale_and_rollback(panel, env, repo):
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    repo.commit("v2 pela CLI")
    r = run(["deploy", "demo-app"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Conferência" in r.stdout and "deploy #" in r.stdout and "success" in r.stdout
    r = run(["scale", "demo-app", "2"])
    assert r.returncode == 0 and "2 réplica" in r.stdout
    r = run(["rollback", "demo-app"])
    assert r.returncode == 0 and "rollback: success" in r.stdout
    ds = run(["status", "demo-app"]).stdout
    assert "rollback" in ds


def test_failed_deploy_returns_nonzero_with_log(panel, env, repo, engine):
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    orig = engine.build
    def broken(image, *a, **kw):
        r = orig(image, *a, **kw)
        engine.images[image]["broken"] = True
        return r
    engine.build = broken
    repo.commit("quebra")
    r = run(["deploy", "demo-app"])
    assert r.returncode == 1 and "failed" in r.stdout and "saudável" in r.stdout


def test_logs_command(panel, env):
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    assert run(["logs", "demo-app"]).returncode == 0


def test_ws_frame_roundtrip():
    tb = load_tb()
    f = tb.ws_frame(2, b"x" * 300)
    assert f[0] == 0x82 and (f[1] & 0x80)                                      # cliente sempre mascara
    # servidor → cliente (sem máscara)
    srv = bytes([0x82, 126]) + (300).to_bytes(2, "big") + b"y" * 300 + bytes([0x81, 2]) + b"ok"
    frames, rest = tb.ws_parse(srv + bytes([0x82]))
    assert frames == [(2, b"y" * 300), (1, b"ok")] and rest == bytes([0x82])


def test_shell_through_terminal_endpoint(panel, admin, env):
    panel.terminal_policy_set(admin, {"enabled": True, "need_2fa": False, "confirm_weaker": True, "password": ADMIN_PW})
    panel.terminal_app_set(admin, env["aid"], True)
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    p = subprocess.Popen([sys.executable, TB, "shell", "demo-app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=os.environ.copy())
    try:
        p.stdin.write(b"ls\n")
        p.stdin.flush()
        buf, end = b"", time.time() + 20
        os.set_blocking(p.stdout.fileno(), False)
        while time.time() < end and b"recebi 'ls'" not in buf:
            try:
                c = p.stdout.read(4096)
            except BlockingIOError:
                c = None
            if c:
                buf += c
            else:
                time.sleep(0.1)
        assert b"terminal simulado de tb-demo-app" in buf and b"recebi 'ls'" in buf
        p.stdin.close()
        p.wait(timeout=15)
    finally:
        if p.poll() is None:
            p.kill()
    assert panel.db.one("SELECT COUNT(*) n FROM terminal_sessions")["n"] == 1


def test_shell_refused_without_permission(panel, admin, env):
    assert run(["login", env["base"], "--user", "admin"]).returncode == 0
    r = run(["shell", "demo-app"])
    assert r.returncode == 1 and "terminal" in r.stderr.lower()


# ------------------------------------------------------------------ tb up
@pytest.fixture
def work(repo, tmp_path, env):
    """A cópia de trabalho de uma pessoa, com o repositório como origin."""
    from helpers import git
    run(["login", env["base"], "--user", "admin"])
    repo.commit("projeto", **{"Dockerfile": None, "package.json": '{"scripts":{"start":"node server.js","test":"node --test"}}', "server.js": "app.get('/health');app.listen(4000)", ".env.example": "JWT_SECRET=x\nCOR=azul\n"})
    subprocess.run(["git", "clone", "-q", str(repo.path), str(tmp_path / "trabalho")], check=True)
    git(tmp_path, "-C", str(tmp_path / "trabalho"), "config", "user.email", "a@x")
    return tmp_path / "trabalho"


def test_up_registers_publishes_and_then_only_publishes(panel, work, env):
    panel.delete_app({"username": "t", "role": "admin"}, env["aid"])
    (work / "segredos.env").write_text("JWT_SECRET='abc'\nEXTRA=1\n")
    r = run(["up", "--yes", "--name", "loja", "--env-file", "segredos.env"], cwd=work)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Node.js, porta 4000" in r.stdout and "só avisam" in r.stdout and "sem commit" in r.stdout and "http://127.0.0.1:" in r.stdout
    app = panel.db.one("SELECT * FROM apps")
    assert app["name"] == "loja" and panel.effective_env(app["id"]).items() >= {"JWT_SECRET": "abc", "COR": "azul", "EXTRA": "1"}.items()
    assert "abc" not in r.stdout
    assert run(["up", "--yes"], cwd=work).returncode == 0
    assert panel.db.one("SELECT COUNT(*) n FROM apps")["n"] == 1 and panel.db.one("SELECT COUNT(*) n FROM deployments WHERE app_id=?", (app["id"],))["n"] == 2


def test_up_says_what_is_missing(panel, work, tmp_path):
    from helpers import git
    r = run(["up", "--yes"], cwd=tmp_path / "cfg")
    assert r.returncode == 1 and "não é um repositório Git" in r.stderr
    git(work, "checkout", "-q", "-b", "nova")
    r = run(["up", "--yes"], cwd=work)
    assert r.returncode == 1 and "git push -u origin nova" in r.stderr
    r = run(["up"], cwd=work, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "--yes" in r.stderr


def test_up_understands_ssh_addresses():
    tb = load_tb()
    assert tb.https_url("git@github.com:ana/loja.git") == "https://github.com/ana/loja.git"
    assert tb.https_url("ssh://git@gitlab.empresa.com:2222/time/loja.git") == "https://gitlab.empresa.com/time/loja.git"
    assert tb.https_url("https://ana:segredo@github.com/ana/loja") == "https://github.com/ana/loja"
    assert tb.same_repo("git@github.com:Ana/loja.git") == tb.same_repo("https://github.com/ana/loja/")


def test_whoever_creates_the_panel_shows_the_first_password(tmp_path):
    """Ligar o monitoramento antes do painel cria o administrador: sem mostrar a senha ali, ninguém entraria."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PANEL_")} | {"PANEL_DATA": str(tmp_path / "data")}
    run = [subprocess.run([sys.executable, "-m", "panel", "metrics-token", str(tmp_path / "t")], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout for _ in range(2)]
    assert "Primeiro acesso" in run[0] and "senha:" in run[0]
    assert "senha" not in run[1]


@pytest.mark.parametrize("release,accepted", [("ID=debian", True), ("ID=ubuntu\nID_LIKE=debian", True), ("ID=linuxmint\nID_LIKE='ubuntu debian'", True), ("ID=fedora", False)])
def test_installer_accepts_debian_and_ubuntu(tmp_path, release, accepted):
    line = next(x for x in (ROOT / "scripts" / "opsteira.sh").read_text(encoding="utf-8").splitlines() if ". /etc/os-release" in x)
    (tmp_path / "os").write_text(release + "\n")
    r = subprocess.run(["bash", "-uc", "die() { exit 9; }\n" + line.replace("/etc/os-release", str(tmp_path / "os"))], capture_output=True)
    assert r.returncode == (0 if accepted else 9)
