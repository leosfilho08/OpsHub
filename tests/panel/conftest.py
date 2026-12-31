import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dockercli import DockerCli, on_path  # noqa: E402
from fake_engine import FakeEngine  # noqa: E402
from panel.config import Config  # noqa: E402
from panel.service import Panel  # noqa: E402

from helpers import ADMIN_PW, Repo  # noqa: E402


@pytest.fixture(autouse=True)
def _offline_devsecops(monkeypatch):
    """Nenhum teste fala com a internet (OSV) nem usa Trivy/Gitleaks/Semgrep do computador de quem roda."""
    from panel import devsecops, secops

    def boom(*a, **k):
        raise OSError("offline nos testes")
    monkeypatch.setattr(devsecops, "http_transport", boom)
    monkeypatch.setattr(secops.SecOpsMixin, "external_scan_fn", staticmethod(lambda repo: ([], [])))


def worker_port_base(offset=0):
    """Cada worker do pytest-xdist (gw0, gw1…) usa uma faixa própria de portas, senão os testes disputam as mesmas portas."""
    w = os.environ.get("PYTEST_XDIST_WORKER", "gw0")
    n = int(w[2:]) if w[2:].isdigit() else 0
    return 17100 + n % 19 * 800 + offset


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "origem")


@pytest.fixture
def engine():
    e = FakeEngine()
    yield e
    e.shutdown()


@pytest.fixture
def docker(monkeypatch):
    """O motor de verdade conversa com este `docker` de mentira (dockercli.py). A pasta é curta porque o caminho de um soquete tem limite."""
    folder = Path(tempfile.mkdtemp(prefix="dk-", dir="/tmp"))
    cli = DockerCli(folder)
    on_path(monkeypatch, folder)
    yield cli
    cli.close()
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def panel(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    cfg = Config(data_dir=tmp_path / "data", allow_local_repos=True, port_base=worker_port_base(), temp_port_base=worker_port_base(150), background=False)
    p = Panel(cfg, engine)
    p.health_timeout, p.settle_seconds = 4, 0
    p.listen_reader = lambda: []           # as portas abertas no computador de quem roda não mudam o resultado
    return p


@pytest.fixture
def admin(panel):
    return panel.auth(panel.login("admin", ADMIN_PW)[0])


@pytest.fixture
def disk(panel, admin, tmp_path, monkeypatch):
    """Um local de armazenamento cadastrado, em um 'disco' à parte do sistema."""
    from panel import storage
    path, mounts = tmp_path / "ssd", tmp_path / "mounts"
    path.mkdir()
    mounts.write_text(f"/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 {path} ext4 rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(mounts))
    monkeypatch.setattr(storage, "FORBIDDEN", tuple(f for f in storage.FORBIDDEN if f != "/tmp"))
    return {"path": str(path), "id": panel.storage_add(admin, {"name": "ssd1", "path": str(path)})}
