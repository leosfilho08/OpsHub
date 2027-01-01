import base64
import json
import os
import re
import time
import urllib.request

import pytest
from conftest import ADMIN_PW, skip_intro

ROUTES = ["#/", "#/apps", "#/inbox", "#/doctor", "#/settings", "#/access", "#/backups", "#/backups/historico", "#/backups/ajustes", "#/audit", "#/users", "#/docker", "#/databases",
          "#/apps/new", "#/monitoring", "#/devsecops", "#/security", "#/diagram", "#/infra", "#/servers", "#/groups", "#/ansible", "#/migration", "#/catalog", "#/clients", "#/org",
          "#/integrations", "#/integrations/codigo", "#/integrations/registries", "#/access/google", "#/integrations/monitoramento", "#/checks", "#/ansible/modelos", "#/ansible/repositorios", "#/ansible/executar", "#/network", "#/network/redes", "#/network/redes/opsteira", "#/network/dominios", "#/network/ajustes", "#/start", "#/start/pronto", "#/start/repo", "#/settings/avisos", "#/settings/seguranca", "#/settings/marca", "#/settings/sobre", "#/monitoring/acessos", "#/pipeline", "#/pipeline/codigo", "#/pipeline/aplicacoes", "#/pipeline/linguagens", "#/storage"]


def as_json(data):
    """Resposta simulada. Com o json= do Playwright 1.63 daqui, a lista vazia sai sem dizer que é JSON e a tela não entende."""
    return {"content_type": "application/json", "body": json.dumps(data)}


def add_user(url, name, password, role, intro=False):
    """Cria a pessoa pela API, como administrador. `intro`: ela ainda vai ver a explicação de cada tela."""
    def post(path, body, token=""):
        headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
        return json.load(urllib.request.urlopen(urllib.request.Request(url + path, json.dumps(body).encode(), headers), timeout=10))
    token = post("/api/login", {"username": "admin", "password": ADMIN_PW})["token"]
    post("/api/users", {"username": name, "password": password, "role": role}, token)
    if not intro:
        skip_intro(url, name, password)


# chama a API do painel já com a sessão da página aberta
API = """async ([method, path, body]) => {
    const ask = (method, path, body, more) => fetch(path, { method, headers: { 'Content-Type': 'application/json', 'X-TB-Client': 'web', ...more }, body: body ? JSON.stringify(body) : undefined });
    const { csrf } = await (await ask('GET', '/api/me')).json();
    const answer = await ask(method, path, body, { 'X-TB-CSRF': csrf });
    const data = await answer.json();
    if (!answer.ok) throw new Error(data.error);
    return data;
}"""


def login(page, url, name="admin", password=ADMIN_PW):
    page.goto(url)
    page.fill("input[autocomplete=username]", name)
    page.fill("input[type=password]", password)
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Visão geral", state="attached", timeout=15000)


def as_list(page, key="apps"):
    """Mostra em lista, e não em cartões, como quem já fez essa escolha."""
    page.evaluate("k => localStorage.setItem('tb_view_' + k, 'list')", key)


def test_login_and_main_pages_without_js_errors(page, panel_url):
    login(page, panel_url)
    for r in ROUTES:
        page.goto(panel_url + "/" + r)
        page.wait_for_timeout(500)
        assert page.locator("body").inner_text().strip(), f"página vazia em {r}"
    assert page.errors == []


def test_the_eye_inside_the_password_field_shows_and_hides(page, panel_url):
    page.goto(panel_url)
    field = page.get_by_role("textbox", name="Senha")
    field.fill("segredo")
    eye = page.get_by_role("button", name="Mostrar a senha")
    box, inner = field.bounding_box(), eye.bounding_box()
    assert box["x"] < inner["x"] and inner["x"] + inner["width"] <= box["x"] + box["width"] and box["y"] <= inner["y"] and inner["y"] + inner["height"] <= box["y"] + box["height"]
    eye.click()
    assert field.get_attribute("type") == "text"
    page.get_by_role("button", name="Ocultar a senha").click()
    assert field.get_attribute("type") == "password" and page.errors == []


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


def test_update_card_shows_the_next_version_and_what_changed(page, panel_url):
    """A versão que vem aparece com a lista de mudanças, e a escolha do que receber fica no menu."""
    news = {"version": "2.9.0", "date": "26/12/2026", "items": ["**Novo:** backup fora do servidor", "Correções"]}
    state = {"supported": True, "version": "2.8.0", "exact": True, "sha": "a" * 40, "branch": "develop", "dirty": False, "channel": "versions", "latest": "2.8.0", "behind": 0,
             "news": [], "changes": [], "history": [{**news, "version": "2.8.0"}], "previous": "b" * 40, "previous_name": "2.7.0", "checked_at": 0, "running": 0, "undone": None}
    sent = []

    def answer(route):
        if route.request.method == "PUT":
            sent.append(route.request.post_data_json)
            state["channel"] = sent[-1]["channel"]
            state.update(changes=["abc1234 uma mudança"], behind=3)
        elif route.request.url.endswith("/check"):
            state.update(behind=2, latest="2.9.0", news=[news], checked_at=1)
        route.fulfill(**as_json(state))
    login(page, panel_url)
    page.route("**/api/update*", answer)
    page.route("**/api/update/*", answer)
    page.goto(panel_url + "/#/doctor")
    card = page.locator("section.sect", has_text="Atualização do painel")
    card.get_by_text("Ainda não foi verificado").wait_for(timeout=10000)
    card.get_by_role("button", name="Verificar agora").click()
    card.get_by_role("button", name="Atualizar para 2.9.0").wait_for()
    assert card.locator("li").all_inner_texts() == ["Novo: backup fora do servidor", "Correções"]
    more = card.locator("summary[aria-label='Mais opções da atualização']")
    more.click()
    assert card.get_by_role("button", name="Voltar para 2.7.0").is_visible()
    card.get_by_role("button", name="Escolher o que receber").click()
    page.locator(".modal select").select_option("every")
    page.locator(".modal").get_by_role("button", name="Salvar").click()
    card.get_by_text("3 mudanças novas").wait_for()
    assert sent == [{"channel": "every"}] and "abc1234 uma mudança" in card.inner_text()
    assert page.errors == []


def test_the_globe_spins_stops_and_goes_to_a_country(page, panel_url):
    seen = {"proxy": True, "table_from": "12/2026", "apps": [{"id": 1, "name": "loja"}],
            "places": [{"code": "BR", "hits": 30}, {"code": "JP", "hits": 9}, {"code": "local", "hits": 2}]}
    login(page, panel_url)
    page.route("**/api/monitoring/visits*", lambda r: r.fulfill(**as_json(seen)))
    page.goto(panel_url + "/#/monitoring/acessos")
    page.get_by_role("img", name="Globo com 2 países").wait_for(timeout=10000)
    shot = lambda: page.evaluate("document.querySelector('.globe canvas').toDataURL()")
    page.wait_for_timeout(400)
    a = shot()
    page.wait_for_timeout(600)
    assert shot() != a                                                  # gira sozinho
    page.get_by_role("button", name="Parar").click()
    a = shot()
    page.wait_for_timeout(400)
    assert shot() == a and page.get_by_role("button", name="Girar").is_visible()
    page.get_by_role("button", name="Japão").click()
    page.wait_for_timeout(1500)
    assert shot() != a and page.locator(".lands li").count() == 3 and page.get_by_text("Rede local").is_visible()
    page.evaluate("document.documentElement.dataset.motion = 'reduce'")
    page.get_by_role("button", name="30 dias").click()                  # quem pediu menos movimento vê o globo parado
    page.get_by_role("button", name="Girar").wait_for()
    assert page.errors == []


def test_about_page_and_the_text_to_ask_for_help(page, panel_url):
    login(page, panel_url)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(panel_url + "/#/settings/sobre")
    tools = page.locator("ul.made li")
    tools.filter(has_text="FastAPI").wait_for(timeout=15000)
    assert re.search(r"\d+\.\d+", tools.filter(has_text="Python").inner_text())
    page.get_by_role("button", name="Copiar informações").click()
    page.get_by_text("Informações copiadas").wait_for()
    text = page.evaluate("navigator.clipboard.readText()")
    assert text.startswith("Opsteira ") and "\nPython: 3." in text and "admin" not in text and panel_url not in text
    # quem não é administrador recebe do servidor a página sem versões
    bare = {"made_with": [{"id": "python", "name": "Python", "why": "A linguagem do painel", "where": "No servidor", "logo": ""}], "project": {"home": "", "manual": ""}}
    page.route("**/api/about", lambda r: r.fulfill(**as_json(bare)))
    page.reload()
    page.get_by_text("As versões aparecem só para administradores").wait_for()
    assert not page.get_by_role("button", name="Copiar informações").count() and page.locator("ul.made li").count() == 1
    assert page.errors == []


def test_a_database_goes_back_to_a_chosen_minute(page, panel_url):
    """Ligar, ver desde quando dá para voltar, e escolher entre criar o backup daquele minuto e trocar os dados, que pede o nome."""
    db = {"id": 7, "name": "loja-db", "engine": "postgres", "status": "running", "host": "tb-db-loja-db", "inner_port": 5432, "env_name": "DATABASE_URL", "exposed": False, "port": 15000,
          "links": [], "storage": None, "data_path": "", "pitr": True, "pitr_days": 0}
    redis = {**db, "id": 8, "name": "cache", "engine": "redis", "pitr": False}
    state = {"days": 0, "choices": [3, 7, 14, 30], "running": True, "bytes": 0, "since": None, "since_local": "", "now_local": "2026-12-26T14:40:00", "job": None}
    sent = []

    def answer(route):
        method, body = route.request.method, route.request.post_data_json if route.request.method != "GET" else None
        if method == "PUT":
            state.update(days=body["days"], since=1798290000, since_local="2026-12-26T10:00:00", bytes=5 * 2 ** 20)
        elif method == "POST":
            state["job"] = {"kind": "back", "running": True, "step": "Refazendo as mudanças", "error": "", "done": ""}
        elif state["job"]:
            state["job"] = {**state["job"], "running": False, "done": "O banco voltou para 26/12/2026 às 14:32:05."}
        sent.append((method, body))
        route.fulfill(**as_json(state))
    login(page, panel_url)
    page.route("**/api/databases", lambda r: r.fulfill(**as_json([db, redis])))
    page.route("**/api/databases/7/minute", answer)
    page.goto(panel_url + "/#/databases")
    page.get_by_label("Ações de cache").click()
    assert not page.get_by_text("Voltar no tempo").locator("visible=true").count(), "só o PostgreSQL tem histórico"
    page.keyboard.press("Escape")
    page.get_by_label("Ações de loja-db").click()
    page.get_by_text("Voltar no tempo").locator("visible=true").click()
    box = page.locator(".drawer")
    box.locator("select").select_option("3")
    box.get_by_role("button", name="Ligar").click()
    box.get_by_text("26/12/2026, 10:00:00").wait_for(timeout=5000)
    assert box.get_by_role("button", name="Criar o backup").is_visible() and not box.get_by_text("para confirmar").is_visible()
    box.locator("input[type=datetime-local]").fill("2026-12-26T14:32:05")
    box.get_by_text("Voltar o banco para esse momento").click()
    box.locator("input[autocomplete=off]").fill("loja-db")
    box.get_by_role("button", name="Voltar o banco").click()
    box.get_by_text("refazendo as mudanças").wait_for(timeout=5000)
    box.get_by_text("O banco voltou para 26/12/2026 às 14:32:05.").wait_for(timeout=8000)
    assert [x for x in sent if x[0] != "GET"] == [("PUT", {"days": 3}), ("POST", {"at": "2026-12-26T14:32:05", "restore": True, "confirm": "loja-db"})]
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
    page.wait_for_selector("#main .field-err >> text=/senha/i", timeout=5000)
    assert f.nth(0).get_attribute("aria-invalid") == "true" and f.nth(0).evaluate("e => e === document.activeElement")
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


def test_accessibility_choices_apply_at_once_and_follow_the_account(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/settings/acessibilidade")
    page.get_by_role("group", name="Tamanho do texto").get_by_role("button", name="125%").click()
    page.get_by_role("group", name="Efeito nos botões").get_by_role("button", name="Contorno").click()
    page.hover(".try .btn.pri")
    page.wait_for_selector(".tip:not([hidden])", timeout=3000)
    assert "Botão principal" in page.locator(".tip").inner_text()
    assert page.eval_on_selector(".try .btn.pri", "e => getComputedStyle(e).outlineStyle") == "solid"
    page.keyboard.press("Escape")
    assert not page.locator(".tip").is_visible() and page.locator(".try .btn.pri").get_attribute("title")
    page.wait_for_timeout(600)                                                 # a escolha vai para a conta
    page.evaluate("localStorage.clear()")
    page.reload()
    page.wait_for_selector("html[data-text='125'][data-hv-btn=outline]", timeout=10000)
    page.get_by_role("button", name="Voltar ao padrão").click()
    page.wait_for_selector("html:not([data-text])", timeout=5000)
    page.wait_for_timeout(400)
    assert page.errors == []


def test_api_key_field_is_not_a_password_field_and_refuses_a_password(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/integrations/ia")
    key = page.locator("#ai-card .secret-in")
    key.wait_for(timeout=10000)
    assert key.get_attribute("type") == "text" and page.locator("#ai-card input[type=password]").count() == 0
    key.fill("minhasenha1")
    assert key.evaluate("e => getComputedStyle(e).webkitTextSecurity") == "disc"      # escondida na tela mesmo assim
    page.get_by_role("button", name="Salvar e testar").click()
    page.wait_for_selector("#ai-card .alert.bad", timeout=10000)
    assert "não parece uma chave do Gemini" in page.locator("#ai-card .alert.bad").inner_text()


def test_alert_channels_page_opens_each_channel(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/integrations/canais")
    page.locator("#canal-webhook summary").click()
    page.get_by_placeholder("https://hooks.slack.com/services/…").fill("https://discord.com/api/webhooks/1/x")
    page.wait_for_selector("text=Reconhecido: Discord", timeout=5000)
    assert "deploy.success" not in page.locator("#main").inner_text()
    assert page.errors == []


def test_offsite_copy_is_turned_on_and_offers_the_recovery_sheet(page, panel_url, tmp_path):
    login(page, panel_url)
    page.goto(panel_url + "/#/backups/ajustes")
    page.get_by_role("button", name="Ligar cópia").click()
    drawer = page.locator(".drawer")
    drawer.get_by_role("button", name="Pasta", exact=True).click()
    drawer.get_by_placeholder("/mnt/backup-externo/opsteira").fill(str(tmp_path / "disco"))
    drawer.get_by_role("button", name="Gerar").click()
    drawer.get_by_role("button", name="Testar e salvar").click()
    with page.expect_download() as d:
        page.get_by_role("button", name="Baixar folha").click()
    with open(d.value.path(), encoding="utf-8") as f:
        sheet = f.read()
    assert re.search(r"Senha da cópia: (\w{4}-){5}\w{4}\n", sheet) and str(tmp_path / "disco") in sheet
    page.get_by_role("button", name="Ver cópias").wait_for(timeout=5000)
    page.locator("summary[aria-label='Mais ações da cópia']").click()
    page.locator(".menu[open]").get_by_text("Desligar", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Desligar").click()
    page.get_by_role("button", name="Ligar cópia").wait_for(timeout=5000)
    assert page.errors == []


def test_service_folders_are_chosen_and_restore_tests_are_shown(page, panel_url):
    login(page, panel_url)
    calls = []
    svc = {"id": 7, "name": "filmes", "title": "Jellyfin", "every_h": 24, "keep": 3, "last": 1, "copied": ["/config", "/media"], "left_out": ["/cache"]}
    tests = [{"kind": "service", "ref_id": 7, "name": "filmes", "ok": 0, "detail": "o arquivo foi alterado", "outside": 1, "at": 1}]

    def overview(route):
        real = route.fetch().json()
        real["overview"].update(services=[svc], restore={"every_d": 30, "running": "", "total": 2, "items": tests})
        route.fulfill(json=real)

    def answer(route):
        if route.request.method != "GET":
            calls.append((route.request.method, route.request.url.split("/api/")[1], route.request.post_data_json))
            return route.fulfill(json={"ok": True})
        route.fulfill(json={"every_h": 24, "keep": 3, "chosen": False, "free": 9e9, "folders": [{"path": "/config", "size": 2048, "copy": True, "remade": False}, {"path": "/media", "size": 4e9, "copy": True, "remade": False},
                                                                                                {"path": "/cache", "size": 100, "copy": False, "remade": True}]})
    page.route("**/api/backups", overview)
    page.route("**/api/services/7/backup", answer)
    page.route("**/api/backups/test**", answer)
    page.route("**/api/backups/test/policy", answer)
    page.goto(panel_url + "/#/backups")
    row = page.get_by_role("row", name="filmes")
    assert "não restaura" in row.inner_text() and "sem /cache" in row.inner_text()
    page.locator("summary[aria-label='Ações de filmes']").click()
    page.locator(".menu[open]").get_by_text("Escolher pastas e agenda").click()
    drawer = page.locator(".drawer")
    drawer.get_by_label("/media").uncheck()
    assert "Escolhido: 2 KB" in drawer.inner_text()
    drawer.get_by_role("button", name="Salvar").click()
    drawer.wait_for(state="detached", timeout=5000)
    page.goto(panel_url + "/#/backups/ajustes")
    page.get_by_label("De quanto em quanto tempo testar").select_option("7")
    page.get_by_role("button", name="Testar todos agora").click()
    page.wait_for_timeout(300)
    assert calls == [("PUT", "services/7/backup", {"every_h": 24, "keep": 3, "skip": ["/media", "/cache"]}), ("PUT", "backups/test/policy", {"every_d": 7}), ("POST", "backups/test", {})]
    assert page.errors == []


def test_what_was_never_copied_is_copied_with_one_button(page, panel_url):
    login(page, panel_url)
    calls = []

    def overview(route):
        real = route.fetch().json()
        db = {"id": 5, "engine": "postgres", "every_h": 24, "keep": 7, "pitr_days": 0}
        real["overview"].update(databases=[{**db, "name": "loja", "last": None}, {**db, "id": 6, "name": "blog", "last": None}],
                                panel={"every_h": 24, "keep": 7, "last": 1}, apps=[], services=[], vault=None)
        route.fulfill(json=real)
    page.route("**/api/backups", overview)
    page.route("**/api/databases/*/backup", lambda r: (calls.append(r.request.url.split("/api/")[1]), r.fulfill(json={"ok": True})))
    page.goto(panel_url + "/#/backups")
    page.get_by_role("button", name="Copiar o que falta").click()
    page.wait_for_timeout(600)
    assert calls == ["databases/5/backup", "databases/6/backup"]
    for tab in ("Histórico", "Ajustes"):
        page.get_by_role("link", name=tab).click()
        page.wait_for_function("t => document.querySelector('.tabs a.on')?.textContent.startsWith(t)", arg=tab)
        assert page.get_by_role("button", name="Copiar o que falta").count() == 0
    assert page.errors == []


def test_the_tunnel_is_turned_on_step_by_step(page, panel_url):
    login(page, panel_url)
    calls, on = [], {"on": True, "status": "healthy", "word": "ligado", "zones": ["casa.com.br"], "hosts": ["loja.casa.com.br"], "taken": {}, "error": "", "deep": []}

    def answer(route):
        calls.append((route.request.method, route.request.url.split("/api/")[1], route.request.post_data_json))
        route.fulfill(json=["casa.com.br"] if route.request.url.endswith("/zones") else on)

    def overview(route):
        real = route.fetch().json()
        route.fulfill(json={**real, "tunnel": on if len(calls) > 1 else {"on": False}})
    page.route("**/api/tunnel**", answer)
    page.route("**/api/tunnel/zones", answer)
    page.route("**/api/network/domains", overview)
    page.goto(panel_url + "/#/network/dominios")
    page.get_by_role("button", name="Começar").click()
    drawer = page.locator(".drawer")
    drawer.get_by_label("Chave da Cloudflare").fill("abc")
    drawer.get_by_role("button", name="Conferir a chave").click()
    drawer.get_by_text("A chave funciona").wait_for(timeout=5000)
    drawer.get_by_role("button", name="Ligar o túnel").click()
    page.get_by_text("No ar pelo túnel").wait_for(timeout=5000)
    assert calls == [("POST", "tunnel/zones", {"token": "abc"}), ("POST", "tunnel", {"token": "abc", "zone": "casa.com.br"})]
    assert page.errors == []


def test_telegram_channel_finds_who_receives(page, panel_url):
    login(page, panel_url)
    saved = []
    tg = {"bot": "avisos_bot", "has_token": True, "ready": False, "to": [], "credential": {"saved": True, "hint": "…_xyz", "updated_at": 1, "last_test": None, "history": []}}

    def settings(route):
        if route.request.method == "PUT":
            saved.append(route.request.post_data_json["telegram"])
            tg.update(ready=True, to=[saved[-1]["add"]])
            return route.fulfill(json={"ok": True})
        real = route.fetch().json()
        return route.fulfill(json={**real, "telegram": tg})
    page.route("**/api/notifications", settings)
    page.route("**/api/notifications/telegram/chats", lambda r: r.fulfill(json={"bot": "avisos_bot", "chats": [{"id": "-1001", "name": "Equipe de TI", "kind": "grupo"}]}))
    page.goto(panel_url + "/#/integrations/canais")
    page.locator("#canal-telegram summary").first.click()
    page.get_by_role("button", name="Procurar conversas").click()
    page.get_by_role("button", name="Avisar aqui").click()
    page.get_by_role("button", name="Parar de avisar Equipe de TI").wait_for(timeout=5000)
    assert saved == [{"add": {"id": "-1001", "name": "Equipe de TI", "kind": "grupo"}}]
    assert page.locator("#canal-telegram .badge").first.inner_text() == "pronto, falta testar"
    assert page.errors == []


def test_diagram_organizes_items_and_opens_details_by_keyboard(page, panel_url):
    login(page, panel_url)
    graph = {"integrations": [], "edges": [{"id": "e1", "from": "proxy", "to": "app:1", "kind": "http", "label": "loja.exemplo", "removable": False},
                                           {"id": "e2", "from": "app:1", "to": "db:1", "kind": "data", "label": "DATABASE_URL", "removable": True}]}
    app = {"id": "app:1", "kind": "app", "ref": 1, "label": "loja", "sub": "1 cópia", "status": "live", "app_type": "web", "domain": "loja.exemplo", "repo": "loja", "branch": "main",
           "servers": [{"id": "server:local", "label": "Este computador", "count": 1}], "detail": {}, "cfg": {"kind": "web"},
           "links": [{"id": "db:1", "label": "loja-db", "kind": "data", "dir": "out", "text": "DATABASE_URL"}]}
    others = [{"id": "proxy", "kind": "proxy", "label": "Proxy HTTPS"}, {"id": "db:1", "kind": "db", "ref": 1, "label": "loja-db"}, {"id": "db:2", "kind": "db", "ref": 2, "label": "avulso"},
              {"id": "server:local", "kind": "server", "label": "Este computador"}]
    graph["nodes"] = [app] + [{"sub": "", "status": "bad" if o["id"] == "db:2" else "ok", "links": [], **o} for o in others]
    page.route("**/api/diagram", lambda r: r.fulfill(json=graph))
    page.goto(panel_url + "/#/diagram")
    page.wait_for_selector(".mp-line", state="attached", timeout=10000)
    page.wait_for_function("[...document.querySelectorAll('.mp-line')].every(l => l.getAttribute('d'))", timeout=5000)
    assert page.locator(".mp-line").count() == 2
    for width in (1024, 1280, 1366, 1440, 1536, 1920):             # as três colunas cabem inteiras; sem espaço ao lado, o resumo desce
        page.set_viewport_size({"width": width, "height": 800})
        page.wait_for_timeout(120)
        assert page.evaluate("() => { const m = document.querySelector('.mp-lay').firstChild.getBoundingClientRect(); return [...document.querySelectorAll('.mp-n')].every(n => n.getBoundingClientRect().right <= m.right + 1); }"), width
    page.set_viewport_size({"width": 1280, "height": 800})
    page.locator(".mp-n[data-id='app:1']").focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(".mp-side.open >> text=Vincular banco", timeout=5000)
    assert page.locator(".mp-n.near").count() == 1 and page.locator(".mp-line.on").count() == 2
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.dataset.id") == "app:1" and not page.locator(".mp-side.open").count()
    page.get_by_role("button", name="Com problema", exact=True).click()
    assert page.locator(".mp-n").all_inner_texts()[0].startswith("avulso") and page.locator(".mp-n").count() == 1
    assert page.errors == []


def test_audit_filters_exports_and_changes_retention(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/audit")
    page.get_by_label("Buscar", exact=True).fill("nada-com-esse-nome")
    page.wait_for_selector("text=Nenhum registro com esses filtros")
    page.get_by_label("Buscar", exact=True).fill("login.ok")
    page.wait_for_selector("tbody >> text=Entrou no painel")
    page.get_by_label("Buscar", exact=True).fill("entrou no")                  # também se acha pelas palavras da tela
    page.wait_for_selector("tbody >> text=Entrou no painel")
    page.get_by_label("Buscar", exact=True).fill("login.ok")
    page.wait_for_timeout(600)
    with page.expect_download() as d:
        page.click("summary:has-text('Exportar')")
        page.click("text=Planilha (CSV)")
    text = open(d.value.path(), encoding="utf-8-sig").read()
    assert text.startswith("quando (UTC") and "login.ok" in text and re.fullmatch(r"auditoria-\d{4}-\d\d-\d\d\.csv", d.value.suggested_filename)
    page.get_by_role("button", name="Tempo de guarda").click()
    page.get_by_label("Guardar os registros por").select_option("365")
    page.get_by_role("button", name="Salvar", exact=True).click()
    page.wait_for_selector("text=tempo de guarda: 1 ano")
    assert page.errors == []


def test_running_install_follows_the_person_to_other_pages(page, panel_url):
    """A instalação continua à vista fora do catálogo e a janela mostra as etapas."""
    job = {"id": 7, "name": "jellyfin", "title": "Jellyfin", "item_id": 1, "kind": "service", "status": "running", "step": "image", "error": "", "created_by": "admin", "created_at": 0, "finished_at": None,
           "ref_kind": None, "ref_id": None, "percent": 43, "stopping": False, "steps": [{"key": "image", "label": "Baixar a imagem", "state": "running"}, {"key": "container", "label": "Criar o container", "state": "pending"}],
           "progress": {"phase": "download", "bytes": 100 << 20, "total": 200 << 20, "total_known": True, "speed": 10 << 20, "layers": 5, "fraction": 0.5}}
    page.route("**/api/catalog/installs", lambda r: r.fulfill(json=[job]))
    page.route("**/api/catalog/installs/7", lambda r: r.fulfill(json={**job, "log": "Baixando", "result": {}}))
    login(page, panel_url)
    page.goto(panel_url + "/#/apps")
    dock = page.get_by_role("region", name="Aplicativos em andamento")
    dock.wait_for(timeout=5000)
    assert "43%" in dock.inner_text() and "100 MB de 200 MB" in dock.inner_text() and "10 MB/s" in dock.inner_text()
    dock.get_by_role("button", name="Jellyfin").click()
    box = page.get_by_role("dialog")
    box.get_by_text("Criar o container").wait_for(timeout=5000)
    assert box.get_by_role("progressbar").get_attribute("aria-valuenow") == "43"
    page.keyboard.press("Escape")
    page.wait_for_selector("[role=dialog]", state="detached", timeout=5000)
    assert dock.is_visible() and page.errors == []


def test_guide_goes_from_the_repository_to_the_live_application(page, panel_url):
    """O guia lê o repositório, cadastra com o que a pessoa conferiu, mostra a falha com a correção e termina no ar."""
    sent = []
    read = {"repo_url": "https://github.com/ana/loja", "branch": "main", "branches": ["main", "dev"], "name": "loja", "context_dir": ".", "folders": [], "found": True, "has_config": False, "kind": "web",
            "compose": False, "dockerfile": False, "stack": {"id": "node", "name": "Node.js", "reason": "package.json"}, "container_port": 4000, "port_found": True, "health_path": "/", "test": None, "parts": [], "why_not": None,
            "tests": [{"name": "Testes do Node.js", "image": "node:22-alpine", "command": "npm test", "dir": ".", "opens_app": False}],
            "migration": {"tool": "Prisma", "command": "npx prisma migrate deploy", "at_start": False, "own_image": False},
            "env": [{"key": "LOG_LEVEL", "value": "info", "secret": False, "database": ""}, {"key": "DATABASE_URL", "value": "", "secret": True, "database": "postgres"}]}
    app = {"id": 9, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "context_dir": ".", "container_port": 4000, "health_path": "/", "has_git_token": False, "auto_deploy": 1,
           "repo_url": read["repo_url"], "url": "http://127.0.0.1:13999", "current": None, "last_deployment": {"id": 5, "status": "failed"}}
    stages = [{"name": "source", "label": "Código", "status": "success", "started_at": 1, "finished_at": 3}, {"name": "candidate", "label": "Candidato", "status": "failed", "started_at": 3, "finished_at": 9}]
    dep = {"id": 5, "status": "failed", "approval": "", "note": "", "started_at": 1, "finished_at": 9, "stages": stages,
           "diagnosis": {"matched": "health_404", "cause": "O caminho não existe.", "fix": ["Troque o caminho."], "first_error": "404"}}

    def reply(body):
        def go(route):
            r = route.request
            if r.method != "GET":
                sent.append((r.method, r.url.split("/api/")[1], r.post_data_json))
            if r.method == "PATCH":
                dep["status"], app["current"], app["last_deployment"] = "success", {"id": 5}, {"id": 5, "status": "success"}
            route.fulfill(json=body() if callable(body) else body)
        return go
    page.route("**/api/repo/inspect", reply(read))
    page.route("**/api/projects", reply({"apps": [{"id": 9, "name": "loja"}], "databases": ["loja-db"], "notes": [], "deployment": 5}))
    page.route("**/api/apps/9", reply(lambda: app))
    page.route("**/api/apps/9/*", reply({"deployment": 5}))
    page.route("**/api/deployments/5", reply(lambda: dep))
    login(page, panel_url)
    page.goto(panel_url + "/#/start")
    page.get_by_role("link", name="Usar o meu repositório").click()
    page.get_by_label("Endereço do repositório").click()
    page.keyboard.type("github.com/ana/loja")          # tecla por tecla: fill() não passa pelo teclado
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Projeto reconhecido: Node.js", timeout=5000)
    assert page.get_by_label("De onde vem DATABASE_URL").input_value() == "banco"          # o painel cria o banco e preenche
    page.get_by_role("button", name="Publicar", exact=True).click()
    page.wait_for_selector("text=loja não foi publicada", timeout=5000)
    assert [(m, u) for m, u, _ in sent[1:]] == [("POST", "projects")]
    part = sent[1][2]["parts"][0]
    assert part["container_port"] == 4000 and part["env"] == [{"key": "LOG_LEVEL", "value": "info", "secret": False}, {"key": "DATABASE_URL", "database": "postgres"}]
    assert part["release_command"] == "npx prisma migrate deploy" and part["backup"] and part["tests"][0]["command"] == "npm test" and part["block_tests"] is False
    page.get_by_label("Caminho da verificação de saúde").fill("/ok")
    page.get_by_role("button", name="Tentar de novo").click()
    page.wait_for_selector("text=loja está no ar", timeout=5000)
    assert next(b for m, u, b in sent if m == "PATCH")["health_path"] == "/ok"
    assert page.get_by_role("link", name="Abrir (nova aba)").get_attribute("href") == app["url"]
    assert page.errors == []


def test_checkboxes_inside_a_side_panel_react_to_clicks(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/ansible/modelos")
    page.get_by_role("button", name="Novo modelo").click()
    page.locator(".drawer summary", has_text="Limitar a partes").click()
    page.locator(".drawer").get_by_text("Docker", exact=True).click()
    assert page.locator(".drawer").get_by_label("Docker", exact=True).is_checked()
    assert page.errors == []


def test_each_ansible_pending_item_opens_where_it_is_solved(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/ansible/resumo")
    page.wait_for_selector("text=pendências antes de aplicar")
    assert page.get_by_role("navigation", name="Ansible").get_by_role("link").all_inner_texts() == ["Situação", "Executar", "Playbooks", "Configuração"]
    page.get_by_role("button", name="Resolver: Defina o IP").click()
    page.wait_for_function("() => document.activeElement.id === 'af-admin_cidr'", timeout=5000)
    page.goto(panel_url + "/#/ansible/resumo")
    page.get_by_role("button", name="Resolver: Falta o segredo: Senha do Grafana").click()
    page.locator(".drawer", has_text="Definir: Senha do Grafana").wait_for(timeout=5000)
    page.keyboard.press("Escape")
    for old in ("servidores", "segredos", "versoes"):      # endereços antigos
        page.goto(panel_url + "/#/ansible/" + old)
        page.wait_for_selector(f"[data-block={old}][open]", timeout=5000)
        page.wait_for_function("k => document.activeElement.closest('[data-block]')?.dataset.block === k", arg=old, timeout=5000)
    assert page.errors == []


def test_choices_inside_a_side_panel_really_change(page, panel_url):
    """Caixas e opções do painel lateral: um clique cancelado sem aviso salvava a escolha antiga."""
    login(page, panel_url)
    page.goto(panel_url + "/#/clients")
    page.get_by_role("button", name="Nova organização").first.click()
    page.locator(".drawer input").first.fill("Padaria Sol")
    page.locator(".drawer .switch").click()
    assert not page.locator(".drawer input[type=checkbox]").is_checked()
    page.get_by_role("button", name="Criar organização").click()
    page.wait_for_selector("text=rede comum", timeout=5000)
    page.get_by_role("button", name="Adicionar pessoa").click()
    page.locator(".drawer input").first.fill("ana.souza")
    page.locator(".drawer .pick", has_text="Responsável").click()
    page.locator(".drawer .btn.pri").click()
    page.wait_for_selector("text=Link para criar a senha", timeout=5000)
    page.keyboard.press("Escape")
    assert "Responsável" in page.locator("#main table").inner_text()
    assert page.errors == []


def test_side_menu_bar_only_shows_while_in_use(page, panel_url):
    """Parado, o menu não mostra a barra, e a borda avisa que há mais itens; ao rolar, a barra volta sem mover os ícones."""
    page.set_viewport_size({"width": 1280, "height": 500})
    login(page, panel_url)
    page.evaluate("""() => localStorage.setItem('tb_menu', JSON.stringify(Object.fromEntries([...document.querySelectorAll('.ng')].map(g => [g.dataset.g, true]))))""")
    page.reload()                                                              # todos os grupos abertos: não cabem na tela
    thumb = "() => getComputedStyle(document.getElementById('nav'), '::-webkit-scrollbar-thumb').backgroundColor"
    left = "() => document.querySelector('#nav .ng a').getBoundingClientRect().left"
    hidden = "rgba(0, 0, 0, 0)"
    page.mouse.move(800, 300)
    page.wait_for_selector("#nav.more-down:not(.more-up):not(.moving)")
    x = page.evaluate(left)
    assert page.evaluate(thumb) == hidden
    page.hover("#nav .ng a >> nth=0")
    assert page.evaluate(thumb) != hidden and page.evaluate(left) == x
    page.mouse.move(800, 300)
    page.locator("#nav .ng a").last.focus()
    page.wait_for_selector("#nav.more-up.moving")
    assert page.evaluate(thumb) != hidden
    page.wait_for_selector("#nav:not(.moving)")
    assert page.evaluate(thumb) == hidden and page.errors == []


def test_menu_items_and_row_buttons_stay_aligned(page, panel_url):
    """O item do menu não sai do bloco, nenhum nome é cortado, e os botões das linhas ficam na mesma coluna com ou sem menu."""
    page.set_viewport_size({"width": 1440, "height": 900})
    login(page, panel_url)
    page.goto(panel_url + "/#/ansible/segredos")
    page.wait_for_selector("td.act details.menu")
    outside = page.evaluate(
        """() => { const width = el => { const r = document.createRange(); r.selectNodeContents(el); return r.getBoundingClientRect().width; };
          return [...document.querySelectorAll('.ng.open')].flatMap(g => [...g.querySelectorAll('a')].filter(a => {
            const name = a.querySelector('.lb');
            return a.getBoundingClientRect().right > g.getBoundingClientRect().right || width(name) > name.getBoundingClientRect().width;
          }).map(a => a.textContent)); }"""
    )
    edges = page.evaluate(
        """() => [...document.querySelectorAll('td.act')].map(c => [!!c.querySelector('details.menu'),
          Math.round(c.querySelector('.btn').getBoundingClientRect().right)])"""
    )
    assert outside == []
    assert {has for has, _ in edges} == {True, False} and len({x for _, x in edges}) == 1
    assert page.errors == []


def test_similar_screens_share_a_menu_item_as_tabs(page, panel_url):
    """O item do menu continua marcado em todas as abas dele, os endereços antigos abrem a tela certa e o menu cabe em um monitor Full HD."""
    page.set_viewport_size({"width": 1920, "height": 950})
    login(page, panel_url)
    assert page.evaluate("() => { const n = document.getElementById('nav'); return n.scrollHeight <= n.clientHeight; }")
    current = page.locator(".side [aria-current=page], .side .on")
    page.goto(panel_url + "/#/devsecops/waivers")
    page.wait_for_selector("h1:has-text('Regras de segurança')")
    tabs = page.get_by_role("navigation", name="Proteção")
    assert tabs.get_by_role("link").all_inner_texts() == ["Situação", "Verificações automáticas", "Regras de segurança"]
    assert current.first.inner_text().strip() == "Proteção"
    tabs.get_by_role("link", name="Verificações automáticas").click()
    page.wait_for_selector("h1:has-text('Verificações automáticas')")
    tabs.locator("[aria-current=page]", has_text="Verificações automáticas").wait_for(timeout=5000)       # a marca entra logo depois do título
    assert current.first.inner_text().strip() == "Proteção"
    page.goto(panel_url + "/#/doctor")
    page.wait_for_selector("h1:has-text('Diagnóstico')")
    assert current.first.inner_text().strip() == "Configurações"
    assert page.errors == []


def test_integrations_gather_the_outside_accounts(page, panel_url):
    """Uma lista com a situação de cada conta, os endereços antigos chegam ao lugar novo e quem não administra só vê o que pode abrir."""
    login(page, panel_url)
    page.goto(panel_url + "/#/integrations")
    page.wait_for_selector("#main .items .it")
    names = page.locator("#main .items .it b").all_inner_texts()
    assert names == ["GitHub e GitLab", "Docker Hub e registries", "Canais de aviso", "Assistente de IA", "Grafana e Prometheus", "Cofres de segredos"]
    for old, tab in (("#/github", "GitHub e GitLab"), ("#/settings/ia", "Assistente de IA"), ("#/devsecops/registries", "Docker Hub e registries"), ("#/settings/plataforma", "Todas")):
        page.goto(panel_url + "/" + old)
        page.wait_for_selector(f".tabs [aria-current=page]:has-text('{tab}'), .tabs .on:has-text('{tab}')", timeout=5000)
    assert page.errors == []


def test_team_member_sees_integrations_without_secrets(page, panel_url):
    """Quem só lê abre as abas liberadas para a equipe; as de credencial de administrador não aparecem."""
    add_user(panel_url, "leitora", "Leitora-Teste-123", "viewer")
    login(page, panel_url, "leitora", "Leitora-Teste-123")
    page.goto(panel_url + "/#/integrations")
    page.wait_for_selector("#main .items .it")
    assert page.locator("#main .items .it b").all_inner_texts() == ["GitHub e GitLab", "Grafana e Prometheus"]
    page.goto(panel_url + "/#/settings/avisos")
    page.wait_for_selector("h2:has-text('Limites dos alertas')")
    assert page.locator("#main input:not([disabled])").count() == 0 and not page.locator("h2:has-text('O que avisar')").count()
    page.goto(panel_url + "/#/network/dominios")
    page.wait_for_selector("h2:has-text('Endereço do painel')")
    assert not page.get_by_role("button", name="Salvar endereço").count()
    assert page.errors == []


def test_overview_lists_what_needs_the_person(page, panel_url):
    """Cada falha aparece uma vez, com o motivo e o caminho, e o menu mostra as seções separadas."""
    def broken(route):
        data = route.fetch().json()
        app = {"id": 1, "name": "loja", "state": "failed", "kind": "web", "current": None, "sample": None, "awaiting_approval": [], "running_pipeline": False,
               "recent": [{"id": 9, "status": "failed"}], "problem": {"stage": "Código", "cause": "a branch configurada não existe"},
               "last_deployment": {"id": 9, "status": "failed", "started_at": 1, "finished_at": 2}}
        route.fulfill(json={**data, "apps": [app], "activity": [{"id": 9, "app_id": 1, "app": "loja", "status": "failed", "trigger": "manual", "finished_at": 2, "started_at": 1, "commit_msg": ""}]})
    page.route("**/api/overview", broken)
    login(page, panel_url)
    page.goto(panel_url + "/#/")        # sem aplicação de verdade, o primeiro acesso abre o guia
    todo = page.get_by_role("region", name="Pendências")
    todo.wait_for(timeout=5000)
    assert "loja não foi publicada" in todo.inner_text() and "A branch configurada não existe" in todo.inner_text()
    assert todo.get_by_role("link", name="Ver como resolver").get_attribute("href") == "#/apps/1/pipelines/9"
    assert page.locator("#main a[href='#/apps/1/pipelines/9']:visible", has_text="Ver").count() == 1
    assert "0 de 1" in page.get_by_role("region", name="Resumo da plataforma").inner_text()
    assert page.locator("#nav .ng-h").all_inner_texts()[:2] == ["Início", "Projetos"]
    page.get_by_role("button", name="Buscar").click()
    page.get_by_role("combobox", name="Buscar no painel inteiro").fill("devsecops")
    page.keyboard.press("Enter")
    page.wait_for_selector("h1:has-text('Regras de segurança')")
    assert page.errors == []


def test_overview_cards_filters_and_timeline(page, panel_url):
    """Cada cartão diz a situação, o filtro de um toque conta e filtra, e a linha do tempo mostra onde a publicação parou."""
    def app(i, name, state, dep, **extra):
        return {"id": i, "name": name, "state": state, "kind": "web", "current": {"commit_sha": "a" * 40, "commit_msg": "ok"}, "awaiting_approval": [], "running_pipeline": False, "problem": None,
                "sample": {"cpu": 1, "mem_mb": 50, "latency_ms": 5, "healthy": 1}, "last_deployment": {"id": i, "status": dep, "started_at": 1, "finished_at": 9}, **extra}

    def fake(route):
        stage = lambda name, label, status, a=None, b=None: {"name": name, "label": label, "status": status, "started_at": a, "finished_at": b}
        route.fulfill(json={**route.fetch().json(), "apps": [app(1, "loja", "live", "success"), app(2, "fila", "live", "failed"), app(3, "mural", "stopped", "success")], "activity": [], "services": None,
                            "dora": {"deploys_30d": 9, "success_30d": 7, "warnings_30d": 2, "success_rate": 78, "rollbacks_30d": 0, "avg_pipeline_s": 40},
                            "databases": 3, "databases_state": {"up": 2, "down": 1, "late": 1}, "last_backup": 1,
                            "host": {"ts": time.time(), "cpu": {"pct": 10, "limit": 90}, "mem": {"pct": 40, "limit": 90}, "disk": {"pct": 88, "limit": 85}},
                            "focus": {"id": 2, "app_id": 2, "app": "fila", "status": "failed", "trigger": "manual", "commit_sha": "b" * 40, "commit_msg": "Muda o envio", "commit_author": "Bruno", "branch": "main",
                                      "started_at": 1, "finished_at": 55, "warnings": 0, "problem": {"stage": "Testes", "cause": "2 testes falharam"}, "live_sha": "a" * 40,
                                      "stages": [stage("source", "Código", "success", 1, 7), stage("test", "Testes", "failed", 7, 55), stage("build", "Build", "pending"), stage("deploy", "Colocar no ar", "pending")]}})
    page.route("**/api/overview", fake)
    login(page, panel_url)
    page.goto(panel_url + "/#/")        # sem aplicação de verdade, o primeiro acesso abre o guia
    cards = page.get_by_role("region", name="Resumo da plataforma")
    cards.get_by_text("disco quase cheio").wait_for(timeout=5000)
    text = cards.inner_text()
    assert all(x in text for x in ("5 deram certo", "2 com avisos", "2 falharam", "1 parado", "1 backup atrasado", "1 parada", "88%")), text
    quick, rows = page.get_by_role("group", name="Mostrar"), page.locator(".ov-main tbody tr")
    assert quick.get_by_role("button").all_inner_texts() == ["Todas\n3", "No ar\n2", "Com falhas\n1", "Aguardando aprovação\n0", "Paradas\n1"]
    quick.get_by_role("button", name="Com falhas").click()
    assert rows.count() == 1 and "fila" in rows.inner_text() and quick.get_by_role("button", name="Com falhas").get_attribute("aria-pressed") == "true"
    quick.get_by_role("button", name="Aguardando aprovação").click()
    page.get_by_role("button", name="Limpar busca e filtros").click()
    assert rows.count() == 3 and quick.get_by_role("button", name="Todas").get_attribute("aria-pressed") == "true"
    line = page.get_by_role("region", name="Publicação de fila")
    assert [x.split("\n")[-1] for x in line.locator(".tl li").all_inner_texts()] == ["6 s", "48 s", "não rodou", "não rodou"]
    assert "2 testes falharam" in line.inner_text() and line.get_by_role("link", name="Abrir o log da falha").get_attribute("href") == "#/apps/2/pipelines/2"
    assert page.errors == []


def test_tests_nobody_turned_on_say_so_and_turn_on_with_one_button(page, panel_url):
    """A etapa Testes pulada diz que os testes do código estão desligados, em vez de parecer defeito, e o botão liga todos."""
    stage = lambda name, label, status: {"name": name, "label": label, "status": status, "started_at": 1, "finished_at": 7}
    asked = []

    def fake(route):
        route.fulfill(json={**route.fetch().json(), "apps": [{"id": 2, "name": "fila", "state": "live", "kind": "web", "current": {"commit_sha": "a" * 40, "commit_msg": "ok"}, "awaiting_approval": [], "running_pipeline": False,
                            "problem": None, "sample": None, "last_deployment": {"id": 2, "status": "success", "started_at": 1, "finished_at": 9}}], "activity": [], "services": None,
                            "focus": {"id": 2, "app_id": 2, "app": "fila", "status": "success", "trigger": "manual", "commit_sha": "b" * 40, "commit_msg": "Muda", "commit_author": "Bruno", "branch": "main", "started_at": 1,
                                      "finished_at": 55, "warnings": 0, "problem": None, "live_sha": "b" * 40, "idle_tests": {"names": ["Testes do Node.js (backend)", "Testes do Node.js (frontend)"]},
                                      "stages": [stage("source", "Código", "success"), stage("test", "Testes", "skipped"), stage("build", "Build", "success")]}})

    def adopt(route):
        asked.append(route.request.method)
        route.fulfill(json={"added": 2, "runs": [1, 2], "skipped": []})
    page.route("**/api/overview", fake)
    page.route("**/api/apps/2/tests/adopt", adopt)
    login(page, panel_url)
    page.goto(panel_url + "/#/")
    step = page.get_by_role("region", name="Publicação de fila").locator(".tl li").nth(1)
    step.get_by_text("desligados").wait_for(timeout=5000)
    assert "o código tem 2 conjuntos" in step.inner_text() and "não rodou" not in step.inner_text()
    step.get_by_role("button", name="Ligar os testes do código").click()
    page.wait_for_url("**/#/apps/2/tests")
    assert asked == ["POST"]


def test_the_version_beside_the_logo_opens_about(page, panel_url):
    login(page, panel_url)
    version = page.locator(".side-ver")
    assert re.fullmatch(r"v\d+\.\d+\.\d+", version.inner_text())
    version.click()
    page.wait_for_selector("h2:has-text('Tecnologias')")
    page.get_by_role("button", name="Recolher o menu").click()
    assert not version.is_visible() and page.errors == []


def test_the_logo_leads_to_the_overview(page, panel_url):
    login(page, panel_url)
    for rail in (False, True):                       # menu aberto e recolhido
        page.goto(panel_url + "/#/backups")
        page.wait_for_selector("h1:has-text('Backups')")
        if rail:
            page.get_by_role("button", name="Recolher o menu").click()
        page.get_by_role("link", name="Opsteira: ir para a Visão geral").click()
        page.wait_for_selector("h1:has-text('Visão geral')")


def test_catalog_services_appear_apart_from_applications(page, panel_url):
    """Com serviços e nenhuma aplicação: número próprio, lista com Abrir, e o que parou vai para "Pendências"."""
    def svc(i, title, up):
        return {"id": i, "name": title.lower(), "title": title, "up": up, "cpu": 1.0, "mem_mb": 50, "domain": "", "expose": False, "web": {"port": 18096, "scheme": "http", "ready": True} if up else None}
    services = {"list": [svc(1, "Jellyfin", 1), svc(2, "Notas", 0)], "off": 1}
    page.route("**/api/overview", lambda r: r.fulfill(json={**r.fetch().json(), "apps": [], "services": services}))
    page.route("**/api/services/on-air", lambda r: r.fulfill(json=services))
    login(page, panel_url)
    page.get_by_role("region", name="Pendências").get_by_text("Notas está fora do ar").wait_for(timeout=5000)
    text = page.get_by_role("region", name="Outros números").inner_text()
    assert "1 de 2\nServiços do catálogo no ar\n1 fora do ar, 1 desligado" in text
    assert page.get_by_role("link", name="Abrir Jellyfin em outra aba").get_attribute("href") == "http://127.0.0.1:18096"
    page.goto(panel_url + "/#/apps")
    page.get_by_text("1 serviço do catálogo está no ar: Jellyfin").wait_for(timeout=5000)
    assert page.errors == []


def test_phone_bar_and_full_screen_menu(page, panel_url):
    """No celular: nomes da barra com respiro e largura fixa; menu com busca e recentes, que o "voltar" fecha."""
    login(page, panel_url)
    page.set_viewport_size({"width": 320, "height": 700})
    page.goto(panel_url + "/#/backups")
    page.wait_for_selector("h1:has-text('Backups')")
    sizes = """() => { const r = [...document.querySelectorAll('.tabbar .lb')].map(e => e.getBoundingClientRect());
                       return {gaps: r.slice(1).map((x, i) => x.left - r[i].right), widths: r.map(x => Math.round(x.width))}; }"""
    before = page.evaluate(sizes)
    page.locator(".tabbar a", has_text="Aplicações").click()
    page.wait_for_selector("h1:has-text('Aplicações')")
    after = page.evaluate(sizes)
    assert min(after["gaps"]) >= 8 and before["widths"] == after["widths"]

    opened = page.locator(".mm")
    page.get_by_role("button", name="Menu", exact=True).click()
    menu = page.get_by_role("dialog", name="Menu")
    menu.wait_for(timeout=5000)
    assert menu.get_by_role("region", name="Recentes").inner_text().split() == ["Recentes", "Backups"]
    assert menu.locator("button[aria-expanded=true]").all_inner_texts() == ["Projetos"]
    menu.get_by_role("button", name="Administração").click()
    assert menu.locator("a[href='#/settings']").count() == 1
    page.go_back()                                   # fecha o menu e continua na mesma tela
    opened.wait_for(state="detached", timeout=5000)
    assert page.url.endswith("#/apps")

    page.get_by_role("button", name="Menu", exact=True).click()
    menu.get_by_role("button", name="Buscar no painel inteiro").click()
    page.get_by_role("combobox").fill("cofres")
    page.get_by_role("option", name="Cofres de segredos").first.click()
    page.wait_for_selector("h1:has-text('Cofres')")
    assert opened.count() == 0
    page.go_back()                                   # volta para a tela anterior, e não para o menu
    page.wait_for_selector("h1:has-text('Aplicações')")
    page.get_by_role("button", name="Menu", exact=True).click()
    page.keyboard.press("Escape")
    opened.wait_for(state="detached", timeout=5000)
    assert page.errors == []


def test_quick_search_finds_completes_and_opens(page, panel_url):
    """Ctrl+K abre a busca, que completa o nome, segue as setas, respeita formulário aberto e pergunta antes de publicar."""
    app = {"id": 7, "name": "loja-virtual", "kind": "web", "state": "live", "repo_url": "https://github.com/x/loja", "branch": "main", "domain": "", "tags": [], "preview_of": None,
           "running_pipeline": False, "url": "http://127.0.0.1:4000", "published": True, "env": ["SMTP_HOST"]}
    page.route("**/api/search", lambda r: r.fulfill(json={"apps": [app], "deployments": [], "databases": [], "servers": [], "groups": [], "tasks": []}))
    page.route("**/api/search/containers", lambda r: r.fulfill(**as_json([])))
    login(page, panel_url)
    page.goto(panel_url + "/#/audit")
    page.wait_for_selector("h1:has-text('Auditoria')")
    box, on = page.get_by_role("combobox", name="Buscar no painel inteiro"), page.locator(".pal-i.on b")
    page.keyboard.press("Control+k")
    box.wait_for(timeout=5000)
    page.locator(".pal-i", has_text="loja-virtual").first.wait_for()
    page.keyboard.type("loj")
    assert on.inner_text() == "loja-virtual"
    page.keyboard.press("Tab")
    assert box.input_value() == "loja-virtual "
    box.fill("smtp")
    assert on.inner_text() == "SMTP_HOST"
    box.fill("monitoramneto")                       # letra fora de ordem
    assert on.inner_text() == "Monitoramento"
    box.fill("publicar loja")
    assert on.inner_text() == "Publicar loja-virtual"
    page.keyboard.press("Enter")
    page.get_by_role("dialog", name="Publicar loja-virtual agora?").wait_for(timeout=5000)
    page.keyboard.press("Control+k")                # há uma janela aberta: a busca não passa por cima
    assert box.count() == 0
    page.keyboard.press("Escape")
    page.keyboard.press("/")
    box.fill("politica de senhas")
    page.keyboard.press("Enter")
    page.wait_for_selector("[data-block=senhas][open]")
    page.keyboard.press("Control+k")
    page.keyboard.press("ArrowDown")
    assert page.locator(".pal-i").nth(1).get_attribute("aria-selected") == "true"
    page.keyboard.press("Control+k")
    box.wait_for(state="detached")
    assert page.errors == []


def test_both_pipelines_share_the_drawing_and_the_log(page, panel_url):
    """GitHub e Opsteira no topo, com todas as etapas; o log embaixo é o da etapa clicada; a frase explica quem espera quem."""
    now = time.time()

    def stage(name, label, status):
        return {"id": name, "name": name, "label": label, "status": status, "started_at": None if status == "pending" else now - 20, "finished_at": now if status == "success" else None, "log": f"log de {label}"}

    def job(i, name, col, status, needs=(), steps=()):
        return {"id": i, "name": name, "group": "", "col": col, "status": status, "needs": list(needs), "steps": list(steps), "started_at": now - 60 if i else None,
                "finished_at": now if status == "success" else None, "duration_s": 60 if status == "success" else None, "url": "", "allow_failure": False}
    app = {"id": 1, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "repo_url": "https://github.com/acme/loja", "state": "running", "require_ci": True, "current_deployment_id": None,
           "replicas_state": [], "tags": [], "domains": [], "awaiting_approval": [], "custom_stages": [], "compose_services": []}
    dep = {"id": 9, "app_id": 1, "status": "running", "trigger": "manual", "commit_sha": "a" * 40, "commit_msg": "Muda o frete", "started_at": now - 30, "finished_at": None, "rollout": [],
           "stages": [stage("source", "Código", "success"), stage("build", "Build", "success"), stage("ci", "CI (GitHub/GitLab)", "running"), stage("deploy", "Deploy", "pending")]}
    run = {"id": "7", "name": "CI", "status": "running", "event": "push", "sha": "aaaaaaa", "url": "", "duration_s": None}
    detail = {"columns": ["Etapa 1", "Etapa 2", "Etapa 3"], "order_known": True,
              "jobs": [job("1", "Lint", 0, "success"), job("2", "Testes", 1, "running", ["Lint"], [{"n": 1, "name": "Instalar", "status": "success"}]), job("", "Imagem", 2, "pending", ["Testes"])]}
    page.route("**/api/apps/1", lambda r: r.fulfill(json=app))
    page.route("**/api/deployments/9", lambda r: r.fulfill(json=dep))
    page.route("**/api/deployments/9/history", lambda r: r.fulfill(json={"total": 0}))
    page.route("**/api/apps/1/ci?sha=*", lambda r: r.fulfill(json={"available": True, "provider": "github", "repo": "acme/loja", "branch": "main", "runs": [run, {**run, "id": "6", "status": "failed"}], "running": 1}))
    page.route("**/api/apps/1/ci/7", lambda r: r.fulfill(json=detail))
    page.route("**/api/apps/1/ci-log/1", lambda r: r.fulfill(json={"available": True, "log": "lint sem erros", "truncated": False, "reason": ""}))
    login(page, panel_url)
    page.goto(panel_url + "/#/apps/1/pipelines/9")
    git, ops = page.get_by_role("region", name="Pipeline do repositório"), page.get_by_role("region", name="Pipeline da Opsteira")
    git.locator(".node").first.wait_for(timeout=5000)
    assert git.locator(".col .nm").all_inner_texts() == ["Lint", "Testes", "Imagem"] and ops.locator(".node").count() == 4
    assert git.bounding_box()["y"] < ops.bounding_box()["y"] < page.locator("pre.log").bounding_box()["y"]
    assert "A publicação está esperando o GitHub Actions terminar: Testes." in page.locator(".pl-rel").inner_text()
    log = page.locator("pre.log")
    assert log.inner_text() == "log de CI (GitHub/GitLab)"
    git.get_by_role("button", name="Lint").click()
    log.filter(has_text="lint sem erros").wait_for(timeout=5000)
    assert page.locator(".node.sel").count() == 1
    git.get_by_role("button", name="Testes").click()
    tone = "e => getComputedStyle(e).backgroundColor"
    assert git.evaluate(tone) != ops.evaluate(tone) and page.locator(".card", has=log).evaluate(tone) == git.evaluate(tone)       # cada pipeline com a sua cor; o log repete a da etapa
    assert "termina" in log.inner_text() and page.get_by_role("list", name="Passos").inner_text().startswith("Instalar")
    git.get_by_role("button", name="Imagem").click()
    assert log.inner_text() == "Ainda não começou. Espera: Testes."
    detail["jobs"][1].update(status="success", finished_at=now)
    detail["jobs"][2].update(id="3", status="running", started_at=now)
    page.locator(".pl-rel", has_text="terminar: Imagem").wait_for(timeout=9000)      # acompanha sozinha
    assert page.locator(".node.sel .nm").inner_text() == "Imagem"
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    if os.environ.get("SHOT"):
        page.screenshot(path=os.environ["SHOT"] + "-m.png", full_page=True)
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.screenshot(path=os.environ["SHOT"] + "-d.png", full_page=True)
    ops.get_by_role("button", name="Build").click()
    assert log.inner_text() == "log de Build" and page.errors == []


def test_default_pipeline_reaches_the_apps_that_follow_it(page, panel_url):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "segue-padrao", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    page.goto(panel_url + "/#/pipeline")
    step = page.locator(".flow [data-stage=backup]")
    assert "desligada" in step.inner_text() and "pendente" not in page.locator(".flow").inner_text()      # nada está rodando aqui
    page.get_by_text("Backup antes de publicar").click()
    assert "ligada" in step.inner_text() and "desligada" not in step.inner_text()
    page.get_by_role("button", name="Salvar padrão").click()
    dialog = page.locator("[role=dialog]")
    dialog.wait_for(timeout=5000)
    assert "segue-padrao" in dialog.inner_text() and "de desligado para ligado" in dialog.inner_text()
    dialog.get_by_role("button", name="Salvar padrão").click()
    page.wait_for_selector("text=Muda em 1 aplicação", timeout=5000)
    # na aplicação: mexer solta só aquele ajuste, e dá para voltar
    page.goto(f"{panel_url}/#/apps/{aid}/flow")
    page.wait_for_selector("text=Todos os ajustes desta página seguem o padrão", timeout=5000)
    page.get_by_text("Backup antes de publicar").click()
    back = page.get_by_role("button", name="Seguir o padrão em Backup antes de publicar")
    back.wait_for(timeout=5000)
    page.get_by_role("button", name="Salvar pipeline").click()
    page.wait_for_selector("text=11 de 12 ajustes seguem o padrão", timeout=5000)
    page.goto(panel_url + "/#/pipeline/aplicacoes")
    page.wait_for_selector(".badge:has-text('segue em parte')", timeout=5000)
    page.goto(f"{panel_url}/#/apps/{aid}/flow")
    page.get_by_role("button", name="Seguir o padrão em Backup antes de publicar").click()
    page.get_by_role("button", name="Salvar pipeline").click()
    page.wait_for_selector("text=Pipeline salva", timeout=5000)
    assert page.evaluate(API, ["GET", f"/api/apps/{aid}", None])["backup_before_deploy"] == 1
    assert page.errors == []


def test_playbook_is_written_in_the_code_editor(page, panel_url):
    """Escrever um playbook: erro na linha, sugestão, salvar com Ctrl+S; e sem o editor o campo comum faz o mesmo."""
    login(page, panel_url)
    page.goto(panel_url + "/#/ansible/repositorios")
    page.get_by_role("button", name="Escrever playbook").click()
    code = page.locator(".cm-content")
    code.wait_for(timeout=5000)
    assert "hosts: all" in code.inner_text()
    code.fill("- hosts: all\n  vars:\n    pasta: {{ base }}\n")
    page.get_by_role("button", name="Linha 3").wait_for(timeout=5000)
    assert page.locator(".cm-lint-marker-error").count() == 1
    code.fill("- name: Ver se responde\n  hosts: all\n  tasks:\n    - ")
    page.keyboard.press("Control+End")
    page.keyboard.type("deb")
    page.locator(".cm-tooltip-autocomplete li", has_text="ansible.builtin.debug").click()
    page.get_by_placeholder("preparar-servidores.yml").fill("responde.yml")
    code.click()
    page.keyboard.press("Control+s")
    page.wait_for_selector("text=Playbook salvo", timeout=5000)
    page.wait_for_url("**/responde.yml", timeout=5000)
    page.locator(".code-files a.on", has_text="responde.yml").wait_for(timeout=5000)      # o endereço muda um instante antes da lista
    assert page.locator(".cm-content").inner_text().rstrip().endswith("ansible.builtin.debug:")
    page.route("**/vendor/editor.js", lambda r: r.abort())
    page.reload()
    plain = page.locator("textarea.code")
    plain.wait_for(timeout=5000)
    plain.fill("- hosts: all\n\ttasks: []\n")
    page.get_by_role("button", name="Linha 2").click()
    assert plain.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)") == "\ttasks: []"
    plain.fill("- hosts: all\n  tasks: []\n")
    page.get_by_role("button", name="Salvar", exact=True).click()
    page.wait_for_selector("text=Playbook salvo", timeout=5000)
    assert [e for e in page.errors if "ERR_FAILED" not in e] == []


def test_ready_test_is_created_edited_and_removed(page, panel_url):
    """Aba Testes: escolher um pronto, preencher, salvar, ver na lista, desligar e remover."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-testes", "repo_url": "https://github.com/acme/testes.git"}])["id"]
    try:
        page.goto(f"{panel_url}/#/apps/{aid}/tests")
        page.get_by_text("Nenhum teste cadastrado ainda").wait_for(timeout=5000)
        page.get_by_role("link", name="Novo teste").click()
        page.get_by_role("button", name="Páginas abrem").click()
        page.get_by_label("Nome", exact=True).fill("Início e login")
        page.get_by_label("Endereço da página").fill("/")
        page.get_by_role("button", name="Outra página").click()
        page.get_by_label("Endereço da página").nth(1).fill("/login")
        page.get_by_label("Texto esperado").nth(1).fill("Entrar")
        page.get_by_label("Nas publicações").select_option("after")
        page.get_by_text("Voltar a versão anterior se falhar").wait_for()
        page.get_by_role("button", name="Salvar", exact=True).click()
        page.get_by_text("Páginas abrem: /, /login").wait_for(timeout=5000)
        assert "Depois de publicar" in page.locator("#main table").inner_text()
        page.get_by_label("Mais ações de Início e login").click()
        page.get_by_role("button", name="Desligar").click()
        page.get_by_text("desligado", exact=True).wait_for(timeout=5000)
        page.get_by_label("Mais ações de Início e login").click()
        page.get_by_role("link", name="Editar").click()
        page.get_by_text("Mudar o teste").wait_for(timeout=5000)
        assert page.get_by_label("Texto esperado").nth(1).input_value() == "Entrar" and page.get_by_label("Nas publicações").input_value() == "after"
        page.get_by_role("button", name="Remover", exact=True).click()
        page.locator(".modal").get_by_role("button", name="Remover").click()
        page.get_by_text("Nenhum teste cadastrado ainda").wait_for(timeout=5000)
        assert [e for e in page.errors if "502" not in e] == []          # 502: o repositório inventado, na procura de testes
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}"])


def test_version_waits_for_the_publishing_hours(page, panel_url):
    """Horário para publicar: definir na aplicação, escolher a fila ao publicar fora dele e tirar da fila."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-horario", "repo_url": "https://github.com/acme/horario.git"}])["id"]
    window = {"text": "seg-sex 08:00-18:00", "open": False, "can_skip": True, "waiting": None, "now": "sex 25/12 às 20:40", "opens": "seg 28/12 às 08:00"}
    sent = []

    def deploy_route(route):
        body = route.request.post_data_json or {}
        sent.append(body)
        if not body.get("queue"):
            return route.fulfill(status=409, **as_json({"error": "fora do horário de publicar", "window": window}))
        window["waiting"] = {"trigger": "manual", "actor": "admin", "sha": "", "msg": "", "created_at": 1}
        route.fulfill(**as_json({"queued": True, "opens_at": 1}))

    def app_route(route):
        r = route.fetch()
        route.fulfill(**as_json({**r.json(), "publish_window": window}))
    try:
        page.goto(f"{panel_url}/#/apps/{aid}/flow")
        page.get_by_label("Horário para publicar", exact=True).select_option("set")
        page.get_by_label("Sáb").check()
        page.get_by_label("Às", exact=True).fill("17:30")
        page.get_by_text("No relógio da Opsteira são").wait_for(timeout=5000)
        page.get_by_role("button", name="Salvar pipeline").click()
        page.get_by_text("Pipeline salva").wait_for(timeout=5000)
        assert page.evaluate(API, ["GET", f"/api/apps/{aid}"])["deploy_window"] == "seg-sab 08:00-17:30"
        page.route(f"**/api/apps/{aid}/deploy", deploy_route)
        page.route(f"**/api/apps/{aid}", app_route)
        page.goto(f"{panel_url}/#/apps/{aid}")
        page.get_by_text("Ainda não foi publicada").wait_for(timeout=5000)
        page.locator("header").get_by_role("button", name="Publicar").click()
        dialog = page.locator(".modal")
        dialog.get_by_text("Sai seg 28/12 às 08:00").wait_for(timeout=5000)
        assert "segunda a sexta, das 08:00 às 18:00" in dialog.inner_text()
        dialog.get_by_role("button", name="Continuar").click()
        page.get_by_text("Uma versão espera na fila").wait_for(timeout=5000)
        assert [b.get("queue") for b in sent] == [None, True]
        page.route(f"**/api/apps/{aid}/queue", lambda r: (window.update(waiting=None), r.fulfill(**as_json({"ok": True})))[-1])
        page.get_by_role("button", name="Tirar da fila").click()
        page.get_by_text("Uma versão espera na fila").wait_for(state="detached", timeout=5000)
        assert [e for e in page.errors if "409" not in e] == []
    finally:
        page.unroute_all()
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}"])


def test_addresses_without_a_screen_say_what_happened(page, panel_url):
    """Sem acesso, sem aplicação e sem rota são três respostas diferentes, cada uma com uma saída."""
    user, password = "leitor-ux", "Leitor-Ux-2026-ok"
    add_user(panel_url, user, password, "viewer")
    login(page, panel_url, user, password)
    title = page.locator("#main h1")
    for route, name, way in (("apps/new", "Você não tem acesso", "Ir para o início"), ("users", "Você não tem acesso", "Ir para o início"), ("audit", "Você não tem acesso", "Ir para o início"),
                             ("apps/99999", "Aplicação não encontrada", "Ver Aplicações"), ("nao-existe", "Página não encontrada", "Ir para o início")):
        page.goto(f"{panel_url}/#/{route}")
        page.wait_for_selector(f"#main h1:has-text('{name}')", timeout=5000)
        assert title.count() == 1 and page.get_by_role("link", name=way, exact=True).is_visible()
    assert not [e for e in page.errors if e.startswith("js:")]


def test_menu_opens_only_the_current_group_and_remembers_the_others(page, panel_url):
    page.set_viewport_size({"width": 1280, "height": 720})                   # em tela alta, todos começam abertos
    login(page, panel_url)
    opened = lambda: page.locator("#nav .ng-h[aria-expanded=true]").all_inner_texts()
    page.goto(panel_url + "/#/databases")
    page.wait_for_selector("h1:has-text('Bancos de dados')")
    assert opened() == ["Projetos"]
    page.get_by_role("button", name="Segurança", exact=True).click()
    page.goto(panel_url + "/#/monitoring")
    page.wait_for_selector("h1:has-text('Monitoramento')")
    assert opened() == ["Acompanhamento", "Segurança"]                      # Projetos fechou; Segurança foi aberto pela pessoa


def test_connection_lost_keeps_the_screen(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/monitoring")
    page.wait_for_selector("h1:has-text('Monitoramento')")
    page.context.set_offline(True)
    page.evaluate("dispatchEvent(new Event('online'))")                     # pede a atualização na hora
    page.get_by_text("Sem conexão com o painel").wait_for(timeout=5000)
    assert page.locator("h1").inner_text() == "Monitoramento"
    assert page.get_by_role("button", name="Tentar agora").is_visible()
    page.context.set_offline(False)                                         # a internet voltou: atualiza sem ninguém pedir
    page.locator("#offline").wait_for(state="detached", timeout=5000)


def test_phone_shows_short_rows_and_one_main_action(page, panel_url):
    login(page, panel_url)
    app = page.evaluate(API, ["POST", "/api/apps", {"name": "linha-curta", "repo_url": "https://github.com/acme/linha-curta.git"}])["id"]
    try:
        page.set_viewport_size({"width": 390, "height": 844})
        as_list(page)
        page.goto(panel_url + "/#/apps")
        row = page.locator("tr.brief", has=page.get_by_role("link", name="linha-curta", exact=True))
        row.wait_for(timeout=10000)
        assert not row.locator("td.extra").first.is_visible()
        row.get_by_role("button", name="Detalhes de linha-curta").click()
        assert row.locator("td[data-label=Branch]").is_visible()
        page.goto(f"{panel_url}/#/apps/{app}")
        page.wait_for_selector("h1:has-text('linha-curta')")
        assert page.locator(".bar .acts > .btn:visible").count() == 1 and page.locator(".bar .acts > details").count() == 1
        page.goto(panel_url + "/#/audit")
        page.wait_for_selector("h1:has-text('Auditoria')")
        assert not page.get_by_label("Período").is_visible()
        page.get_by_role("button", name="Filtros").click()
        assert page.get_by_label("Período").is_visible() and page.errors == []
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{app}"])


def test_app_list_by_organization(page, panel_url):
    """A coluna e o filtro só existem quando há aplicação de alguma organização."""
    login(page, panel_url)
    as_list(page)
    ids = [page.evaluate(API, ["POST", "/api/apps", {"name": n, "repo_url": "https://github.com/acme/loja.git"}])["id"] for n in ("nossa-api", "site-da-padaria")]
    org = page.evaluate(API, ["POST", "/api/clients", {"name": "Padaria Alfa"}])["id"]
    try:
        page.goto(panel_url + "/#/apps")
        page.get_by_role("link", name="nossa-api", exact=True).wait_for(timeout=10000)
        assert not page.get_by_role("columnheader", name="Organização").count() and not page.get_by_label("Todas as organizações").count()
        page.evaluate(API, ["PUT", f"/api/clients/{org}", {"apps": [ids[1]]}])
        page.reload()
        page.locator("#main tbody .narrow-only", has_text="Padaria Alfa").wait_for(timeout=10000)      # 1280 px: a organização vai para baixo do nome
        assert not page.get_by_role("columnheader", name="Branch").count()
        page.set_viewport_size({"width": 1600, "height": 900})
        page.locator("#main tbody").get_by_role("link", name="Padaria Alfa").wait_for(timeout=10000)
        pick = page.get_by_label("Todas as organizações")
        pick.select_option("Padaria Alfa")
        page.get_by_role("link", name="nossa-api", exact=True).wait_for(state="detached", timeout=5000)
        pick.select_option(label="Sem organização")
        page.get_by_role("link", name="nossa-api", exact=True).wait_for(timeout=5000)
        assert not page.get_by_role("link", name="site-da-padaria", exact=True).count() and page.errors == []
    finally:
        for i in ids:
            page.evaluate(API, ["DELETE", f"/api/apps/{i}"])
        page.evaluate(API, ["DELETE", f"/api/clients/{org}"])


def test_duplicate_and_filter_by_tag(page, panel_url):
    """Etiquetar pela lista, filtrar por etiqueta e duplicar com outra branch."""
    login(page, panel_url)
    ids = [page.evaluate(API, ["POST", "/api/apps", {"name": n, "repo_url": "https://github.com/acme/loja.git"}])["id"] for n in ("vitrine", "blog-turma")]
    try:
        page.goto(panel_url + "/#/apps")
        page.get_by_label("Mais ações de vitrine", exact=True).click()
        page.get_by_role("button", name="Etiquetas").click()
        page.get_by_label("Nova etiqueta").click()
        page.keyboard.type("Projeto 2027")
        page.keyboard.press("Enter")
        assert page.get_by_role("checkbox", name="Projeto 2027").is_checked()
        page.get_by_role("button", name="Salvar", exact=True).click()
        page.locator("#main .badge", has_text="Projeto 2027").wait_for(timeout=5000)
        page.get_by_label("Todas as etiquetas").select_option("Projeto 2027")
        page.get_by_role("link", name="blog-turma", exact=True).wait_for(state="detached", timeout=5000)
        page.get_by_label("Mais ações de vitrine", exact=True).click()
        page.get_by_role("button", name="Duplicar").click()
        dialog = page.locator(".modal")
        assert dialog.get_by_label("Nome da cópia").input_value() == "vitrine-copia"
        dialog.get_by_text("Usar outro repositório, branch ou pasta").click()
        dialog.get_by_label("Branch").fill("natal")
        dialog.get_by_role("button", name="Duplicar").click()
        page.get_by_role("heading", name="vitrine-copia").wait_for(timeout=5000)
        ids.append(int(page.url.rsplit("/", 1)[1]))
        copy = page.evaluate(API, ["GET", f"/api/apps/{ids[-1]}"])
        assert (copy["branch"], copy["tags"]) == ("natal", ["Projeto 2027"]) and page.errors == []
    finally:
        for i in ids:
            page.evaluate(API, ["DELETE", f"/api/apps/{i}"])


def test_mandatory_rule_locks_the_field_in_the_application(page, panel_url):
    """O cadeado da Pipeline padrão trava o campo em cada aplicação, e destravar devolve a escolha."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-regra", "repo_url": "https://github.com/acme/regra.git"}])["id"]
    try:
        page.goto(panel_url + "/#/pipeline")
        page.get_by_text("Procurar vulnerabilidades na imagem").wait_for(timeout=5000)
        lock = page.get_by_role("button", name="regra de Vulnerabilidade crítica bloqueia")
        assert lock.inner_text() == "Opcional"
        lock.click()
        assert lock.inner_text() == "Sempre desligado" and lock.get_attribute("aria-pressed") == "true"
        page.get_by_text("Vulnerabilidade crítica bloqueia a publicação").click()
        assert lock.inner_text() == "Obrigatório"
        page.get_by_role("button", name="Salvar padrão").click()
        dialog = page.locator("[role=dialog]")
        dialog.get_by_text("com-regra").wait_for(timeout=5000)
        dialog.get_by_role("button", name="Salvar padrão").click()
        page.wait_for_selector("text=Padrão salvo", timeout=5000)
        page.goto(f"{panel_url}/#/apps/{aid}/flow")
        page.get_by_text("Regra obrigatória: igual em todas as aplicações.").wait_for(timeout=5000)       # a Pipeline padrão tem um campo com o mesmo nome
        field = page.get_by_role("checkbox", name="Vulnerabilidade crítica bloqueia")
        assert field.is_checked() and field.is_disabled()
    finally:
        page.evaluate(API, ["PUT", "/api/pipeline-defaults", {"trivy_block": False, "locked": []}])
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])
    assert page.errors == []


def test_default_pipeline_can_be_written_as_code(page, panel_url):
    """Formulário e código mostram a mesma coisa; o erro aponta a linha; a aplicação mostra o que o código dela definiu."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-codigo", "repo_url": "https://github.com/acme/api.git"}])["id"]
    try:
        page.goto(panel_url + "/#/pipeline")
        page.get_by_text("Aprovação de um administrador").click()
        page.get_by_role("button", name="Código", exact=True).click()
        area = page.locator(".cm-content[aria-label='Código da pipeline padrão']")
        page.wait_for_url("**/#/pipeline/codigo", timeout=5000)
        assert "approval = true" in area.inner_text()                          # o que foi mudado no formulário veio junto
        area.fill("# do time\n[deploy]\napproval = sim\n")
        page.get_by_role("button", name="Linha 3").click()
        assert page.locator(".cm-lint-marker-error").count() == 1 and page.locator(".cm-activeLineGutter", has_text="3").count() == 1
        assert page.evaluate("() => getSelection().toString()") == "approval = sim" and area.get_attribute("aria-invalid") == "true"
        page.get_by_role("button", name="Formulário").click()
        page.wait_for_selector("text=Corrija os erros do código", timeout=5000)
        assert area.is_visible() and page.locator("#main .seg .on").inner_text() == "Código"
        area.fill("# do time\n[deploy]\nbackup = true\n")
        page.wait_for_selector(".code-r .badge:has-text('válido')", timeout=5000)
        page.locator("summary", has_text="Inserir exemplo").click()
        page.get_by_role("button", name="Conferir código JavaScript").click()
        page.wait_for_selector("#main .card:has-text('lint'):has-text('Backup')", timeout=5000)          # o desenho acompanha o código
        page.get_by_role("button", name="Salvar padrão").click()
        page.locator("[role=dialog]").get_by_role("button", name="Salvar padrão").click()
        page.wait_for_selector("text=Padrão salvo", timeout=5000)
        assert page.evaluate(API, ["GET", "/api/pipeline-defaults", None])["code"].startswith("# do time")
        page.get_by_role("button", name="Formulário").click()
        page.get_by_role("checkbox", name="Backup antes de publicar").wait_for(state="attached", timeout=5000)
        assert page.get_by_role("checkbox", name="Backup antes de publicar").is_checked()
        # na aplicação: o que o código define aparece travado no campo, e salvar os campos não mexe nele
        page.evaluate(API, ["PUT", f"/api/apps/{aid}/pipeline-code", {"code": '[resources]\nmemory = "300m"\n'}])
        page.goto(f"{panel_url}/#/apps/{aid}/flow")
        page.wait_for_selector("text=Definido no código da pipeline desta aplicação", timeout=5000)
        assert page.locator("input[disabled]").first.input_value() == "300m"
        page.get_by_role("button", name="Salvar pipeline").click()
        page.wait_for_selector("text=Pipeline salva", timeout=5000)
        assert "memory" in page.evaluate(API, ["GET", f"/api/apps/{aid}", None])["pipeline"]["follow"]
        page.get_by_role("button", name="Gerar a partir do formulário").click()
        page.locator("[role=dialog]").get_by_role("button", name="Trocar").click()
        page.wait_for_selector(".code-r .badge:has-text('válido')", timeout=5000)
        assert "segue a Pipeline padrão" in page.locator(".cm-content[aria-label='Código da pipeline']").inner_text()
    finally:
        page.evaluate(API, ["PUT", "/api/pipeline-defaults", {"backup_before_deploy": False, "require_approval": False, "custom_stages": []}])
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])
    assert page.errors == []


def test_version_goes_from_test_to_production(page, panel_url):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "vai-ao-teste", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    # sem ambiente de teste, a aba oferece criar um
    page.goto(f"{panel_url}/#/apps/{aid}/environments")
    page.get_by_role("button", name="Criar e publicar no teste").wait_for(timeout=5000)
    # com uma versão testada esperando, a produção mostra o botão, as conferências e o que muda
    version = {"id": 7, "commit_sha": "a" * 40, "commit_msg": "Filtro novo", "commit_author": "Ana", "finished_at": 1, "tests": "success", "security": "success"}
    card = {"name": "x", "state": "live", "url": "http://127.0.0.1:1", "domain_url": "", "branch": "main", "replicas": 1, "running_pipeline": False, "last_deployment": None, "kind": "web"}
    plan = {"safe": True, "warnings": 0, "done": False, "deployment": 7, "checks": [{"level": "ok", "title": "Testes passaram", "detail": ""}],
            "changes": [{"sha": "a" * 40, "author": "Ana", "subject": "Filtro novo", "at": 1}]}
    page.route(f"**/api/apps/{aid}/environments", lambda r: r.fulfill(**as_json(
        {"app_id": aid, "available": True, "reason": "", "gate": True, "plan": plan, "suggested": {}, "vars": {"only_production": [], "only_test": ["NOVA"]},
         "production": {**card, "id": aid, "current": {**version, "id": 3, "commit_sha": "b" * 40, "commit_msg": "Primeira"}},
         "test": {**card, "id": aid + 1000, "current": version, "domain": "", "memory": "256m", "cpus": "1", "database": ""}})))
    page.route(f"**/api/apps/{aid}/promote-plan", lambda r: r.fulfill(**as_json(plan)))
    sent = []
    page.route(f"**/api/apps/{aid}/promote", lambda r: (sent.append(r.request.post_data_json), r.fulfill(**as_json({"deployment": 1})))[-1])
    page.goto(panel_url + "/#/apps")
    page.goto(f"{panel_url}/#/apps/{aid}/environments")
    page.wait_for_selector(".env >> text=1 mudança esperando", timeout=5000)
    assert "NOVA" in page.locator("#main").inner_text()
    page.get_by_role("button", name="Promover para a produção").click()
    dialog = page.locator("[role=dialog]")
    dialog.wait_for(timeout=5000)
    assert "Testes passaram" in dialog.inner_text() and "Filtro novo" in dialog.inner_text()
    dialog.get_by_role("button", name="Promover para a produção").click()
    page.wait_for_url(f"**/#/apps/{aid}/pipelines/1", timeout=5000)
    assert sent == [{"backup_first": False}]


def test_someone_outside_warns_if_the_panel_goes_down(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/settings/avisos")
    page.get_by_role("button", name="Ligar aviso").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Endereço das visitas").first.fill("http://localhost:3001/api/push/abc")
    dialog.get_by_role("button", name="Testar e ligar").click()
    page.get_by_text("o serviço cai junto").first.wait_for(timeout=5000)
    page.errors.clear()                          # a recusa de propósito aparece no console
    on = {"on": True, "where": "Healthchecks.io", "every": 5, "last": 1, "error": "", "choices": [1, 5, 15]}
    page.route("**/api/heartbeat", lambda r: r.fulfill(**as_json(on if r.request.method == "GET" else {"ok": True})))
    dialog.get_by_role("button", name="Testar e ligar").click()
    page.get_by_text("a cada 5 minutos").wait_for(timeout=5000)
    assert "Healthchecks.io" in page.locator("#main").inner_text() and page.errors == []


def test_usage_warnings_of_one_application(page, panel_url):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "avisada", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    try:
        page.goto(f"{panel_url}/#/apps/{aid}/metrics")
        page.get_by_text("Avisa com memória acima de 90%, CPU acima de 90%, tempo de resposta acima de 1.000 ms").wait_for(timeout=5000)
        page.get_by_role("button", name="Mudar avisos").click()
        drawer = page.locator(".drawer")
        drawer.get_by_label("CPU (%)").fill("0")
        drawer.get_by_label("Tempo de resposta (ms)").fill("400")
        drawer.get_by_role("button", name="Salvar avisos").click()
        page.get_by_text("Avisa com memória acima de 90%, tempo de resposta acima de 400 ms").wait_for(timeout=5000)
        assert page.evaluate(API, ["GET", f"/api/apps/{aid}/usage", None])["alerts"]["own"] == {"cpu": 0, "ms": 400}
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])
    assert page.errors == []


def test_application_opens_on_the_summary(page, panel_url):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "resumida", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    tabs = page.get_by_role("navigation", name="Seções da aplicação")
    try:
        page.goto(f"{panel_url}/#/apps/{aid}")
        page.wait_for_selector("text=Ainda não foi publicada", timeout=5000)
        assert tabs.get_by_role("link").all_inner_texts() == ["Resumo", "Publicações", "Versões", "Testes", "Logs", "Métricas", "Variáveis e bancos", "Ambientes", "Configurar"]
        one = {"id": 5, "status": "success", "current": True, "commit_msg": "Primeira versão", "commit_author": "Ana", "started_at": 1, "finished_at": 2}
        page.route(f"**/api/apps/{aid}/summary", lambda r: r.fulfill(**as_json(
            {"deployments": [one], "health": {"state": "bad", "why": ""}, "problem": {"cause": "faltou a variável DATABASE_URL"}, "last_ok_ts": None, "uptime_24h": 98.5,
             "series": [], "databases": [{"id": 3, "name": "loja-db", "engine": "postgres", "last_backup": None}], "volumes": 0})))
        page.reload()
        page.wait_for_selector(".deps >> text=Primeira versão", timeout=5000)
        text = page.locator("#main").inner_text()
        assert "98,5%" in text and "loja-db" in text and "sem backup" in text
        # os endereços de antes continuam valendo, agora dentro da seção certa
        for old, section, inside in (("commits", "Versões", "Commits"), ("dbs", "Variáveis e bancos", "Bancos"), ("previews", "Ambientes", "Prévias de Pull Request")):
            page.goto(f"{panel_url}/#/apps/{aid}/{old}")
            page.locator(f"nav[aria-label='{section}'] a[aria-current=page]", has_text=inside).wait_for(timeout=5000)
            assert tabs.locator("a.on").inner_text() == section
        page.goto(f"{panel_url}/#/apps/{aid}/nao-existe")
        page.wait_for_selector(".deps", timeout=5000)
        assert page.errors == []
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])


def test_one_search_looks_into_every_log(page, panel_url):
    login(page, panel_url)
    asked = []
    place = {"kind": "app", "id": 1, "name": "loja", "container": "tb-loja", "part": ""}
    line = {**place, "at": 1766700000.5, "text": "Conexão recusada no pedido 42"}
    page.route("**/api/logs/search?*", lambda r: (asked.append(r.request.url), r.fulfill(**as_json(
        {"lines": [line], "total": 1, "places": [{**place, "total": 1}], "searched": 3, "problems": [{"name": "fila", "why": "o container não existe agora"}], "seconds": 0.2, "since": 0})))[-1])
    page.route("**/api/logs/around?*", lambda r: r.fulfill(**as_json({"name": "loja", "container": "tb-loja", "lines": [{"at": 1766699999, "text": "abrindo conexão"}, {"at": line["at"], "text": line["text"]}]})))
    page.goto(panel_url + "/#/monitoring/logs")
    page.get_by_role("button", name="Ver os erros da última hora").click()
    page.wait_for_selector("text=1 linha encontrada em 3 lugares", timeout=5000)
    assert "errors=1" in asked[0]
    page.get_by_role("checkbox", name="Só linhas de erro").uncheck()
    page.get_by_label("O que procurar nos logs").fill("conexao 42")
    page.keyboard.press("Enter")
    page.wait_for_selector("td mark", timeout=5000)
    assert page.locator("td mark").all_inner_texts() == ["Conexão", "42"]
    assert "q=conexao+42" in asked[1] and "errors" not in asked[1]
    assert "fila: o container não existe agora" in page.locator("#main").inner_text()
    page.get_by_role("button", name="Em volta").click()
    page.wait_for_selector("[role=dialog] .here >> text=Conexão recusada", timeout=5000)
    page.keyboard.press("Escape")
    # abrir a aplicação e voltar não joga a busca fora
    page.goto(panel_url + "/#/apps")
    page.goto(panel_url + "/#/monitoring/logs")
    page.wait_for_selector("td mark", timeout=5000)


def test_app_can_be_deleted_from_the_list(page, panel_url):
    """Excluir fica por último no menu do cartão e só vale depois de digitar o nome; cancelar não apaga nada."""
    app = {"id": 7, "name": "loja", "state": "new", "kind": "web", "current": None, "sample": None, "awaiting_approval": [], "running_pipeline": False,
           "recent": [], "tags": [], "last_deployment": None, "repo_url": "https://github.com/exemplo/loja", "branch": "main", "domain": "", "face": {"name": "", "logo": ""}}
    apps, deleted = [app], []

    def one(route):
        if route.request.method != "DELETE":
            return route.continue_()
        deleted.append(route.request.url)
        apps.clear()
        route.fulfill(json={"ok": True})
    page.route("**/api/apps", lambda r: r.fulfill(**as_json(apps)))
    page.route("**/api/apps/7", one)
    login(page, panel_url)
    page.goto(panel_url + "/#/apps")
    row = page.locator("#main .tile", has=page.get_by_label("Mais ações de loja"))    # a Visão geral, que abre antes, tem uma tabela de aplicações
    last = row.locator(".menu-list > *").last

    def ask():
        row.locator("summary").click()
        assert last.inner_text().strip() == "Excluir aplicação"
        last.click()
        page.get_by_role("dialog").wait_for(timeout=5000)
        return page.get_by_role("dialog")
    box = ask()
    assert "bancos de dados" in box.inner_text() and box.get_by_role("button", name="Excluir").is_disabled()
    box.get_by_role("button", name="Cancelar").click()
    assert not deleted
    box = ask()
    box.get_by_role("textbox").click()
    page.keyboard.type("loja")          # tecla por tecla: fill() não passa pelo teclado
    box.get_by_role("button", name="Excluir").click()
    page.wait_for_selector("text=Nenhuma aplicação cadastrada")
    assert len(deleted) == 1 and page.errors == []


def test_storage_has_its_own_page_and_says_what_will_happen_to_the_folder(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/catalog/storage")                # endereço antigo leva ao novo
    page.wait_for_selector("h1:has-text('Armazenamento')", timeout=10000)
    assert page.url.endswith("#/storage")
    page.get_by_role("button", name="Novo local").first.click()
    folder = page.locator(".drawer input.mono")
    folder.fill("/srv/pasta-que-nao-existe")
    page.wait_for_selector(".drawer >> text=a Opsteira vai criá-la", timeout=5000)
    folder.fill("/etc/opsteira")
    page.wait_for_selector(".drawer >> text=/etc é pasta do sistema", timeout=5000)
    assert page.errors == []


def test_organization_follows_the_tests_without_changing_them(page, panel_url):
    """Quem é de uma organização vê os resultados e os casos; cadastrar, rodar e o comando do teste ficam com a equipe."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "loja-da-turma", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    org = page.evaluate(API, ["POST", "/api/clients", {"name": "Turma B", "apps": [aid]}])["id"]
    page.evaluate(API, ["PUT", f"/api/clients/{org}", {"apps": [aid]}])
    page.evaluate(API, ["POST", "/api/users", {"username": "ana.turma", "password": ADMIN_PW, "role": "dev", "client_id": org}])
    page.evaluate(API, ["POST", f"/api/apps/{aid}/tests", {"name": "Unidade", "source": "app", "image": "node:22-alpine", "command": "npm run segredo", "moment": "before"}])
    try:
        other = page.context.browser.new_context()
        ana, errors = other.new_page(), []
        ana.on("pageerror", lambda e: errors.append(str(e)))
        login(ana, panel_url, "ana.turma")
        ana.goto(f"{panel_url}/#/apps/{aid}/tests")
        ana.locator("#main tbody").get_by_text("Unidade", exact=True).wait_for(timeout=10000)
        assert ana.get_by_text("O primeiro resultado aparece quando os testes rodarem").is_visible() and not ana.get_by_text("npm run segredo").count()
        assert not ana.get_by_role("link", name="Novo teste").count() and not ana.get_by_role("button", name="Rodar").count()

        run = {"id": 7, "status": "failed", "place": "", "deployment_id": None, "sha": "a" * 40, "trigger": "schedule", "actor": "", "started_at": 1e9, "finished_at": 1e9 + 4, "seconds": 4, "total": 2, "failed": 1, "skipped": 0, "note": ""}
        test = {**ana.evaluate(API, ["GET", f"/api/apps/{aid}/tests"])["tests"][0], "last": run, "history": [run]}
        cases = [{"name": "soma o carrinho", "status": "passed", "ms": 12, "message": ""}, {"name": "aplica o cupom", "status": "failed", "ms": 30, "message": "esperava 90"}]
        ana.route(f"**/api/apps/{aid}/tests", lambda r: r.fulfill(**as_json({"tests": [test], "pipeline_tests": True})))
        ana.route(f"**/api/apps/{aid}/test-runs/7", lambda r: r.fulfill(**as_json({**run, "name": "Unidade", "test_id": test["id"], "cases": cases, "log": None})))
        ana.reload()
        ana.locator("#main tbody").get_by_role("link", name="falhou").click()
        ana.get_by_text("esperava 90").wait_for(timeout=10000)
        assert ana.get_by_text("O log do teste aparece para quem").is_visible() and not ana.get_by_role("button", name="Rodar de novo").count()
        assert not ana.get_by_role("link", name="Editar").count() and errors == []
        other.close()
    finally:
        page.evaluate(API, ["PATCH", "/api/users/ana.turma", {"client_id": None, "disabled": True}])
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}"])
        page.evaluate(API, ["DELETE", f"/api/clients/{org}"])


def test_project_with_two_parts_is_published_from_one_screen(page, panel_url):
    """Escolher o repositório da conta, ver frontend e backend já ligados um ao outro e publicar tudo."""
    sent = []

    def part(path, port, env, **over):
        return {"path": path, "name": "Node.js", "kind": "web", "compose": False, "dockerfile": False, "stack": {"id": "node", "name": "Node.js", "reason": "package.json"}, "container_port": port, "port_found": True,
                "health_path": "/", "test": None, "env": env, "tests": [], "migration": None, **over}
    front = part("front", 8080, [{"key": "VITE_API_URL", "value": "", "secret": True, "database": "", "uses": "back"}])
    back = part("back", 4000, [{"key": "DATABASE_URL", "value": "", "secret": True, "database": "postgres", "uses": ""}])
    read = {"repo_url": "https://github.com/ana/loja", "branch": "main", "branches": ["main"], "name": "loja", "context_dir": ".", "found": False, "has_config": False, "why_not": None, "parts": [back, front],
            "folders": [{"path": "back", "name": "Node.js"}, {"path": "front", "name": "Node.js"}], "tests": [], "migration": None, "env": []}
    repos = [{"provider": "GitHub", "name": f"ana/{n}", "url": f"https://github.com/ana/{n}", "private": True, "branch": "main", "updated_at": "2026", "app": None} for n in ("loja", *(f"r{i}" for i in range(12)))]
    page.route("**/api/git/repos", lambda r: r.fulfill(json={"allowed": True, "connected": ["GitHub"], "repos": repos, "problems": []}))
    page.route("**/api/repo/inspect", lambda r: r.fulfill(json=read))
    page.route("**/api/projects", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={"apps": [{"id": 1, "name": "loja-back"}, {"id": 2, "name": "loja-front"}], "databases": [], "notes": [], "deployment": 1}))[1])
    apps = [{"id": 1, "name": "loja-back", "kind": "web", "context_dir": "back", "url": "http://127.0.0.1:1", "last_deployment": {"id": 1, "status": "running"}},
            {"id": 2, "name": "loja-front", "kind": "web", "context_dir": "front", "url": "http://127.0.0.1:2", "last_deployment": None}]
    login(page, panel_url)
    page.goto(panel_url + "/#/start/repo")
    page.get_by_label("Buscar repositório").fill("loja")
    page.get_by_role("button", name="ana/loja").click()
    page.wait_for_selector("text=Achei 2 projetos")
    assert not page.get_by_text("O repositório é privado").is_visible()                      # a conta conectada já baixa este
    page.get_by_label("Publicar back").uncheck()
    page.get_by_role("button", name="Publicar 1 parte").click()
    page.wait_for_selector("text=VITE_API_URL usa o endereço de uma parte desmarcada")
    page.get_by_label("Publicar back").check()
    page.route("**/api/apps", lambda r: r.fulfill(json=apps))
    page.get_by_role("button", name="Publicar tudo").click()
    page.wait_for_selector("text=esperando a vez")
    assert sent[0]["tag"] == "loja" and [p["env"][0] for p in sent[0]["parts"]] == [{"key": "DATABASE_URL", "database": "postgres"}, {"key": "VITE_API_URL", "uses": "loja-back"}]
    assert page.errors == []


def test_failed_publication_offers_the_ready_fix_and_the_ai(page, panel_url):
    calls = []
    app = {"id": 9, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "context_dir": ".", "container_port": 3000, "health_path": "/", "has_git_token": False, "auto_deploy": 1, "repo_url": "https://github.com/a/b",
           "url": "http://127.0.0.1:13999", "current": None, "last_deployment": {"id": 5, "status": "failed"},
           "state": "running", "require_ci": False, "current_deployment_id": None, "replicas_state": [], "tags": [], "domains": [], "awaiting_approval": [], "custom_stages": [], "compose_services": []}
    dep = {"id": 5, "app_id": 9, "status": "failed", "approval": "", "note": "", "trigger": "manual", "commit_sha": "", "commit_msg": "x", "rollout": [], "started_at": 1, "finished_at": 9, "stages": [{"name": "candidate", "label": "Candidato", "status": "failed", "started_at": 3, "finished_at": 9}],
           "diagnosis": {"matched": "wrong_port", "cause": "A porta está errada.", "fix": ["Troque a porta."]}, "ai_fix": True,
           "fix": {"field": "container_port", "label": "Porta do container", "before": 3000, "after": 4000, "why": "É a porta em que o projeto escuta."}}
    change = {"id": 3, "kind": "ai", "deployment_id": 5, "status": "open", "number": 1, "url": "https://github.com/a/b/pull/1", "title": "Corrigir a porta", "created_by": "admin", "created_at": 1, "finished_at": 2, "detail": {"note": "Porta fixa."}}
    page.route("**/api/apps/9", lambda r: r.fulfill(json=app))
    page.route("**/api/deployments/5", lambda r: r.fulfill(json=dep))
    page.route("**/api/apps/9/changes", lambda r: r.fulfill(json={"supported": True, "provider": "github", "auto": False, "changes": [change] if calls else []}))
    page.route("**/api/deployments/5/*fix", lambda r: (calls.append(r.request.url.rsplit("/", 1)[1]), r.fulfill(json={"id": 3, "deployment": 6}))[1])
    login(page, panel_url)
    page.goto(panel_url + "/#/start/app/9")
    page.wait_for_selector("text=Correção pronta: Porta do container, de 3000 para 4000")
    page.get_by_role("button", name="Pedir a correção à IA").click()
    page.wait_for_selector("text=Corrigir a porta", timeout=8000)
    assert page.get_by_role("link", name="Abrir o pull request").get_attribute("href") == change["url"]
    page.get_by_role("button", name="Corrigir e publicar de novo").click()
    page.wait_for_function("() => true")
    assert calls[0] == "ai-fix" and page.errors == []
    # a página da pipeline oferece a mesma correção
    page.route("**/api/deployments/5/history", lambda r: r.fulfill(json={"total": 0}))
    page.goto(panel_url + "/#/apps/9/pipelines/5")
    page.get_by_role("region", name="Pipeline da Opsteira").wait_for()          # já é a página da pipeline, não a do guia
    page.wait_for_selector("text=Correção pronta: Porta do container, de 3000 para 4000")
    # a causa e o conserto vêm antes do desenho das etapas, e o único botão azul é o que ajuda a consertar
    cause, chain = page.get_by_text("Causa provável", exact=True), page.get_by_role("region", name="Pipeline da Opsteira")
    assert cause.bounding_box()["y"] < chain.bounding_box()["y"]
    assert page.locator("#main .btn.pri:visible").all_inner_texts() == ["Corrigir e publicar de novo"]


def test_new_application_starts_with_the_guide(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/apps")
    page.locator("#main a.btn[href='#/start']").first.click()
    page.get_by_text("De onde vem o seu projeto?").wait_for(timeout=5000)
    page.get_by_text("Preencher tudo à mão").click()
    page.wait_for_url("**/#/apps/new", timeout=5000)
    assert page.errors == []


def test_the_logo_glows_only_on_the_dark_entrance(page, panel_url):
    page.goto(panel_url)
    logo = page.locator(".brand.hero.neon img.mark")
    logo.wait_for(timeout=5000)
    glow = lambda: logo.evaluate("e => getComputedStyle(e).filter")
    assert "0.6" in glow()
    page.evaluate("document.documentElement.dataset.theme = 'light'")
    assert "0.6" not in glow()
    login(page, panel_url)
    assert page.locator(".neon").count() == 0


def test_admin_registers_a_language_on_the_screen(page, panel_url):
    login(page, panel_url)
    page.goto(panel_url + "/#/pipeline/linguagens")
    page.get_by_role("button", name="Cadastrar uma linguagem").click()
    page.locator(".drawer").get_by_role("button", name="Dart").click()
    page.locator(".drawer").get_by_role("button", name="Salvar").click()
    page.wait_for_selector("text=Linguagem salva")
    page.get_by_role("button", name="Editar", exact=True).wait_for()
    row = page.evaluate(API, ["GET", "/api/languages", None])["recipes"][0]
    assert row["name"] == "Dart" and row["files"] == ["pubspec.yaml"] and "dart compile exe" in row["dockerfile"]
    page.evaluate(API, ["DELETE", "/api/languages/" + row["id"], None])
    assert page.errors == []


def test_ci_panel_says_why_it_did_not_open_and_ignores_the_waiting_time(page, panel_url):
    app = {"id": 9, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "context_dir": ".", "container_port": 3000, "health_path": "/", "has_git_token": False, "auto_deploy": 1,
           "repo_url": "https://gitlab.com/a/b", "url": "http://127.0.0.1:13999", "current": None, "last_deployment": {"id": 5, "status": "success"},
           "state": "running", "require_ci": False, "current_deployment_id": None, "replicas_state": [], "tags": [], "domains": [], "awaiting_approval": [], "custom_stages": [], "compose_services": []}
    dep = {"id": 5, "app_id": 9, "status": "success", "approval": "", "note": "", "trigger": "manual", "commit_sha": "a" * 40, "commit_msg": "x", "rollout": [], "started_at": 1, "finished_at": 9,
           "stages": [{"name": "deploy", "label": "Deploy", "status": "success", "started_at": 3, "finished_at": 9}]}
    ci = {"available": False, "provider": "gitlab", "runs": [], "reason": "O GitLab recusou o token: ele venceu, foi apagado ou está incompleto. Troque o token em Integrações, GitHub e GitLab."}
    page.route("**/api/apps/9", lambda r: r.fulfill(json=app))
    page.route("**/api/deployments/5", lambda r: r.fulfill(json=dep))
    page.route("**/api/deployments/5/history", lambda r: r.fulfill(json={"total": 0}))
    page.route("**/api/apps/9/ci?sha=*", lambda r: r.fulfill(json=ci))
    page.route("**/api/apps/9/ci/7", lambda r: r.fulfill(json={"columns": ["test"], "order_known": True, "duration_s": 189, "jobs": [
        {"id": "1", "name": "test_job", "group": "test", "col": 0, "status": "success", "needs": [], "steps": [], "duration_s": 189, "started_at": 1, "finished_at": 190, "url": "", "allow_failure": False}]}))
    login(page, panel_url)
    page.goto(panel_url + "/#/apps/9/pipelines/5")
    box = page.get_by_role("region", name="Pipeline do repositório")
    box.get_by_text("O GitLab recusou o token").wait_for(timeout=8000)
    assert box.get_by_role("heading", name="GitLab CI").count() == 1
    assert box.get_by_role("link", name="Integrações, GitHub e GitLab").get_attribute("href") == "#/integrations/codigo"
    ci.update(available=True, reason="", repo="a/b", branch="main", running=0, runs=[{"id": "7", "name": "pipeline #97", "status": "success", "event": "push", "sha": "aaaaaaa", "url": "", "duration_s": None}])
    page.reload()
    box.locator(".pl-run").get_by_text("3 min 9 s").first.wait_for(timeout=8000)
    assert page.errors == []


def test_pipeline_says_when_the_image_did_not_reach_the_registry(page, panel_url):
    """A etapa Registry só avisa, e a publicação termina com sucesso: a página precisa dizer que a imagem ficou só no servidor."""
    now = time.time()

    def stage(name, label, status):
        return {"id": name, "name": name, "label": label, "status": status, "started_at": now - 20, "finished_at": now, "log": f"log de {label}"}
    app = {"id": 1, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "repo_url": "", "state": "running", "require_ci": False, "current_deployment_id": 9,
           "replicas_state": [], "tags": [], "domains": [], "awaiting_approval": [], "custom_stages": [], "compose_services": []}
    registry = stage("publish", "Registry", "warning")
    dep = {"id": 9, "app_id": 1, "status": "success", "trigger": "manual", "commit_sha": "", "commit_msg": "Muda o frete", "started_at": now - 30, "finished_at": now, "rollout": [],
           "stages": [stage("source", "Código", "success"), stage("build", "Build", "success"), registry, stage("deploy", "Deploy", "success")]}
    page.route("**/api/apps/1", lambda r: r.fulfill(json=app))
    page.route("**/api/deployments/9", lambda r: r.fulfill(json=dep))
    page.route("**/api/deployments/9/history", lambda r: r.fulfill(json={"total": 0}))
    ops, told = page.get_by_role("region", name="Pipeline da Opsteira"), page.get_by_role("note").filter(has_text="A imagem não foi para o registry")
    fix = told.get_by_role("link", name="Conferir o login do registry")

    def reopen():
        page.reload()
        ops.locator(".node").first.wait_for(timeout=5000)
    login(page, panel_url)
    page.goto(panel_url + "/#/apps/1/pipelines/9")
    ops.locator(".node").first.wait_for(timeout=5000)
    assert told.count() == 1 and fix.count() == 1
    ops.get_by_role("button", name="Registry").click()
    assert page.locator("pre.log").inner_text() == "log de Registry"
    if os.environ.get("SHOT"):
        page.screenshot(path=os.environ["SHOT"] + "-registry.png")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    fix.click()
    page.wait_for_url("**/#/integrations/registries")
    page.goto(panel_url + "/#/apps/1/pipelines/9")
    registry["status"] = "success"
    reopen()
    assert told.count() == 0
    dep["stages"].remove(registry)      # registry desligado: não há etapa nem aviso
    reopen()
    assert told.count() == 0 and page.errors == []


def test_registry_warning_sends_only_the_admin_to_the_login(page, panel_url):
    add_user(panel_url, "leitor-registry", "Leitor-Teste-1234", "viewer")
    app = {"id": 1, "name": "loja", "slug": "loja", "kind": "web", "branch": "main", "repo_url": "", "state": "running", "require_ci": False, "current_deployment_id": 9,
           "replicas_state": [], "tags": [], "domains": [], "awaiting_approval": [], "custom_stages": [], "compose_services": []}
    dep = {"id": 9, "app_id": 1, "status": "success", "trigger": "manual", "commit_sha": "", "commit_msg": "", "started_at": 1, "finished_at": 2, "rollout": [],
           "stages": [{"id": 1, "name": "publish", "label": "Registry", "status": "warning", "started_at": 1, "finished_at": 2, "log": "denied"}]}
    page.route("**/api/apps/1", lambda r: r.fulfill(json=app))
    page.route("**/api/deployments/9", lambda r: r.fulfill(json=dep))
    page.route("**/api/deployments/9/history", lambda r: r.fulfill(json={"total": 0}))
    login(page, panel_url, "leitor-registry", "Leitor-Teste-1234")
    page.goto(panel_url + "/#/apps/1/pipelines/9")
    page.get_by_text("A imagem não foi para o registry").wait_for(timeout=5000)
    assert page.get_by_role("link", name="Conferir o login do registry").count() == 0


def test_the_backup_of_a_removed_database_asks_where_to_restore(page, panel_url):
    login(page, panel_url)
    calls = []
    base = {"kind": "database", "status": "ok", "size": 4246, "exists": True, "trigger": "manual", "note": "", "offsite_at": None, "created_at": 1.0}
    items = [{**base, "id": 5, "ref_id": 2, "ref_name": "mongodb", "file": "a", "gone": True, "engine": "mongo"}, {**base, "id": 6, "ref_id": 3, "ref_name": "cache", "file": "b", "gone": True, "engine": "redis"}]
    dbs = [{"id": n, "name": name, "engine": engine, "every_h": 24, "keep": 7, "last": None, "pitr_days": 0, "count": 0} for n, name, engine in ((8, "almoxarifado", "mongo"), (9, "estoque", "mongo"), (10, "loja", "postgres"))]

    def overview(route):
        real = route.fetch().json()
        real["overview"].update(databases=dbs)
        route.fulfill(json={**real, "items": items})

    def restored(route):
        calls.append(route.request.post_data_json)
        route.fulfill(json={"ok": True, "safety_backup": 9})
    page.route("**/api/backups", overview)
    page.route("**/api/backups/5/restore", restored)
    page.goto(panel_url + "/#/backups/historico")

    def choose(name):
        dots = page.locator(f"summary[aria-label='Ações do backup de {name}']")
        dots.scroll_into_view_if_needed()
        page.wait_for_timeout(200)                 # a rolagem fecha o menu, e não pode acabar depois do clique
        dots.click()
        page.locator(".menu[open]").get_by_role("button", name="Restaurar").click()
        return page.locator(".modal")
    box = choose("mongodb")
    assert box.locator("option").all_inner_texts() == ["almoxarifado", "estoque"] and "voltam sozinhas" in box.inner_text()
    box.locator("select").select_option("9")
    assert "Digite “estoque” para confirmar" in box.inner_text()
    box.locator("input").fill("estoque")
    if os.environ.get("SHOT"):
        page.wait_for_timeout(500)
        page.screenshot(path=os.environ["SHOT"])
    box.get_by_role("button", name="Restaurar").click()
    box.wait_for(state="detached", timeout=5000)
    assert calls == [{"confirm": "estoque", "target": 9}]
    assert "Crie um banco Redis" in choose("cache").inner_text()
    assert page.errors == []


def test_variables_that_do_not_count_yet_and_a_pasted_env_file(page, panel_url):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-variaveis", "repo_url": "https://github.com/acme/loja.git"}])["id"]
    try:
        page.goto(f"{panel_url}/#/apps/{aid}/env")
        page.locator("#main .menu.named summary").filter(has_text="Ações").last.click()
        page.get_by_text("Colar um arquivo .env").click()
        page.locator("[role=dialog] .cm-content").fill('# banco\nDATABASE_URL="postgres://u:p@h/db"\nexport COR=#fff # azul\nisto não é variável\n')
        page.get_by_role("button", name="Pôr na tabela").click()
        page.wait_for_selector("text=2 novas, 1 linha ignorada", timeout=5000)
        assert page.get_by_label("Valor de DATABASE_URL").input_value() == "postgres://u:p@h/db" and page.get_by_label("Valor de COR").input_value() == "#fff"
        assert page.get_by_label("DATABASE_URL é segredo").is_checked() and not page.get_by_label("COR é segredo").is_checked()
        page.get_by_role("button", name="Salvar", exact=True).click()
        page.wait_for_selector("text=Variáveis salvas", timeout=5000)
        page.locator("#main .menu.named summary").filter(has_text="Ações").last.click()
        page.get_by_text("Ver o histórico").click()
        page.locator("[role=dialog]").get_by_text("criou DATABASE_URL, COR").wait_for(timeout=5000)
        page.keyboard.press("Escape")
        # publicada, com uma variável esperando; depois, parada
        real = page.evaluate(API, ["GET", f"/api/apps/{aid}", None])
        live = {**real, "state": "live", "current": {"id": 1, "commit_sha": "a" * 40, "commit_msg": "x", "finished_at": 1}, "env_waiting": ["COR"]}
        shown = [live]
        page.route(f"**/api/apps/{aid}", lambda r: r.fulfill(**as_json(shown[0])))
        page.goto(f"{panel_url}/#/apps/{aid}/versions")
        page.wait_for_selector("text=Uma variável mudou e ainda não vale", timeout=5000)
        shown[0] = {**live, "state": "stopped", "stopped_at": 1, "env_waiting": []}
        page.goto(f"{panel_url}/#/apps/{aid}/env")
        page.wait_for_selector("text=Parada de propósito", timeout=5000)
        assert page.get_by_role("button", name="Ligar", exact=True).count() >= 1
    finally:
        page.unroute(f"**/api/apps/{aid}")
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])
    assert page.errors == []


def test_a_network_drop_while_opening_does_not_leave_a_blank_page(page, panel_url):
    failed = []

    def drop(route):
        if len(failed) < 2:
            failed.append(1)
            return route.abort("connectionfailed")
        return route.continue_()
    page.route("**/app/main.js", drop)
    page.goto(panel_url)
    page.wait_for_selector("input[autocomplete=username]", timeout=15000)
    assert len(failed) == 2 and "tentativa" not in page.url
    page.errors.clear()


def test_installed_stack_is_marked_in_the_catalog(page, panel_url):
    """O que tem vários serviços vira aplicação: aparece em Instalados, e o Catálogo troca Instalar por Ver assim que termina."""
    mine = [{"kind": "app", "id": 9, "name": "checkmate", "ok": True}, {"kind": "app", "id": 10, "name": "checkmate-2", "ok": False}]
    state = {"done": False}
    item = {"id": 1, "key": "checkmate", "title": "Checkmate", "description": "Monitora sites.", "category": "", "logo": "", "image": "", "is_db": False, "unsupported": "", "stack": True, "source": "loja"}
    job = {"id": 7, "name": "checkmate", "title": "Checkmate", "item_id": 1, "kind": "app", "status": "running", "step": "deploy", "error": "", "created_by": "admin", "created_at": 0, "finished_at": None,
           "ref_kind": "app", "ref_id": 9, "percent": 70, "stopping": False, "steps": [], "progress": {}}
    have = lambda: mine if state["done"] else []            # noqa: E731
    page.route("**/api/catalog/page?*", lambda r: r.fulfill(json={"items": [{**item, "installed": have()}], "total": 1, "hidden": 0, "sources": ["loja"]}))
    page.route("**/api/catalog/items/1", lambda r: r.fulfill(json={**item, "installed": have(), "env": [], "ports": [], "volumes": [], "warnings": []}))
    page.route("**/api/catalog/installs", lambda r: r.fulfill(json=[{**job, "status": "done" if state["done"] else "running"}]))
    page.route("**/api/catalog/installed", lambda r: r.fulfill(json=[{**mine[0], "title": "Checkmate", "logo": "", "state": "live", "services": 3, "url": "http://127.0.0.1:18200"}]))
    login(page, panel_url)
    page.goto(panel_url + "/#/catalog")
    card = page.locator(".cat-card", has_text="Checkmate")
    card.get_by_role("button", name="70%").wait_for(timeout=5000)
    state["done"] = True
    assert card.get_by_role("link", name="Ver Checkmate").get_attribute("href", timeout=8000) == "#/apps/9"
    assert "Instalado: checkmate" in card.inner_text() and "A instalação não terminou: checkmate-2" in card.inner_text() and card.get_by_role("button", name="Instalar Checkmate", exact=True).count() == 0
    page.goto(panel_url + "/#/catalog/installed")
    row = page.locator(".svc", has_text="Checkmate")
    row.wait_for(timeout=5000)
    assert row.get_by_role("link", name="Abrir Checkmate em outra aba").get_attribute("href") == "http://127.0.0.1:18200"
    assert row.get_by_role("link", name="Ver a aplicação").get_attribute("href") == "#/apps/9" and page.get_by_text("Nada instalado").count() == 0
    if os.environ.get("SHOT"):
        page.screenshot(path=os.environ["SHOT"] + "/instalados.png")
        page.goto(panel_url + "/#/catalog")
        card.get_by_role("link", name="Ver Checkmate").wait_for()
        page.screenshot(path=os.environ["SHOT"] + "/catalogo.png")
    assert page.errors == []


def test_applications_and_databases_as_cards_or_as_a_list(page, panel_url):
    """Cartões com o logo, que abrem ao clicar em qualquer ponto; a escolha entre cartões e lista continua valendo depois de recarregar."""
    app = {"id": 1, "name": "loja", "state": "live", "kind": "web", "face": {"name": "Go", "logo": "/img/tech/go.svg"}, "repo_url": "https://x.example/ana/loja.git", "branch": "main", "domain": "", "tags": ["site"], "org": None,
           "current": {"commit_sha": "abcdef1234", "commit_msg": "x"}, "sample": None, "awaiting_approval": [], "running_pipeline": False, "last_deployment": {"id": 3, "status": "success", "started_at": 1, "finished_at": 2}, "url": "http://127.0.0.1:1"}
    db = {"id": 7, "name": "loja-db", "engine": "postgres", "status": "running", "host": "tb-db-loja-db", "inner_port": 5432, "port": 15000, "exposed": False, "storage": None, "links": [{"id": 1, "name": "loja"}],
          "pitr": False, "pitr_days": 0, "logo": "/img/catalog/postgresql.svg"}
    page.route("**/api/apps", lambda r: r.fulfill(json=[app]))
    page.route("**/api/databases", lambda r: r.fulfill(json=[db]))
    login(page, panel_url)
    page.goto(panel_url + "/#/databases")
    card = page.locator(".tile", has_text="loja-db")
    card.locator(".cat-av.on img").wait_for(timeout=5000)
    assert "PostgreSQL" in card.inner_text() and card.get_by_role("link", name="loja", exact=True).get_attribute("href") == "#/apps/1"

    page.goto(panel_url + "/#/apps")
    card = page.locator(".tile", has_text="abcdef1")         # o cartão do banco também cita a loja, e pode estar saindo da tela
    card.locator(".cat-av.on img").wait_for(timeout=5000)
    assert "Go" in card.inner_text() and "abcdef1" in card.inner_text()
    page.get_by_role("button", name="Lista", exact=True).click()
    page.locator("#main tbody a", has_text="loja").first.wait_for(timeout=5000)
    page.reload()
    page.locator("#main tbody a", has_text="loja").first.wait_for(timeout=5000)
    assert page.locator(".tile").count() == 0
    page.get_by_role("button", name="Cartões").click()
    card.locator("dt", has_text="Versão").click(force=True)          # um ponto sem link nenhum
    page.wait_for_url("**/#/apps/1")


def test_a_slow_stage_shows_the_download_the_reason_and_cancel(page, panel_url):
    """A etapa diz o que está baixando, e o aviso de demora muda no lugar, sem recriar o botão."""
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "lenta", "repo_url": "https://github.com/acme/lenta.git"}])["id"]
    now, seen = time.time(), {"slow": None, "doing": "Baixando o Git: 10% (4 de 37 MB)", "asked": 0}

    def fake(route):
        seen["asked"] += 1
        stages = [{"id": 1, "ord": 1, "name": "source", "label": "Código", "status": "running", "started_at": now - 600, "finished_at": None, "doing": seen["doing"], "log": "$ git fetch"}]
        route.fulfill(**as_json({"id": 7, "app_id": aid, "status": "running", "trigger": "manual", "approval": "", "note": "", "commit_sha": "", "commit_msg": "", "started_at": now - 600, "finished_at": None,
                                 "cancelling": False, "rollbackable": False, "stages": stages, "slow": seen["slow"], "commits": []}))
    page.route("**/api/deployments/7", fake)
    try:
        page.goto(f"{panel_url}/#/apps/{aid}/pipelines/7")
        page.get_by_text("Baixando o Git: 10% (4 de 37 MB)").wait_for(timeout=5000)
        cancel = page.get_by_role("button", name="Cancelar")
        assert cancel.count() == 1 and "baixando…" in page.locator(".node").first.inner_text()
        seen["slow"] = {"name": "source", "label": "Código", "seconds": 600, "normal": 6, "why": "Provável motivo: a internet."}
        warning = page.get_by_role("note").filter(has_text="A etapa Código está demorando mais que o normal")
        warning.get_by_text("Já são 10 min 0 s, e costuma levar 6 s. Provável motivo: a internet.").wait_for(timeout=8000)
        assert cancel.count() == 1 and page.get_by_role("status").filter(has_text="A etapa Código está demorando").count() == 1
        cancel.focus()
        seen["slow"] = {**seen["slow"], "seconds": 700}
        warning.get_by_text("Já são 11 min 40 s").wait_for(timeout=8000)
        assert cancel.evaluate("e => e === document.activeElement")
        cancel.click()
        page.get_by_text("Cancelar a publicação #7?").wait_for(timeout=3000)
        page.keyboard.press("Escape")
        assert page.errors == []
    finally:
        page.unroute("**/api/deployments/7")
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}"])


def test_the_environment_is_on_every_app_and_filters(page, panel_url):
    """Produção, teste e prévia aparecem no cartão e na linha, com filtro."""
    login(page, panel_url)
    ids = [page.evaluate(API, ["POST", "/api/apps", {"name": n, "repo_url": "https://github.com/acme/loja.git"}])["id"] for n in ("loja", "loja-teste", "loja-pr")]
    extra = {"loja-teste": {"environment": "test", "preview_of": ids[0]}, "loja-pr": {"preview_of": ids[0], "pr_number": 12}}
    page.route("**/api/apps", lambda r: r.fulfill(**as_json([{**a, **extra.get(a["name"], {})} for a in r.fetch().json()])))
    try:
        for view in ("cards", "list"):
            page.evaluate("v => localStorage.setItem('tb_view_apps', v)", view)
            page.goto(panel_url + "/#/")
            page.goto(panel_url + "/#/apps")
            page.locator(".env").nth(2).wait_for(timeout=5000)
            row = page.locator(".tile, tbody tr")
            for name, tag in (("loja", "Produção"), ("loja-teste", "Teste"), ("loja-pr", "Prévia do PR #12")):
                assert row.filter(has=page.get_by_role("link", name=name, exact=True)).locator(".env").text_content() == "ambiente: " + tag
        page.get_by_label("Todos os ambientes").select_option("test")
        assert page.locator(".env").all_text_contents() == ["ambiente: Teste"]
    finally:
        page.evaluate("() => localStorage.clear()")
        page.unroute("**/api/apps")
        for i in reversed(ids):
            page.evaluate(API, ["DELETE", f"/api/apps/{i}"])


def test_fields_and_buttons_on_a_phone(browser, panel_url):
    """No toque: campo com letra de 16px (o Safari aproxima a tela com menos), alvo de 44px e nada passando da largura."""
    ctx = browser.new_context(viewport={"width": 390, "height": 664}, has_touch=True, is_mobile=True, device_scale_factor=2)
    pg = ctx.new_page()
    try:
        pg.goto(panel_url)
        pg.fill("input[autocomplete=username]", "admin")
        pg.fill("input[type=password]", ADMIN_PW)
        assert pg.locator("input[type=password]").evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 16
        pg.keyboard.press("Enter")
        pg.locator(".tabbar").wait_for(timeout=15000)
        for r in ("#/apps/new", "#/audit", "#/settings/avisos", "#/catalog"):
            pg.goto(panel_url + "/" + r)
            pg.wait_for_timeout(700)
            bad = pg.evaluate("""() => [...document.querySelectorAll('.btn,select,.seg button,.tabbar>*,label.opt')].filter(e => e.checkVisibility() && e.getBoundingClientRect().height && e.getBoundingClientRect().height < 40)
                .map(e => e.className + ' ' + e.getBoundingClientRect().height)""")
            assert not bad and pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), (r, bad)
    finally:
        ctx.close()


def test_an_application_gets_its_own_image(page, panel_url, tmp_path):
    login(page, panel_url)
    aid = page.evaluate(API, ["POST", "/api/apps", {"name": "com-logo", "repo_url": "https://github.com/ana/com-logo", "container_port": 3000}])["id"]
    picture = tmp_path / "logo.png"
    picture.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="))
    try:
        page.goto(panel_url + "/#/apps")
        card = page.locator(".main .tile", has_text="com-logo")
        card.locator("details summary").click()
        page.get_by_role("button", name="Trocar imagem").click()
        page.locator(".logo-drop input[type=file]").set_input_files(str(picture))
        page.locator(".logo-now img").wait_for(state="attached", timeout=5000)
        page.locator("[role=dialog]").get_by_role("button", name="Salvar").click()
        page.wait_for_selector("text=Imagem trocada", timeout=5000)
        assert f"/api/apps/{aid}/logo" in card.locator(".cat-av img").get_attribute("src")
        card.locator("details summary").click()
        page.get_by_role("button", name="Trocar imagem").click()
        page.get_by_role("button", name="Voltar ao ícone da tecnologia").click()
        page.locator("[role=dialog]").get_by_role("button", name="Salvar").click()
        page.wait_for_selector("text=O ícone da tecnologia voltou", timeout=5000)
        assert page.evaluate(API, ["GET", f"/api/apps/{aid}", None])["face"].get("own") is None
    finally:
        page.evaluate(API, ["DELETE", f"/api/apps/{aid}", None])
    assert page.errors == []


def test_missing_tools_install_with_a_button_and_a_log(page, panel_url):
    """O botão começa, o andamento aparece, e no fim fica só o que falhou, com o motivo."""
    tool = {"group": "Ferramentas", "name": "gitleaks", "ok": False, "working": False, "detail": "não encontrado — serve para x (opcional)", "fix": "https://exemplo.com/x", "required": False, "install": "new", "mb": 8}
    items = [tool, {**tool, "name": "semgrep", "mb": 110}]
    jobs = [{}, {"running": True, "at": 1, "log": "10:00:00 gitleaks: baixando\n", "tools": [{"name": "gitleaks", "state": "running", "text": "baixando, 3 de 8 MB"}, {"name": "semgrep", "state": "pending", "text": ""}]},
            {"running": False, "at": 1, "log": "10:00:09 ✘ semgrep: sem internet\n", "tools": [{"name": "gitleaks", "state": "ok", "text": "8.30.1"}, {"name": "semgrep", "state": "failed", "text": "sem internet"}]}]
    now, sent = [0], []

    def tools(route):
        if route.request.method == "POST":
            sent.append(route.request.post_data_json)
            now[0] = 1
        route.fulfill(**as_json(jobs[now[0]]))
    login(page, panel_url)
    page.route("**/api/doctor", lambda r: r.fulfill(**as_json({"items": items, "ok": True, "required_missing": 0, "optional_missing": 2})))
    page.route("**/api/doctor/tools", tools)
    page.goto(panel_url + "/#/doctor")
    page.get_by_text("cerca de 118 MB").wait_for(timeout=10000)
    assert page.get_by_role("button", name="Instalar só esta").count() == 2
    page.get_by_role("button", name="Instalar o que falta").click()
    page.get_by_text("Baixando, 3 de 8 MB").wait_for()
    assert sent == [{}] and page.get_by_text("10:00:00 gitleaks: baixando").is_visible() and not page.get_by_role("button", name="Instalar só esta").count()
    now[0] = 2
    page.get_by_text("1 ferramenta não foi instalada").wait_for()
    assert page.locator(".steps li").all_inner_texts()[0].startswith("semgrep") and page.locator(".steps li").count() == 1
    assert page.get_by_role("button", name="Instalar o que falta").is_visible() and page.errors == []


def test_first_visit_explains_each_screen_and_can_be_skipped(page, panel_url):
    """Aparece uma vez por tela, some ao fechar ou ao sair dela, e Pular todas vale para as outras, também depois de recarregar."""
    add_user(panel_url, "novata", "Novata-Teste-123", "viewer", intro=True)
    login(page, panel_url, "novata", "Novata-Teste-123")
    box = page.locator(".intro")
    box.get_by_role("heading", name="Visão geral").wait_for()
    box.get_by_role("button", name="Entendi").click()
    assert not box.count()
    page.reload()                                                        # guardado na conta, e não só nesta página
    page.locator("#main h1", has_text="Visão geral").wait_for()
    page.wait_for_timeout(300)
    assert not box.count()
    page.goto(panel_url + "/#/apps")
    box.get_by_role("heading", name="Aplicações").wait_for()
    assert "Nova aplicação" not in box.inner_text()                      # quem só lê não vê o que não pode fazer
    page.goto(panel_url + "/#/monitoring")                               # sair da tela também conta como visto
    box.get_by_role("heading", name="Monitoramento").wait_for()
    page.keyboard.press("Escape")
    assert not box.count()
    page.goto(panel_url + "/#/apps")
    page.locator("#main h1", has_text="Aplicações").wait_for()
    page.wait_for_timeout(300)
    assert not box.count()
    page.goto(panel_url + "/#/users")                                    # sem acesso à tela: não há o que explicar
    page.get_by_text("Você não tem acesso").wait_for()
    assert not box.count()
    page.goto(panel_url + "/#/backups")
    box.get_by_role("button", name="Pular todas").click()
    page.goto(panel_url + "/#/databases")
    page.reload()
    page.locator("#main h1", has_text="Bancos de dados").wait_for()
    page.wait_for_timeout(300)
    assert not box.count()
    page.locator("details.menu.user > summary").click()                  # dá para rever quando quiser
    page.get_by_role("button", name="Como funciona esta tela").click()
    box.get_by_role("heading", name="Bancos de dados").wait_for()
    assert not box.get_by_role("button", name="Pular todas").count()
    page.goto(panel_url + "/#/settings/acessibilidade")
    page.get_by_role("button", name="Mostrar de novo").click()
    page.goto(panel_url + "/#/apps")
    box.get_by_role("heading", name="Aplicações").wait_for()
    assert [e for e in page.errors if "403" not in e] == []              # o 403 é a tela de Usuários, que ela não abre


def test_guide_connects_gitlab_without_leaving(page, panel_url):
    """O token recusado não fica guardado e o motivo aparece ali; o aceito traz a lista de repositórios no mesmo lugar."""
    state, saved = {"on": False, "ok": False}, []
    repo = {"provider": "gitlab", "name": "ana/loja", "url": "https://gitlab.com/ana/loja", "private": True, "branch": "main", "updated_at": "2026", "app": None}

    def settings(route):
        saved.append(route.request.post_data_json)
        route.fulfill(**as_json({}))

    def check(route):
        state["on"] = state["ok"]
        route.fulfill(**as_json({"login": "ana"})) if state["ok"] else route.fulfill(status=422, **as_json({"error": "o token venceu"}))
    login(page, panel_url)
    page.route("**/api/git/repos", lambda r: r.fulfill(**as_json({"allowed": True, "connected": ["GitLab (gitlab.com)"] if state["on"] else [], "repos": [repo] if state["on"] else [], "problems": []})))
    page.route("**/api/github", settings)
    page.route("**/api/github/test", check)
    page.goto(panel_url + "/#/start/repo")
    page.get_by_role("heading", name="Conecte a sua conta").wait_for()
    assert page.get_by_role("button", name="Conectar com o GitHub").first.is_visible()
    page.get_by_role("button", name="GitLab", exact=True).click()
    page.get_by_label("Token de acesso do GitLab").fill("glpat-abcdefghijklmnopqrst")
    page.get_by_role("button", name="Conectar com o GitLab").click()
    page.get_by_text("O token não foi guardado").wait_for()
    assert saved == [{"gitlab_token": "glpat-abcdefghijklmnopqrst"}, {"gitlab_token": ""}]
    state["ok"] = True
    page.get_by_role("button", name="Conectar com o GitLab").click()
    page.get_by_role("button", name="ana/loja").wait_for()
    assert page.url.endswith("#/start/repo") and not page.get_by_role("heading", name="Conecte a sua conta").count()
    page.get_by_text("Conectar outra conta ou escolher mais repositórios").click()          # e ainda dá para juntar o GitHub
    page.get_by_role("button", name="GitHub", exact=True).click()
    page.get_by_role("button", name="Conectar com o GitHub").first.wait_for()
    assert [e for e in page.errors if "422" not in e] == []


def test_github_brings_the_person_back_to_the_guide(page, panel_url):
    """O GitHub devolve sempre para Integrações; quem saiu do guia continua nele, e só uma vez."""
    login(page, panel_url)
    page.route("**/api/github/app", lambda r: r.fulfill(**as_json({"url": panel_url + "/healthz", "manifest": "{}"})) if r.request.method == "POST" else r.fallback())
    page.route("**/healthz", lambda r: r.fulfill(body="aqui seria o GitHub"))
    page.goto(panel_url + "/#/start/repo")
    page.get_by_role("button", name="Conectar com o GitHub").first.click()
    page.get_by_text("aqui seria o GitHub").wait_for()
    page.goto(panel_url + "/#/integrations/codigo?e=o%20pedido%20venceu")
    page.get_by_role("heading", name="Usar o meu repositório").wait_for()
    page.get_by_text("o pedido venceu").wait_for()
    page.goto("about:blank")
    page.goto(panel_url + "/#/integrations/codigo")
    page.get_by_role("heading", name="Integrações").wait_for()
    assert "#/integrations/codigo" in page.url and page.errors == []
