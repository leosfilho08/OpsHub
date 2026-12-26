"""A documentação acompanha o código: rotas, links, variáveis de ambiente e exemplos que funcionam."""
import json
import re
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from helpers import ADMIN_PW, new_app
from panel import apidoc, repoconfig
from panel.api import make_handler

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CURRENT = ["API.md", "GUIA-RAPIDO.md", "INSTALACAO.md", "MANUAL-DA-PLATAFORMA.md", "README.md"]
PAGES = [ROOT / n for n in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "OPSHUB_DESIGN_SYSTEM.md")] + sorted(DOCS.rglob("*.md"))


def test_docs_stay_in_one_place():
    assert sorted(p.name for p in DOCS.glob("*.md")) == CURRENT, "assunto novo entra no manual, não num arquivo solto"
    listed = (DOCS / "historico" / "README.md").read_text(encoding="utf-8")
    assert all(f"({p.name})" in listed for p in (DOCS / "historico").glob("*.md") if p.name != "README.md")


def test_every_route_is_in_the_api_page():
    text = apidoc.PAGE.read_text(encoding="utf-8")
    assert apidoc.updated(text) == text, "rode: python -m panel.apidoc"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_links_point_to_something(page):
    text = re.sub(r"```.*?```", "", page.read_text(encoding="utf-8"), flags=re.S)
    for link in re.findall(r"\]\(([^)\s]+)\)", text):
        if not re.match(r"[a-z]+:|#|\.\./\.\./actions/", link):          # sites de fora, a própria página e o selo dos testes no GitHub
            assert (page.parent / link.split("#")[0]).exists(), link


def test_nothing_mentions_the_old_numbered_documents():
    files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    kept = [f for f in files if f.endswith((".md", ".py", ".sh", ".ps1", ".js", ".yml", ".yaml", "Dockerfile", "Makefile", "/tb")) and "historico/" not in f and "fixtures/" not in f and (ROOT / f).is_file()]
    assert [f for f in kept if re.search(r"docs/\d\d\b", (ROOT / f).read_text(encoding="utf-8"))] == []


def test_environment_variables_of_the_install_page_exist():
    code = "".join(p.read_text(encoding="utf-8") for p in [*(ROOT / "panel").rglob("*.py"), ROOT / "scripts" / "opshub.sh"])
    named = set(re.findall(r"`(PANEL_[A-Z_]+)", (DOCS / "INSTALACAO.md").read_text(encoding="utf-8")))
    assert len(named) > 20 and [v for v in sorted(named) if v not in code] == []


def test_pipeline_file_of_the_manual_is_accepted_and_complete():
    manual = (DOCS / "MANUAL-DA-PLATAFORMA.md").read_text(encoding="utf-8")
    sample = next(b for b in re.findall(r"```toml\n(.*?)```", manual, re.S) if "[app]" in b and "[runtime]" in b)
    got = repoconfig.parse_text(sample)
    assert got["container_port"] == 3000 and got["release_command"] and got["stages"][0]["allow_failure"]
    assert [k for section, keys in repoconfig.KNOWN.items() for k in keys or () if f"[{section}]" not in sample or k not in sample] == []


def test_the_api_page_example_publishes_an_app(panel, admin, repo):
    """O caminho da página: gerar o token, publicar, acompanhar até o fim e ler um erro."""
    aid = new_app(panel, admin, repo)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(method, path, body=None, token=""):
        r = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=20) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        first = call("POST", "/api/login", {"username": "admin", "password": ADMIN_PW})[1]["token"]
        token = call("POST", "/api/tokens", {"label": "exemplo"}, first)[1]["token"]
        assert [a["id"] for a in call("GET", "/api/apps", token=token)[1]] == [aid]
        did = call("POST", f"/api/apps/{aid}/deploy", {}, token)[1]["deployment"]
        assert panel.wait_idle(30) and call("GET", f"/api/deployments/{did}", token=token)[1]["status"] == "success"
        assert call("PUT", f"/api/apps/{aid}/env", {"set": [{"key": "COR", "value": "azul", "secret": False}]}, token)[0] == 200
        for path in ("versions", f"rollback-plan?deployment={did}", "logs"):
            assert call("GET", f"/api/apps/{aid}/{path}", token=token)[0] == 200, path
        assert call("GET", "/api/apps", token="nada")[0] == 401 and call("GET", "/api/apps/999", token=token)[0] == 404
        code, why = call("POST", "/api/apps", {"name": "x"}, token)
        assert code == 400 and why["error"]
    finally:
        srv.shutdown()
        srv.server_close()
