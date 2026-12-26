"""Aviso antes de sair de uma tela com mudança que ainda não foi salva."""
import time

import pytest
from test_smoke import API, login

CLOSING = "() => { const e = new Event('beforeunload', { cancelable: true }); dispatchEvent(e); return e.defaultPrevented; }"


@pytest.fixture
def screen(page, panel_url):
    login(page, panel_url)

    def go(address):
        page.goto(f"{panel_url}/#/{address}")
        page.locator("[data-save]").first.wait_for(timeout=8000)
        return page
    page.go = go
    page.question = page.get_by_role("dialog").filter(has_text="Sair sem salvar?")
    return page


def leave(page):
    group = page.get_by_role("button", name="Segurança", exact=True)
    if group.get_attribute("aria-expanded") == "false":
        group.click()
    page.locator(".side a[href='#/audit']").click()


def left(page):
    page.wait_for_selector("h1:has-text('Auditoria')", timeout=5000)
    return page.question.count() == 0


def test_leaving_asks_only_while_something_would_be_lost(screen):
    page = screen.go("settings/avisos")
    cpu = page.locator("#main input[type=number]").first
    before = cpu.input_value()
    cpu.fill("77")
    leave(page)
    page.question.get_by_role("button", name="Continuar aqui").click()
    assert page.url.endswith("#/settings/avisos") and cpu.input_value() == "77" and page.evaluate(CLOSING)

    cpu.fill(before)                                        # voltou ao que era: não há o que perder
    assert not page.evaluate(CLOSING)
    leave(page)
    assert left(page)

    page = screen.go("settings/avisos")
    page.locator("#main input[type=number]").first.fill("76")
    leave(page)
    page.question.get_by_role("button", name="Sair sem salvar").click()
    assert left(page) and page.errors == []


def test_leaving_right_after_the_save_click_waits_for_the_answer(screen):
    page = screen.go("settings/avisos")

    def slow(route):
        time.sleep(0.8)
        route.continue_()
    page.route("**/api/alerts/thresholds", slow)
    cpu = page.locator("#main input[type=number]").first
    before = cpu.input_value()
    cpu.fill("74")
    page.get_by_role("button", name="Salvar limites").click()
    leave(page)
    assert left(page)
    assert "74" in [str(v) for v in page.evaluate(API, ["GET", "/api/alerts", None])["thresholds"].values()] and before != "74"


def test_saved_change_does_not_ask(screen):
    page = screen.go("settings/avisos")
    cpu = page.locator("#main input[type=number]").first
    before = cpu.input_value()
    for value in ("78", before):
        page.locator("#main input[type=number]").first.fill(value)
        assert page.evaluate(CLOSING)
        with page.expect_response(lambda r: r.request.method == "PUT"):
            page.get_by_role("button", name="Salvar limites").click()
        page.wait_for_function(f"() => !({CLOSING})()", timeout=3000)
    leave(page)
    assert left(page)


def test_browser_back_button_asks_too(screen, panel_url):
    page = screen
    page.goto(panel_url + "/#/audit")
    page.wait_for_selector("h1:has-text('Auditoria')")
    page.go("settings/avisos").locator("#main input[type=number]").first.fill("75")
    page.go_back()
    page.question.get_by_role("button", name="Continuar aqui").click()
    assert page.url.endswith("#/settings/avisos") and page.locator("#main input[type=number]").first.input_value() == "75"
    page.go_back()
    page.question.get_by_role("button", name="Sair sem salvar").click()
    assert left(page)


def test_buttons_and_code_count_as_changes(screen):
    """Na Pipeline padrão, o cadeado é um botão e o código não é um campo comum; trocar de modo sem mudar nada não é mudança."""
    page = screen.go("pipeline")
    code, form = page.get_by_role("button", name="Código", exact=True), page.get_by_role("button", name="Formulário", exact=True)
    code.click()
    page.wait_for_url("**/#/pipeline/codigo")
    page.locator(".cm-content").wait_for()
    form.click()
    page.wait_for_url("**/#/pipeline")
    leave(page)
    assert left(page)

    page = screen.go("pipeline")
    page.locator("button.lock").first.click()
    code.click()
    page.wait_for_url("**/#/pipeline/codigo")
    leave(page)                                             # a mudança feita no formulário veio para o código
    page.question.get_by_role("button", name="Sair sem salvar").click()
    assert left(page)

    page = screen.go("pipeline/codigo")
    page.locator(".cm-content").click()
    page.keyboard.type("# nota")
    leave(page)
    page.question.get_by_role("button", name="Sair sem salvar").click()
    assert left(page) and page.errors == []


def test_removing_the_item_goes_back_without_asking(screen, panel_url):
    page = screen
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-aviso", "repo_url": "https://github.com/acme/aviso.git"}])["id"]
    try:
        tid = page.evaluate(API, ["POST", f"/api/apps/{aid}/tests", {"name": "abre", "source": "ready", "kind": "page", "config": {"pages": [{"path": "/"}]}}])["id"]
        page.go(f"apps/{aid}/tests/{tid}").get_by_label("Nome", exact=True).fill("outro nome")
        page.get_by_role("button", name="Remover", exact=True).click()
        page.locator(".modal").get_by_role("button", name="Remover").click()
        page.get_by_text("Nenhum teste cadastrado ainda").wait_for(timeout=5000)
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}"])


def test_filters_are_not_changes(screen, panel_url):
    page = screen
    page.goto(panel_url + "/#/catalog")
    page.locator("#main input[type=search]").first.fill("jelly")
    leave(page)
    assert left(page)
