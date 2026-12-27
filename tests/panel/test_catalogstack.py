"""Aplicativos de loja com vários serviços: conversão segura do compose, senhas próprias e instalação como aplicação Docker Compose."""
import json

import pytest

from panel import catalogspec, compose, miniyaml
from panel.catalogstack import expand, variables

from test_catalog import spec_of

BLOG = """
services:
  db:
    image: mysql:8
    user: 1026:100
    environment:
      MYSQL_ROOT_PASSWORD: senha-da-loja
      MYSQL_USER: blog
    volumes: ["/volume1/docker/blog/db:/var/lib/mysql:rw"]
  web:
    image: blog:1.2
    container_name: meu-blog
    depends_on: [db]
    ports: ["${PORTA:-8080}:80"]
    environment:
      - DB_URL=mysql://blog:senha-da-loja@db/blog
      - DB_PASSWORD=senha-da-loja
      - PUBLIC_URL=http://localhost:8080
      - NOME
    volumes: ["dados:/data"]
volumes:
  dados: {external: true}
networks:
  fora: {external: true}
"""


def convert(text, **kw):
    doc = miniyaml.load(text)
    return catalogspec.normalize_compose({**doc, "x-casaos": kw} if kw else doc)


def test_stack_becomes_a_clean_compose_the_panel_accepts():
    s = convert(BLOG)
    assert not s["unsupported"], s["unsupported"]
    st = s["stack"]
    assert (st["main"], st["port"], [x["image"] for x in st["services"]]) == ("web", 80, ["mysql:8", "blog:1.2"])
    compose.check_source(st["compose"])
    doc = miniyaml.load(st["compose"])
    web, db = doc["services"]["web"], doc["services"]["db"]
    assert "senha-da-loja" not in st["compose"]                                                    # a senha publicada pela loja vira variável, também dentro da URL
    assert web["environment"]["DB_URL"] == "mysql://blog:${MYSQL_ROOT_PASSWORD}@db/blog" and web["environment"]["NOME"] == "${NOME}"
    assert db["environment"] == {"MYSQL_ROOT_PASSWORD": "${MYSQL_ROOT_PASSWORD}", "MYSQL_USER": "blog"}
    assert "user" not in db and "container_name" not in web and web["networks"] == {"default": {"aliases": ["meu-blog"]}}
    assert "external" not in st["compose"] and set(doc["volumes"]) == set(st["volumes"]) and len(st["volumes"]) == 2
    assert next(e for e in s["env"] if e["name"] == "MYSQL_ROOT_PASSWORD")["default"] == ""         # em branco: a instalação sorteia


@pytest.mark.parametrize("extra,reason", [
    ("privileged: true", "privilegiado"), ("network_mode: host", "network_mode"), ("devices: [/dev/kvm]", "dispositivos"), ("cap_add: [SYS_ADMIN]", "capacidades"), ("pid: host", "pid"),
    ("build: .", "build"), ("volumes: ['/var/run/docker.sock:/var/run/docker.sock']", "docker.sock"), ("volumes: ['/etc:/x']", "pasta do sistema"),
    ("volumes: ['./nginx.conf:/etc/nginx/nginx.conf']", "nginx.conf"), ("security_opt: ['apparmor:unconfined']", "unconfined"), ("volumes: ['${RAIZ:-/}:/x']", "raiz|sistema")])
def test_one_dangerous_service_refuses_the_whole_item(extra, reason):
    import re
    s = convert(f"services:\n  web: {{image: 'a:1', ports: ['80']}}\n  lado:\n    image: b:1\n    {extra}\n")
    assert re.search(reason, s["unsupported"]) and "stack" not in s


def test_real_casaos_stack_and_variables():
    s = spec_of("Immich")
    assert not s["unsupported"] and s["stack"]["main"] == "immich-server" and len(s["stack"]["services"]) == 4
    assert expand("${A:-x${B}}/$C/$$D", {"B": "1", "C": "2"}) == "x1/2/$$D"
    assert variables({"a": "${A:?falta} ${B:-3}"}) == {"A": ("", True), "B": ("3", False)}


def test_portainer_stack_is_read_from_its_repository_with_config_files():
    base = "https://raw.githubusercontent.com/o/r/HEAD/apps/web/"
    files = {base + "compose.yml": "services:\n  web:\n    image: nginx:1\n    ports: ['8080:80']\n    environment: {TITULO: '${TITULO}'}\n    volumes: ['./site.conf:/etc/nginx/conf.d/site.conf']\n",
             base + "site.conf": "server {}\n"}
    t = {"type": 3, "title": "Web", "repository": {"url": "https://github.com/o/r", "stackfile": "apps/web/compose.yml"}, "env": [{"name": "TITULO", "label": "Título", "default": "Oi"}]}
    (_, s), = catalogspec.parse_portainer({"templates": [t]}, get=files.get)
    assert not s["unsupported"] and s["stack"]["files"] == {"files/site.conf": "server {}\n"} and "./files/site.conf:/etc/nginx/conf.d/site.conf:ro" in s["stack"]["compose"]
    assert [(e["name"], e["label"], e["default"]) for e in s["env"]] == [("TITULO", "Título", "Oi")]
    for repo in ({"url": "https://exemplo.com/o/r", "stackfile": "a.yml"}, {"url": "https://github.com/o/r", "stackfile": "../../x/y/HEAD/a.yml"}, {}):
        (_, s), = catalogspec.parse_portainer({"templates": [{**t, "repository": repo}]}, get=files.get)
        assert "GitHub" in s["unsupported"]


def test_yaml_anchors_merge_and_expansion_limit():
    doc = miniyaml.load("x: &base\n  image: a:1\n  env: {A: 1}\nb:\n  <<: *base\n  image: b:2\nc: &n 5\nd: [1]\ne: *n\nf: *base\n")
    assert doc["b"] == {"image": "b:2", "env": {"A": 1}} and doc["e"] == 5 and doc["f"] == doc["x"] and doc["f"] is not doc["x"]
    bomb = "a0: &a0 {k: 1}\n" + "".join(f"a{i}: &a{i}\n" + "".join(f"  - *a{i - 1}\n" for _ in range(9)) for i in range(1, 9))
    with pytest.raises(miniyaml.YamlError, match="demais"):
        miniyaml.load(bomb)


# ------------------------------------------------------------------ instalação
@pytest.fixture
def stack_item(panel):
    src = panel.db.one("SELECT id FROM catalog_sources WHERE kind='casaos' LIMIT 1")["id"]
    panel._catalog_store(src, [("blog", convert(BLOG))])
    return panel.db.one("SELECT id FROM catalog_items WHERE key='blog'")["id"]


def test_install_creates_a_compose_app_with_its_own_passwords(panel, admin, stack_item, monkeypatch):
    started = []
    monkeypatch.setattr(panel, "start_deploy", lambda user, aid, why: started.append(aid) or 7)
    r = panel.catalog_install(admin, stack_item, {"name": "meu-blog", "env": {"NOME": "Teste"}})
    a = panel.get_app(r["id"])
    env = panel.effective_env(a["id"])
    assert r["kind"] == "app" and r["deployment"] == 7 and started == [a["id"]]
    assert (a["kind"], a["compose_service"], a["container_port"], a["health_path"]) == ("compose", "web", 80, "/") and a["store_item"].endswith("/blog")
    assert env["NOME"] == "Teste" and env["MYSQL_ROOT_PASSWORD"] == r["generated"]["MYSQL_ROOT_PASSWORD"] and len(env["MYSQL_ROOT_PASSWORD"]) > 20
    assert panel.code_ok(a, 401) and not panel.code_ok(a, 502) and not panel.code_ok({"store_item": ""}, 401) and panel.start_seconds(a) >= 300
    with pytest.raises(panel.Error, match="já existe"):
        panel.catalog_install(admin, stack_item, {"name": "meu-blog"})


def test_old_data_with_the_same_name_is_never_reused_or_erased_silently(panel, admin, stack_item, monkeypatch):
    monkeypatch.setattr(panel, "start_deploy", lambda *a: 1)
    panel.engine.volumes["tb-vol-meu-blog-dados"] = "antigo"
    with pytest.raises(panel.Error, match="instalação anterior"):
        panel.catalog_install(admin, stack_item, {"name": "meu-blog"})
    assert "tb-vol-meu-blog-dados" in panel.engine.volumes
    panel.catalog_install(admin, stack_item, {"name": "meu-blog", "discard": True})
    assert "tb-vol-meu-blog-dados" not in panel.engine.volumes


def test_required_value_is_asked_for(panel, admin, stack_item):
    spec = json.loads(panel.db.one("SELECT spec FROM catalog_items WHERE id=?", (stack_item,))["spec"])
    spec["env"].append(dict(name="ENDERECO", label="Endereço", default="", preset=False, secret=False, required=True))
    panel.db.x("UPDATE catalog_items SET spec=? WHERE id=?", (json.dumps(spec), stack_item))
    with pytest.raises(panel.Error, match="ENDERECO"):
        panel.catalog_install(admin, stack_item, {"name": "meu-blog"})
    assert not panel.db.one("SELECT 1 FROM apps WHERE slug='meu-blog'")


def test_community_stores_are_added_once(panel, admin):
    names = {s["name"]: s["id"] for s in panel.catalog_sources(admin)}
    assert {n for n, _, _ in panel.COMMUNITY_SOURCES} <= set(names)
    panel.catalog_source_remove(admin, names["portainer-comunidade"])
    panel._catalog_init()
    assert "portainer-comunidade" not in {s["name"] for s in panel.catalog_sources(admin)}


def test_installed_stack_shows_in_the_store_and_among_the_installed(panel, admin, stack_item, monkeypatch):
    """Vira uma aplicação, mas continua sendo um aplicativo do Catálogo para quem instalou."""
    monkeypatch.setattr(panel, "start_deploy", lambda *a: 1)
    card = lambda: next(i for i in panel.catalog_page()["items"] if i["id"] == stack_item)      # noqa: E731
    assert card()["installed"] == [] and panel.installed_elsewhere(admin) == []
    aid = panel.catalog_install(admin, stack_item, {"name": "meu-blog"})["id"]
    assert card()["installed"] == [{"kind": "app", "id": aid, "name": "meu-blog", "ok": False}]       # a publicação ainda não terminou
    panel.db.x("UPDATE apps SET current_deployment_id=1 WHERE id=?", (aid,))
    assert card()["installed"][0]["ok"]
    panel.db.x("UPDATE apps SET current_deployment_id=NULL WHERE id=?", (aid,))
    title = card()["title"]
    row, = panel.installed_elsewhere(admin)
    assert (row["kind"], row["id"], row["name"], row["title"], row["url"]) == ("app", aid, "meu-blog", title, "")       # ainda sem versão no ar: nada para abrir
    panel.db.x("DELETE FROM catalog_items WHERE id=?", (stack_item,))
    assert [r["name"] for r in panel.installed_elsewhere(admin)] == ["meu-blog"]        # a loja saiu, o aplicativo não
    panel.delete_app(admin, aid)
    assert panel.installed_elsewhere(admin) == [] and panel.installed_from_store() == {}


# ------------------------------------------------------------------ endereços que o navegador abre
TWO = """
services:
  server:
    image: api:1
    environment: {CLIENT: "http://localhost:3084", CORS: "http://localhost:3084,http://localhost:9999", BACKEND_INTERNAL_URL: "http://localhost:8884"}
    ports: ["8884:8080"]
    depends_on: [db]
  web:
    image: tela:1
    environment: {API: "http://localhost:8884/v1", SOCKET: "${SOCKET:-ws://127.0.0.1:8884}", DOMINIO: "${DOMINIO:-localhost:3084}"}
    ports: ["3084:3000"]
  db: {image: "postgres:16", ports: ["5432:5432"]}
"""


def test_the_screen_and_the_service_it_calls_get_the_real_ports(panel, admin, monkeypatch):
    s = convert(TWO)
    st = s["stack"]
    assert (st["main"], st["port"]) == ("web", 3000), "a tela é a que tem nome de tela, e não a API"
    assert st["doors"] == {"3084": ["web", 3000], "8884": ["server", 8080]}
    assert not any("só a porta da tela" in w for w in s["warnings"])
    monkeypatch.setattr(panel, "start_deploy", lambda *a: 1)
    panel._catalog_store(panel.db.one("SELECT id FROM catalog_sources WHERE kind='casaos' LIMIT 1")["id"], [("dois", s)])
    aid = panel.catalog_install(admin, panel.db.one("SELECT id FROM catalog_items WHERE key='dois'")["id"], {"name": "dois"})["id"]
    a, env = panel.get_app(aid), panel.effective_env(aid)
    door, = panel.app_doors(a)
    screen, api = a["host_port"], door["host_port"]
    assert (door["service"], door["port"]) == ("server", 8080) and screen != api != panel.free_port("apps")
    assert env["API"] == f"http://localhost:{api}/v1" and env["SOCKET"] == f"ws://localhost:{api}" and env["DOMINIO"] == f"localhost:{screen}"
    assert env["CLIENT"] == f"http://localhost:{screen}" and env["CORS"] == f"http://localhost:{screen},http://localhost:9999"
    assert 'BACKEND_INTERNAL_URL: "http://localhost:8884"' in st["compose"], "endereço interno é o do próprio container"
    doc = {"services": {n: {"image": x["image"], "ports": [{"target": p}]} for (n, p), x in zip((("server", 8080), ("web", 3000), ("db", 5432)), st["services"])}}
    plan = compose.build_document(doc, slug="dois", main="web", image="tela:1", port=3000, host_port=screen, env={}, root="/tmp", files_dir="/tmp", doors=panel.app_doors(a))["doc"]["services"]
    assert plan["server"]["ports"] == [{"host_ip": "127.0.0.1", "target": 8080, "published": str(api), "protocol": "tcp"}] and "ports" not in plan["db"]
    assert any(r["port"] == api and r["name"] == "dois" for r in panel.port_rows())


def test_stores_are_read_again_once_when_the_reading_changes(panel, monkeypatch):
    asked = []
    sid = panel.db.one("SELECT id FROM catalog_sources WHERE kind='casaos' LIMIT 1")["id"]
    panel._catalog_store(sid, [("blog", convert(BLOG))])
    monkeypatch.setattr(panel, "catalog_refresh", lambda actor, s: asked.append(s))
    panel.catalog_tick(); panel.catalog_tick()
    assert asked == [sid]
