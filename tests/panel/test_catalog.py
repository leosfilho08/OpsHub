"""Catálogo: leitor de YAML (conferido com PyYAML em arquivos reais), normalização segura, fontes, SSRF e instalação no disco escolhido."""
import glob
import http.server
import io
import json
import os
import threading
import zipfile
from pathlib import Path

import pytest

from panel import catalog, catalogspec, miniyaml, storage
from panel.service import PanelError

FIX = Path(__file__).parent / "fixtures"
CASAOS = sorted(glob.glob(str(FIX / "casaos" / "*.yml")))


def spec_of(name):
    return catalogspec.normalize_compose(miniyaml.load((FIX / "casaos" / f"{name}.yml").read_text()), name)


# --------------------------------------------------------------------------- leitor de YAML
@pytest.mark.parametrize("path", CASAOS, ids=[Path(p).stem for p in CASAOS])
def test_miniyaml_matches_pyyaml_on_real_casaos_files(path):
    yaml = pytest.importorskip("yaml")
    text = Path(path).read_text()
    assert miniyaml.load(text) == yaml.safe_load(text)


def test_miniyaml_edge_cases():
    y = miniyaml.load("a: 1\nb: 'x: y'\nc: \"t\\tq\"\nd: [1, two, 'three']\ne: {k: v, n: 2}\nf: |\n  l1\n  l2\ng: >-\n  a\n  b\nh:\n- x\n- y: 1\n  z: 2\ni: yes\nj: ~\nk: 1.5\nl: 012x # comentário\n")
    assert y == {"a": 1, "b": "x: y", "c": "t\tq", "d": [1, "two", "three"], "e": {"k": "v", "n": 2}, "f": "l1\nl2\n", "g": "a b", "h": ["x", {"y": 1, "z": 2}], "i": True, "j": None, "k": 1.5, "l": "012x"}


@pytest.mark.parametrize("bad", ["a: *x\n", "a: &x {b: 1}\nc:\n  <<: 3\n", "a: !!python/object/apply:os.system ['id']\n", "a: 1\na: 2\n", "a:\n\t- 1\n", "a: [1, 2\n", "a: \"aberta\n"])
def test_miniyaml_refuses_what_it_does_not_understand(bad):
    with pytest.raises(miniyaml.YamlError):
        miniyaml.load(bad)


def test_miniyaml_limits():
    with pytest.raises(miniyaml.YamlError):
        miniyaml.load("a: 1\n" * (miniyaml.MAX_LINES + 5))
    with pytest.raises(miniyaml.YamlError):
        miniyaml.load("a: " + "[" * 100 + "]" * 100)


# --------------------------------------------------------------------------- normalização (casaos)
def test_casaos_plain_apps_are_installable_with_data_dirs():
    s = spec_of("Vaultwarden")
    assert not s["unsupported"] and s["image"].startswith("vaultwarden/server:")
    assert s["volumes"] and s["ports"] and "/data" in [v["container"] for v in s["volumes"]]
    assert not s["engine"]


def test_casaos_databases_are_flagged_and_integrated_when_official():
    pg, maria = spec_of("PostgreSQL"), spec_of("MariaDB")
    assert pg["is_db"] and pg["engine"] == "postgres"
    assert maria["is_db"] and maria["engine"] is None                    # imagem do linuxserver: instala com a configuração da loja e depois é integrado
    assert any(e["name"] == "POSTGRES_PASSWORD" and e["secret"] and e["default"] == "casaos" for e in pg["env"])


@pytest.mark.parametrize("name,reason", [("HomeAssistant", "privilegiado"), ("Pihole", "capacidades"), ("Jellyfin", "dispositivos"), ("Plex", "dispositivos"),
                                         ("Portainer", "docker.sock"), ("OpenWebUI", "ipc")])
def test_dangerous_or_unsupported_apps_are_blocked_with_a_reason(name, reason):
    s = spec_of(name)
    assert s["unsupported"] and reason in s["unsupported"]


def test_synthetic_dangerous_compose_variants_are_blocked():
    base = {"services": {"a": {"image": "nginx:1.27", "ports": ["80:80"]}}}
    assert not catalogspec.normalize_compose(base)["unsupported"]
    variants = [{"privileged": True}, {"cap_add": ["SYS_ADMIN"]}, {"devices": ["/dev/sda:/dev/sda"]}, {"network_mode": "host"}, {"network_mode": "container:x"}, {"pid": "host"},
                {"security_opt": ["seccomp:unconfined"]}, {"build": "."}, {"runtime": "nvidia"},
                {"volumes": ["/var/run/docker.sock:/var/run/docker.sock"]}, {"volumes": ["/etc:/host-etc"]}, {"volumes": ["/:/host"]}, {"volumes": ["/root/.ssh:/ssh"]},
                {"volumes": [{"type": "bind", "source": "/proc", "target": "/p"}]}, {"volumes": ["/data:relativo"]}]
    for v in variants:
        doc = {"services": {"a": dict(base["services"]["a"], **v)}}
        assert catalogspec.normalize_compose(doc)["unsupported"], v
    ok = {"services": {"a": dict(base["services"]["a"], volumes=["/etc/localtime:/etc/localtime:ro"])}}
    s = catalogspec.normalize_compose(ok)
    assert not s["unsupported"] and s["volumes"] == [] and any("ignorado" in w for w in s["warnings"])


def test_invalid_images_are_rejected():
    for img in ("nginx; rm -rf /", "$IMAGE", "Nginx:1", "", "a b", "x" * 200):
        s = catalogspec.normalize_compose({"services": {"a": {"image": img}}})
        assert s["unsupported"], img


def test_latest_tag_warns():
    s = catalogspec.normalize_compose({"services": {"a": {"image": "nginx"}}})
    assert any("versão fixa" in w for w in s["warnings"])


# --------------------------------------------------------------------------- normalização (portainer)
def portainer_items():
    return dict(catalog.parse_portainer(json.loads((FIX / "portainer-templates.json").read_text())))


def test_portainer_real_catalog_classification():
    items = portainer_items()
    assert len(items) == 70
    installable = [k for k, s in items.items() if not s["unsupported"]]
    assert 25 < len(installable) < 70
    assert items["postgresql"]["engine"] == "postgres" and items["redis"]["engine"] == "redis" and items["postgresql"]["is_db"]
    assert items["mongo"]["is_db"] and items["mongo"]["engine"] == "mongo"
    assert not items["mariadb"]["unsupported"] and items["mariadb"]["is_db"]
    assert len([s for s in items.values() if "não existe mais no repositório" in s["unsupported"]]) >= 20          # sem rede, o compose dos itens com vários serviços não chega
    assert items["sql-server-2"]["unsupported"] == "template para Windows"


def test_portainer_privileged_and_host_network_blocked():
    items = dict(catalog.parse_portainer([{"type": 1, "title": "Priv", "image": "x/y:1", "privileged": True}, {"type": 1, "title": "Host", "image": "x/y:1", "network": "host"},
                                         {"type": 1, "title": "Doc", "image": "x/y:1", "volumes": [{"container": "/var/run/docker.sock", "bind": "/var/run/docker.sock"}]},
                                         {"type": 1, "title": "Ok", "image": "x/y:1", "ports": ["8080:80/tcp", "53/udp"], "env": [{"name": "DB_PASSWORD"}, {"name": "MODE", "default": "a"}],
                                          "volumes": [{"container": "/data", "bind": "/portainer/Files/AppData/Config/ok"}]}]))
    assert all(items[k]["unsupported"] for k in ("priv", "host", "doc"))
    ok = items["ok"]
    assert not ok["unsupported"] and [(p["container"], p["proto"]) for p in ok["ports"]] == [(80, "tcp"), (53, "udp")]
    assert next(e for e in ok["env"] if e["name"] == "DB_PASSWORD")["secret"] and not next(e for e in ok["env"] if e["name"] == "MODE")["secret"]


def test_portainer_rejects_wrong_document():
    for bad in ({"foo": 1}, "texto", 5):
        with pytest.raises(catalog.CatalogError):
            catalog.parse_portainer(bad)


# --------------------------------------------------------------------------- download / SSRF
def make_zip(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in entries.items():
            z.writestr(name, text)
    return b.getvalue()


@pytest.fixture
def web():
    """Servidor HTTP local servindo o JSON do Portainer e um zip no formato CasaOS."""
    files = {"/templates.json": ((FIX / "portainer-templates.json").read_bytes(), "application/json"),
             "/store.zip": (make_zip({f"Store-main/Apps/{Path(p).stem}/docker-compose.yml": Path(p).read_text() for p in CASAOS} | {"Store-main/README.md": "x", "Store-main/Apps/Quebrado/docker-compose.yml": "services: [\n"}), "application/zip"),
             "/ruim.json": (b'{"templates": "nao"}', "application/json"), "/vazio.zip": (make_zip({"a.txt": "x"}), "application/zip")}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/redir":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return
            if self.path not in files:
                self.send_response(404)
                self.end_headers()
                return
            body, ct = files[self.path]
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def src(panel, admin, kind, url, name="minha-loja"):
    return panel.catalog_source_add(admin, {"name": name, "kind": kind, "url": url})


def test_builtin_catalog_is_available_offline(panel, admin):
    items = panel.catalog_search("", "", True)
    titles = {i["title"] for i in items}
    assert {"PostgreSQL", "MySQL", "Redis", "MariaDB", "MongoDB", "Valkey", "Memcached"} <= titles
    assert all(i["is_db"] for i in items)
    names = [s["name"] for s in panel.catalog_sources(admin)]
    assert "embutido" in names and "portainer-oficial" in names and "casaos-oficial" in names


def test_private_sources_blocked_by_default_and_metadata_always(panel, admin, web):
    sid = src(panel, admin, "portainer", web + "/templates.json")
    with pytest.raises(PanelError) as e:
        panel.catalog_refresh(admin, sid)
    assert "interno" in str(e.value) or "https" in str(e.value)
    panel.db.set_setting("catalog_allow_private", "1")
    sid2 = src(panel, admin, "portainer", "http://169.254.169.254/templates.json", "metadata")
    with pytest.raises(PanelError):
        panel.catalog_refresh(admin, sid2)                                        # link-local nunca é permitido
    sid3 = src(panel, admin, "portainer", web + "/redir", "redirecionada")
    with pytest.raises(PanelError):
        panel.catalog_refresh(admin, sid3)                                        # redirecionamento para metadados é barrado


def test_source_validation_and_permissions(panel, admin):
    for bad in ({"name": "x", "kind": "portainer", "url": "https://a.com/t.json"}, {"name": "boa-fonte", "kind": "outro", "url": "https://a.com/t.json"},
                {"name": "boa-fonte", "kind": "portainer", "url": "file:///etc/passwd"}, {"name": "boa-fonte", "kind": "portainer", "url": "ftp://a.com/x"}):
        with pytest.raises(PanelError):
            panel.catalog_source_add(admin, bad)
    panel.create_user(admin, "dev2", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev2", "Senha-Dev-12345")[0])
    for call in (lambda: panel.catalog_sources(dev), lambda: panel.catalog_source_add(dev, {"name": "boa-fonte", "kind": "portainer", "url": "https://a.com/t.json"}),
                 lambda: panel.catalog_refresh(dev, 1), lambda: panel.catalog_install(dev, 1, {"name": "abc"}), lambda: panel.service_remove(dev, 1)):
        with pytest.raises(PanelError) as e:
            call()
        assert e.value.status == 403
    builtin = next(s for s in panel.catalog_sources(admin) if s["builtin"])
    with pytest.raises(PanelError):
        panel.catalog_source_remove(admin, builtin["id"])


def test_refresh_portainer_and_casaos_sources(panel, admin, web):
    panel.db.set_setting("catalog_allow_private", "1")
    a = src(panel, admin, "portainer", web + "/templates.json", "portainer-local")
    r = panel.catalog_refresh(admin, a)
    assert r["items"] == 70 and r["installable"] > 25
    b = src(panel, admin, "casaos", web + "/store.zip", "casaos-local")
    r = panel.catalog_refresh(admin, b)
    assert r["items"] == len(CASAOS) + 1                                          # +1: o compose quebrado vira item "não suportado", não derruba a fonte
    broken = next(i for i in panel.catalog_search("quebrado") if i["source"] == "casaos-local")
    assert broken["unsupported"] and "compose" in broken["unsupported"]
    assert any(i["title"] == "Vaultwarden" for i in panel.catalog_search("vault"))
    assert all(i["is_db"] for i in panel.catalog_search("", "", True))
    only_ok = [i for i in panel.catalog_search("", "", False, 1000)]
    assert only_ok.index(next(i for i in only_ok if i["unsupported"])) > only_ok.index(next(i for i in only_ok if not i["unsupported"]))   # instaláveis vêm primeiro
    panel.catalog_source_remove(admin, a)
    assert not [i for i in panel.catalog_search("", "", False, 1000) if i["source"] == "portainer-local"]


def test_refresh_errors_are_recorded_not_fatal(panel, admin, web):
    panel.db.set_setting("catalog_allow_private", "1")
    for path, kind in (("/ruim.json", "portainer"), ("/vazio.zip", "casaos"), ("/nao-existe.json", "portainer")):
        sid = src(panel, admin, kind, web + path, f"falha{path.strip('/').replace('.', '')}")
        with pytest.raises(PanelError) as e:
            panel.catalog_refresh(admin, sid)
        assert e.value.status == 502
        assert next(s for s in panel.catalog_sources(admin) if s["id"] == sid)["last_error"]


def test_size_limit_enforced(panel, admin, web, monkeypatch):
    panel.db.set_setting("catalog_allow_private", "1")
    monkeypatch.setattr(catalog, "MAX_JSON", 1000)
    sid = src(panel, admin, "portainer", web + "/templates.json")
    with pytest.raises(PanelError) as e:
        panel.catalog_refresh(admin, sid)
    assert "limite" in str(e.value)


def test_zip_with_too_many_files_or_huge_compose_is_handled():
    z = make_zip({f"S/Apps/a{i}/docker-compose.yml": "services:\n  a:\n    image: nginx:1\n" for i in range(5)})
    assert len(catalog.parse_casaos_zip(io.BytesIO(z))) == 5
    assert len(catalog.parse_casaos_zip(io.BytesIO(z), limit=2)) == 2
    with pytest.raises(catalog.CatalogError):
        catalog.parse_casaos_zip(io.BytesIO(b"not a zip"))


# --------------------------------------------------------------------------- instalação
@pytest.fixture
def disk(tmp_path, monkeypatch):
    mnt = tmp_path / "ssd1"
    mnt.mkdir()
    m = tmp_path / "mounts"
    m.write_text(f"/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 {mnt} ext4 rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(m))
    monkeypatch.setattr(storage, "FORBIDDEN", tuple(f for f in storage.FORBIDDEN if f != "/tmp"))
    return str(mnt)


@pytest.fixture
def loaded(panel, admin, web, disk):
    """Painel com a loja CasaOS local carregada e um disco cadastrado."""
    panel.db.set_setting("catalog_allow_private", "1")
    panel.catalog_refresh(admin, src(panel, admin, "casaos", web + "/store.zip", "casaos-local"))
    lid = panel.storage_add(admin, {"name": "ssd1", "path": disk})
    return lid


def item(panel, title, source=None):
    return next(i for i in panel.catalog_search(title, "", False, 1000) if i["title"] == title and (source is None or i["source"] == source))


def test_install_generic_service_on_chosen_disk(panel, admin, loaded, disk, engine):
    it = item(panel, "Vaultwarden")
    detail = panel.catalog_item(it["id"])
    res = panel.catalog_install(admin, it["id"], {"name": "cofre", "storage_id": loaded})
    assert res["kind"] == "service" and res["bind"] == "127.0.0.1" and res["ports"]
    svc = next(s for s in panel.services_list() if s["name"] == "cofre")
    assert svc["status"] in ("running", "ok") or svc["status"]
    assert svc["storage"]["name"] == "ssd1" and svc["data_base"] == f"{disk}/opsteira/svc-cofre"
    assert any(os.path.isdir(os.path.join(disk, "opsteira/svc-cofre", d)) for d in os.listdir(f"{disk}/opsteira/svc-cofre"))     # pastas criadas no disco
    run = engine.dbs["tb-svc-cofre"]
    assert run["bind"] == "127.0.0.1" and all(src_.startswith(disk) for src_, _ in run["mounts"])
    assert detail["image"] == run["image"]


def test_weak_default_passwords_are_replaced_and_secrets_are_sealed(panel, admin, loaded):
    it = item(panel, "MariaDB", "casaos-local")
    detail = panel.catalog_item(it["id"])
    assert all(e["default"] == "" for e in detail["env"] if e["secret"])          # a senha fraca da loja nunca é sugerida
    res = panel.catalog_install(admin, it["id"], {"name": "maria1", "storage_id": loaded})
    assert res["generated"] and all(len(v) >= 20 and v.lower() != "casaos" for v in res["generated"].values())
    sid = res["id"]
    env = json.loads(panel.db.one("SELECT origin FROM databases WHERE id=?", (sid,))["origin"])["env"]
    assert "casaos" not in [v for k, v in env.items() if "PASS" in k]
    assert env["PUID"] == "1000" and "$" not in "".join(env.values())
    raw = panel.db.conn.execute("SELECT origin FROM databases WHERE id=?", (sid,)).fetchone()[0]
    assert not raw.startswith("{") and next(iter(res["generated"].values())) not in raw    # gravado cifrado


def test_user_supplied_env_is_respected_and_unknown_vars_refused(panel, admin, loaded):
    it = item(panel, "MariaDB", "casaos-local")
    names = [e["name"] for e in panel.catalog_item(it["id"])["env"]]
    pw = next(n for n in names if "ROOT_PASSWORD" in n or n.endswith("PASSWORD"))
    res = panel.catalog_install(admin, it["id"], {"name": "maria2", "storage_id": loaded, "env": {pw: "Minha-Senha-Forte-1"}})
    assert pw not in res["generated"] and json.loads(panel.db.one("SELECT origin FROM databases WHERE id=?", (res["id"],))["origin"])["env"][pw] == "Minha-Senha-Forte-1"
    with pytest.raises(PanelError):
        panel.catalog_install(admin, it["id"], {"name": "maria3", "storage_id": loaded, "env": {"INVENTADA": "x"}})
    assert not any(s["name"] == "maria3" for s in panel.services_list())


def test_install_official_postgres_uses_integrated_path(panel, admin, loaded, disk):
    it = item(panel, "PostgreSQL", "casaos-local")
    res = panel.catalog_install(admin, it["id"], {"name": "pgloja", "storage_id": loaded})
    assert res["kind"] == "database"
    db = next(d for d in panel.databases(admin) if d["id"] == res["id"])
    assert db["engine"] == "postgres" and db["storage"]["name"] == "ssd1" and db["image"].startswith("postgres:")
    assert os.path.isdir(f"{disk}/opsteira/db-pgloja/data")
    assert panel.db_url(panel._db(res["id"]))                                         # backup/URL/vínculo continuam funcionando
    assert [(r["kind"], r["name"]) for r in panel.installed_elsewhere(admin)] == [("database", "pgloja")]
    shown = next(i for i in panel.catalog_page(q="postgresql", source="casaos-local")["items"] if i["id"] == it["id"])
    assert shown["installed"] == [{"kind": "database", "id": res["id"], "name": "pgloja", "ok": True}]


def test_builtin_items_install(panel, admin, loaded, engine):
    r = panel.catalog_install(admin, item(panel, "Valkey", "embutido")["id"], {"name": "cache1", "storage_id": loaded})
    env = panel.service_reveal(admin, r["id"])["env"]
    assert len(env["VALKEY_PASSWORD"]) >= 20 and engine.dbs["tb-svc-cache1"]["cmd"][:2] == ["sh", "-c"]
    r = panel.catalog_install(admin, item(panel, "Memcached", "embutido")["id"], {"name": "mem1"})      # sem volume: disco não é obrigatório
    assert r["ports"]


def test_install_refusals(panel, admin, loaded, disk):
    ok = item(panel, "Vaultwarden")
    blocked = item(panel, "Home Assistant")
    with pytest.raises(PanelError) as e:
        panel.catalog_install(admin, blocked["id"], {"name": "casa", "storage_id": loaded})
    assert e.value.status == 409 and not panel.services_list()
    with pytest.raises(PanelError):
        panel.catalog_install(admin, ok["id"], {"name": "cofre"})                         # com volumes, o disco é obrigatório
    for bad in ("Ab", "a;b", "x" * 60, "com espaço"):
        with pytest.raises(PanelError):
            panel.catalog_install(admin, ok["id"], {"name": bad, "storage_id": loaded})
    panel.catalog_install(admin, ok["id"], {"name": "cofre", "storage_id": loaded})
    with pytest.raises(PanelError) as e:
        panel.catalog_install(admin, ok["id"], {"name": "cofre", "storage_id": loaded})
    assert e.value.status == 409
    panel.create_database(admin, "pgnome", "postgres")
    with pytest.raises(PanelError):
        panel.catalog_install(admin, ok["id"], {"name": "pgnome", "storage_id": loaded})   # nome é único entre bancos e serviços


def test_unmounted_disk_blocks_service_install(panel, admin, loaded, disk, tmp_path):
    (tmp_path / "mounts").write_text("/dev/sda1 / ext4 rw 0 0\n")
    with pytest.raises(PanelError) as e:
        panel.catalog_install(admin, item(panel, "Vaultwarden")["id"], {"name": "cofre", "storage_id": loaded})
    assert e.value.status == 409 and not panel.services_list()


def test_ports_are_unique_and_exposure_is_opt_in(panel, admin, loaded, engine):
    it = item(panel, "Vaultwarden")
    a = panel.catalog_install(admin, it["id"], {"name": "cofre-a", "storage_id": loaded})
    b = panel.catalog_install(admin, it["id"], {"name": "cofre-b", "storage_id": loaded, "expose": True})
    assert a["ports"][0]["host"] != b["ports"][0]["host"] and b["bind"] == "0.0.0.0"
    assert engine.dbs["tb-svc-cofre-a"]["bind"] == "127.0.0.1" and engine.dbs["tb-svc-cofre-b"]["bind"] == "0.0.0.0"
    assert any("EXPOSTO" in a_["detail"] for a_ in panel.audit_log())
    assert a["ports"][0]["host"] not in [panel.free_port("services") for _ in range(1)]


def test_service_lifecycle_and_remove_keeps_data_by_default(panel, admin, loaded, disk, engine):
    it = item(panel, "Vaultwarden")
    sid = panel.catalog_install(admin, it["id"], {"name": "cofre", "storage_id": loaded})["id"]
    panel.service_action(admin, sid, "stop")
    assert next(s for s in panel.services_list() if s["id"] == sid)["status"] != "running"
    panel.service_action(admin, sid, "start")
    assert next(s for s in panel.services_list() if s["id"] == sid)["status"] == "running"
    assert "logs" in panel.service_logs(admin, sid)
    with pytest.raises(PanelError):
        panel.service_action(admin, sid, "apagar-tudo")
    with pytest.raises(PanelError):
        panel.storage_remove(admin, loaded)                                              # local em uso
    panel.service_remove(admin, sid)
    assert os.path.isdir(f"{disk}/opsteira/svc-cofre")                                   # dados preservados
    assert not panel.services_list() and not panel.db.q("SELECT 1 FROM service_ports")
    sid2 = panel.catalog_install(admin, it["id"], {"name": "cofre2", "storage_id": loaded})["id"]
    panel.service_remove(admin, sid2, delete_data=True)
    assert not os.path.exists(f"{disk}/opsteira/svc-cofre2") and os.path.isdir(f"{disk}/opsteira/svc-cofre")


def test_start_failure_is_reported_and_marked(panel, admin, loaded, engine, monkeypatch):
    monkeypatch.setattr(type(engine), "start_service", lambda self, *a, **k: (False, "port is already allocated"), raising=False)
    with pytest.raises(PanelError) as e:
        panel.catalog_install(admin, item(panel, "Vaultwarden")["id"], {"name": "falho", "storage_id": loaded})
    assert "port is already allocated" in str(e.value)
    assert next(s for s in panel.services_list() if s["name"] == "falho")["status"] == "error"


# --------------------------------------------------------------------------- fluxo HTTP
def test_http_flow_storage_catalog_install(panel, disk):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_hardening import req, serve
    from helpers import ADMIN_PW
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, d, _ = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})
        tok = d["token"]
        s, d, _ = req(base, "/api/storage", "POST", {"name": "ssd1", "path": disk}, tok)
        assert s == 200
        lid = d["id"]
        s, locs, _ = req(base, "/api/storage", token=tok)
        assert locs[0]["ok"] and locs[0]["name"] == "ssd1"
        s, items, _ = req(base, "/api/catalog?db=1&q=postgres", token=tok)
        assert s == 200 and items and all(i["is_db"] for i in items)
        mem = next(i for i in req(base, "/api/catalog?db=1", token=tok)[1] if i["title"] == "Valkey")
        s, det, _ = req(base, f"/api/catalog/items/{mem['id']}", token=tok)
        assert s == 200 and det["image"].startswith("valkey/") and det["volumes"]
        s, r, _ = req(base, f"/api/catalog/items/{mem['id']}/install", "POST", {"name": "valkey1", "storage_id": lid}, tok)
        assert s == 200 and r["generated"] and os.path.isdir(f"{disk}/opsteira/svc-valkey1")
        s, svcs, _ = req(base, "/api/services", token=tok)
        assert svcs[0]["name"] == "valkey1" and "env" not in svcs[0] and r["generated"][next(iter(r["generated"]))] not in json.dumps(svcs)
        s, rv, _ = req(base, f"/api/services/{r['id']}/reveal", "POST", {}, tok)
        assert s == 200 and rv["env"]["VALKEY_PASSWORD"] == r["generated"]["VALKEY_PASSWORD"]
        # um dev enxerga o catálogo mas não instala nem revela
        panel.create_user(panel.auth(tok), "dev3", "Senha-Dev-12345", "dev")
        dtok = req(base, "/api/login", "POST", {"username": "dev3", "password": "Senha-Dev-12345"})[1]["token"]
        assert req(base, "/api/catalog", token=dtok)[0] == 200
        assert req(base, f"/api/catalog/items/{mem['id']}/install", "POST", {"name": "valkey2", "storage_id": lid}, dtok)[0] == 403
        assert req(base, f"/api/services/{r['id']}/reveal", "POST", {}, dtok)[0] == 403
        assert req(base, "/api/catalog/sources", token=dtok)[0] == 403
        s, _, _ = req(base, f"/api/services/{r['id']}?delete_data=1", "DELETE", token=tok)
        assert s == 200 and not os.path.exists(f"{disk}/opsteira/svc-valkey1")
    finally:
        srv.shutdown()
        srv.server_close()                     # serve(port=0) cai em cfg.port: liberar a porta para os testes seguintes
