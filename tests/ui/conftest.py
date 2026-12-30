"""Fumaça de interface: sobe o painel de verdade (processo separado, dados temporários) e navega com um navegador real.
Pulado sozinho quando o Playwright ou o Chromium não estão instalados (pip install -r requirements-dev.txt && playwright install chromium).
Para usar um Chromium já instalado: PANEL_TEST_CHROMIUM=/caminho/do/chrome."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ADMIN_PW = "Smoke-Teste-12345"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def api(url, method, path, body, token=""):
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    return json.load(urllib.request.urlopen(urllib.request.Request(url + path, json.dumps(body).encode(), headers, method=method), timeout=10))


def skip_intro(url, name, password):
    """A explicação da primeira visita fica por cima do canto da tela: os testes que não são dela começam com tudo pulado."""
    api(url, "POST", "/api/me/screens", {"all": True}, api(url, "POST", "/api/login", {"username": name, "password": password})["token"])


@pytest.fixture(scope="session")
def panel_url(tmp_path_factory):
    port = _free_port()
    # cada teste entra de novo, do mesmo endereço: sem folga, o limite de requisições barra os últimos logins
    env = {**os.environ, "PANEL_PORT": str(port), "PANEL_DATA": str(tmp_path_factory.mktemp("ui-data")), "PANEL_ADMIN_PASSWORD": ADMIN_PW,
           "PANEL_PORT_BASE": str(_free_port()), "PANEL_POLL_SECONDS": "3600", "PANEL_RATE_PUBLIC": "1000", "PYTHONDONTWRITEBYTECODE": "1"}
    log = open(tmp_path_factory.mktemp("ui-log") / "panel.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "panel"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            if proc.poll() is not None:
                pytest.fail("o painel não subiu: " + Path(log.name).read_text()[-600:])
            try:
                urllib.request.urlopen(url + "/healthz", timeout=1).read()
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("o painel não respondeu em 30 s")
        skip_intro(url, "admin", ADMIN_PW)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


@pytest.fixture(scope="session")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("PANEL_TEST_CHROMIUM") or None, args=["--no-sandbox"] if os.environ.get("PANEL_TEST_CHROMIUM") else [])
        except Exception as e:      # Chromium não baixado
            pytest.skip("Chromium do Playwright indisponível: " + str(e)[:80])
        yield b
        b.close()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    pg = item.funcargs.get("page")
    if call.when == "call" and report.failed and pg:            # o que ajuda a entender uma falha que só acontece de vez em quando
        waiting = [r.method + " " + r.url for r in pg.waiting]
        report.sections.append(("página", f"{pg.url}\nerros: {pg.errors}\npedidos sem resposta: {waiting}\ntexto: {pg.locator('body').inner_text(timeout=2000)[:600]}"))
    return report


@pytest.fixture
def page(browser, panel_url):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    pg.errors, pg.waiting = [], []
    pg.on("pageerror", lambda e: pg.errors.append("js: " + str(e)))
    pg.on("console", lambda m: pg.errors.append("console: " + m.text) if m.type == "error" and "401" not in m.text else None)
    pg.on("request", lambda r: pg.waiting.append(r))
    for end in ("requestfinished", "requestfailed"):
        pg.on(end, lambda r: pg.waiting.remove(r) if r in pg.waiting else None)
    yield pg
    ctx.close()
