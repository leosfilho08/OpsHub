"""Os comandos de `python -m panel` que o instalador e quem administra usam no terminal (panel/cli.py)."""
import gzip
import json
import os
import signal
import sqlite3
import sys
import threading
import urllib.request

import pytest

from fake_engine import FakeEngine
from panel import __version__, bootguard, cli, routines
from panel.areas import Copies, Network
from panel.config import Config
from panel.service import Panel, Visitor
from panel.vault import Vault

from conftest import worker_port_base
from helpers import ADMIN_PW, wait_until


class Guard:
    """O vigia da atualização, só anotando o que ouviu."""

    def __init__(self):
        self.errors = []

    def failed(self, e):
        self.errors.append(e)

    def serving(self):
        pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Uma pasta de dados vazia, e o Docker simulado no lugar do de verdade."""
    for k in [k for k in os.environ if k.startswith("PANEL_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("PANEL_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    engine = FakeEngine()
    real = Panel.__init__
    monkeypatch.setattr(Panel, "__init__", lambda self, cfg=None, eng=None: real(self, cfg, eng or engine))
    yield tmp_path / "data"
    engine.shutdown()


@pytest.fixture
def call(monkeypatch, capsys):
    def go(*args, guard=None):
        monkeypatch.setattr(sys, "argv", ["panel", *args])
        code = cli.main(guard or Guard())
        out = capsys.readouterr()
        return code, out.out, out.err
    return go


@pytest.fixture
def made(home):
    """Um painel que já existe."""
    p = Panel(Config())
    p.db.conn.close()
    return home


def test_check_and_doctor(call, home, monkeypatch):
    code, out, _ = call("check")
    assert code == 0 and "Docker: ok" in out and "git: ok" in out
    code, out, _ = call("doctor")
    assert "[ok] git" in out and ("Pronto para uso." in out) == (code == 0)
    monkeypatch.setattr(cli, "available", lambda: False)
    code, out, _ = call("doctor")
    assert code == 1 and "python3-cryptography" in out


def test_migrations_of_a_new_and_of_an_existing_panel(call, home):
    assert call("migrations")[0] == 1
    Panel(Config())
    code, out, _ = call("migrations")
    assert code == 0 and "[aplicada] 1 " in out and "[falta]" not in out


def test_master_key_is_shown_generated_and_guarded(call, home, monkeypatch):
    assert call("master-key")[0] == 1
    code, new, _ = call("master-key", "--new")
    assert code == 0 and Vault.from_text(new.strip())
    Panel(Config())
    code, out, err = call("master-key")
    assert code == 0 and Vault.from_text(out.strip()).key == Vault.load(home, create=False)[0].key and "Guarde esta chave" in err
    assert call("master-key", "--rotate")[0] == 1                       # a chave está em arquivo: a troca é pela tela


def test_rotating_the_key_of_the_environment(call, home, monkeypatch):
    old, new = Vault.generate_key(), Vault.generate_key()
    monkeypatch.setenv("PANEL_MASTER_KEY", old)
    p = Panel(Config())
    p.db.set_setting("smtp_password", "segredo-smtp")
    before = p.db.setting("smtp_password")
    p.db.conn.close()
    monkeypatch.setenv("PANEL_NEW_MASTER_KEY", new)
    held = routines.lock(home)                                         # com o painel ligado, não mexe
    code, out, _ = call("master-key", "--rotate")
    assert code == 1 and "O painel está ligado" in out
    held.close()
    code, out, _ = call("master-key", "--rotate")
    assert code == 0 and "com a chave nova" in out
    monkeypatch.setenv("PANEL_MASTER_KEY", new)
    assert Visitor(Config()).db.setting("smtp_password") == before


def test_a_wrong_key_says_what_happened(call, home, monkeypatch):
    monkeypatch.setenv("PANEL_MASTER_KEY", "curta")
    guard = Guard()
    code, _, err = call("check", guard=guard)
    assert code == 1 and "O painel não abriu:" in err and "Traceback" not in err and len(guard.errors) == 1


def test_password_reset(call, made):
    code, out, _ = call("reset-password", "ninguem")
    assert code == 1 and out.startswith("erro:")
    code, out, _ = call("reset-password", "admin")
    pw = out.split(": ", 1)[1].split("\n")[0]
    p = Panel(Config())
    assert code == 0 and p.login("admin", pw)[0]
    with pytest.raises(p.Error):
        p.login("admin", ADMIN_PW)


def test_email_code_can_be_turned_off_without_logging_in(call, made):
    Visitor(Config()).db.set_setting("email_otp_mode", "all")
    assert call("email-otp", "on")[0] == 1 and Visitor(Config()).db.setting("email_otp_mode") == "all"
    assert call("email-otp", "off")[0] == 0 and Visitor(Config()).db.setting("email_otp_mode") == "off"


def test_metrics_token(call, home, tmp_path, monkeypatch):
    monkeypatch.delenv("PANEL_ADMIN_PASSWORD")
    dest = tmp_path / "t"
    code, out, _ = call("metrics-token", str(dest))
    # foi este comando que criou o painel: a senha sorteada só aparece aqui
    assert code == 0 and "Primeiro acesso" in out and dest.read_text() not in out and dest.stat().st_mode & 0o777 == 0o644
    code, out, _ = call("metrics-token")
    assert out.strip() == dest.read_text() and "Primeiro acesso" not in out


def test_restore_the_panel(call, made, tmp_path):
    p = Panel(Config())
    p.db.set_setting("marca", "antes")
    file = tmp_path / "b.sqlite.gz"
    p.db.conn.commit()
    copy = sqlite3.connect(tmp_path / "b.sqlite")
    p.db.conn.backup(copy)
    copy.close()
    with gzip.open(file, "wb") as f:
        f.write((tmp_path / "b.sqlite").read_bytes())
    p.db.set_setting("marca", "depois")
    p.db.conn.close()
    held = routines.lock(made)
    assert call("restore-panel", str(file))[0] == 1 and Visitor(Config()).db.setting("marca") == "depois"
    held.close()
    code, out, _ = call("restore-panel", str(file))
    assert code == 0 and "banco atual guardado em" in out and Visitor(Config()).db.setting("marca") == "antes"
    (tmp_path / "ruim.gz").write_bytes(b"lixo")
    assert call("restore-panel", str(tmp_path / "ruim.gz"))[0] == 1 and Visitor(Config()).db.setting("marca") == "antes"


def test_rebuild_with_nothing_missing_and_with_failures(call, made, monkeypatch):
    code, out, _ = call("rebuild")
    assert code == 0 and "Nada a fazer" in out
    steps = [{"status": "ok", "name": "banco", "detail": "voltou"}, {"status": "manual", "name": "app", "detail": "falta o token"}]
    monkeypatch.setattr(Copies, "rebuild_run", lambda self, who, log: [log(s) or s for s in steps])
    code, out, _ = call("rebuild")
    assert code == 1 and "[PENDENTE] app: falta o token" in out and "1 de 2 itens reconstruídos. Resolva" in out

    def busy(self, who, log):
        raise self.Error("já há uma reconstrução")
    monkeypatch.setattr(Copies, "rebuild_run", busy)
    assert call("rebuild")[:2] == (1, "erro: já há uma reconstrução\n")


def test_open_the_panel_to_the_local_network(call, made, monkeypatch):
    view, asked = {"url": "", "grafana": "", "why": ""}, []
    monkeypatch.setattr(Network, "lan_view", lambda self: view)
    monkeypatch.setattr(Network, "lan_save", lambda self, user, d: asked.append((user["role"], d)) or view.update(url="https://10.0.0.2:8443", grafana="https://10.0.0.2:3443"))
    assert "só abre nesta máquina" in call("lan")[1] and not asked
    code, out, _ = call("lan", "on")
    assert code == 0 and asked == [("admin", {"on": True})] and "https://10.0.0.2:8443" in out and "Grafana na rede local" in out
    assert call("lan", "url")[1] == "https://10.0.0.2:8443\n"

    def refuse(self, user, d):
        raise self.Error("sem endereço")
    monkeypatch.setattr(Network, "lan_save", refuse)
    assert call("lan", "off")[:2] == (1, "sem endereço\n")


def test_rehearsal_and_next_version(call, home, monkeypatch):
    told = []
    monkeypatch.setattr(bootguard, "announce", lambda *a: told.append(a))
    assert call("trial")[:2] == (0, "Esta versão abre.\n") and not told           # ainda sem banco: não há o que ensaiar
    Panel(Config())
    monkeypatch.setattr("panel.trial.rehearse", lambda root, data: (True, ""))
    assert call("trial", "abc123")[0] == 0 and told[0][1] == "abc123"
    monkeypatch.setattr("panel.trial.rehearse", lambda root, data: (False, "faltou uma tabela"))
    code, out, _ = call("trial", "abc123")
    assert code == 1 and "faltou uma tabela" in out and len(told) == 1
    monkeypatch.setattr(cli.releases, "next_version", lambda cfg, git, root: ["3.9.0", "novidade"])
    assert call("next-version")[1] == "3.9.0\nnovidade\n"


def test_the_panel_opens_answers_and_closes(home, monkeypatch, capsys):
    """A partida inteira, sem argumentos: abre a porta, avisa o vigia e fecha com o sinal."""
    port = worker_port_base(700)
    monkeypatch.setenv("PANEL_PORT", str(port))
    monkeypatch.setenv("PANEL_METRICS_PORT", str(port + 1))
    monkeypatch.setattr(sys, "argv", ["panel"])
    monkeypatch.setenv("PANEL_BACKGROUND", "0")
    guard, handlers, codes = Guard(), {}, []
    monkeypatch.setattr(cli.signal, "signal", lambda s, f: handlers.update({s: f}))
    t = threading.Thread(target=lambda: codes.append(cli.main(guard)), daemon=True)
    t.start()

    def health():
        try:
            return json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/healthz", timeout=2).read())
        except OSError:
            return None
    wait_until(health, "a partida")
    handlers[signal.SIGTERM]()
    t.join(30)
    out = capsys.readouterr().out
    assert codes == [0] and not guard.errors and f"Opsteira {__version__}" in out and "Docker: ok" in out and "encerrando" in out
    assert health() is None
