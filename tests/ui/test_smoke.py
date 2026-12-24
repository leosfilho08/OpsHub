import re

import pytest
from conftest import ADMIN_PW

ROUTES = ["#/", "#/apps", "#/inbox", "#/doctor", "#/settings", "#/access", "#/backups", "#/audit", "#/users", "#/docker", "#/databases",
          "#/apps/new", "#/monitoring", "#/devsecops", "#/security", "#/diagram", "#/infra", "#/servers", "#/groups", "#/ansible", "#/migration", "#/catalog", "#/clients",
          "#/github", "#/checks", "#/settings/plataforma", "#/settings/seguranca", "#/settings/marca"]


def login(page, url):
    page.goto(url)
    page.fill("input[autocomplete=username]", "admin")
    page.fill("input[type=password]", ADMIN_PW)
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Visão geral", timeout=15000)


def test_login_and_main_pages_without_js_errors(page, panel_url):
    login(page, panel_url)
    for r in ROUTES:
        page.goto(panel_url + "/" + r)
        page.wait_for_timeout(500)
        assert page.locator("body").inner_text().strip(), f"página vazia em {r}"
    assert page.errors == []


def test_wrong_password_is_refused(page, panel_url):
    page.goto(panel_url)
    page.fill("input[autocomplete=username]", "admin")
    page.fill("input[type=password]", "senha-errada-123")
    page.keyboard.press("Enter")
    page.wait_for_timeout(1200)
    assert not page.locator("text=Visão geral").count()


def test_doctor_page_lists_tools_and_update_card_for_admin(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/doctor")
    page.wait_for_selector("text=Diagnóstico do ambiente", timeout=10000)
    assert re.search(r"git", page.locator("body").inner_text())
    assert "Atualização do painel" in page.locator("body").inner_text()
    assert page.errors == []


def test_no_token_in_page_html(page, panel_url):
    """O token da sessão nunca aparece escrito no HTML da página."""
    login(page, panel_url)
    html = page.content()
    assert "Bearer " not in html


def test_wrong_current_password_keeps_the_session(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/settings/conta")
    page.wait_for_selector("text=Alterar senha", timeout=10000)
    f = page.locator("#main input[type=password]")
    f.nth(0).fill("nao-e-a-minha-senha")
    f.nth(1).fill("Outra-Senha-12345")
    page.get_by_role("button", name="Alterar senha").click()
    page.wait_for_selector("#toasts >> text=/senha/i", timeout=5000)
    assert page.get_by_role("button", name="Alterar senha").is_visible()       # continua na tela, não volta para o login


def test_destructive_action_asks_inside_the_page_and_escape_cancels(page, panel_url):
    login(page, panel_url)
    page.on("dialog", lambda d: pytest.fail("caixa nativa do navegador: " + d.message))
    page.goto(panel_url + "/#/inbox")
    page.get_by_role("button", name="Limpar tudo").click()
    page.wait_for_selector("[role=dialog]", timeout=5000)
    page.keyboard.press("Escape")
    page.wait_for_selector("[role=dialog]", state="detached", timeout=5000)
    assert page.errors == []
