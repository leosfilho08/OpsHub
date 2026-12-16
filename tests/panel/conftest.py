import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_engine import FakeEngine  # noqa: E402
from panel.config import Config  # noqa: E402
from panel.service import Panel  # noqa: E402

from helpers import ADMIN_PW, Repo  # noqa: E402


@pytest.fixture(autouse=True)
def _offline_devsecops(monkeypatch):
    """Nenhum teste fala com a internet (OSV) nem usa Trivy/Gitleaks/Semgrep do computador de quem roda."""
    from panel import devsecops

    def boom(*a, **k):
        raise OSError("offline nos testes")
    monkeypatch.setattr(devsecops, "http_transport", boom)
    monkeypatch.setattr(Panel, "external_scan_fn", staticmethod(lambda repo: ([], [])), raising=False)


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "origem")


@pytest.fixture
def engine():
    e = FakeEngine()
    yield e
    e.shutdown()


@pytest.fixture
def panel(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    cfg = Config(data_dir=tmp_path / "data", allow_local_repos=True, port_base=24100, background=False)
    p = Panel(cfg, engine)
    p.health_timeout = 4
    return p


@pytest.fixture
def admin(panel):
    return panel.auth(panel.login("admin", ADMIN_PW)[0])


