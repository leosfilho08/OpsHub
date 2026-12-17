import re

import pytest
from conftest import ADMIN_PW

ROUTES = ["#/", "#/apps", "#/inbox", "#/doctor", "#/settings", "#/access", "#/backups", "#/audit", "#/users", "#/docker", "#/databases"]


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
