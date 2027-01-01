"""Tela Rede: redes do Docker, portas, faixas e domínios. O painel não deixa mexer no que ele cuida e avisa antes de cortar uma conexão."""
import json

import pytest

from helpers import deploy, new_app
from panel.enginenet import _ports, first_json
from panel.errors import PanelError
from panel.networks import uses


@pytest.fixture(autouse=True)
def quiet_host(panel):
    """Os testes não dependem do que está aberto na máquina de quem roda."""
    panel.listen_reader = lambda: []
    panel.process_reader = lambda: {}
    panel.routes_reader = lambda: []


def ext(engine, name, state="running", ports="", env=None, nets=("bridge",)):
    engine.ext[name] = {"image": "x:1", "state": state, "ports": ports, "env": env or {}}
    engine._nets()[("local", name)] = set(nets)


def service(panel, name="mural", port=16100, expose=0, cport=80):
    sid = panel.db.x("INSERT INTO services(name,title,image,container,env,mounts,status,expose) VALUES(?,?,?,?,'{}','[]','running',?)", (name, name.title(), "nginx", f"tb-svc-{name}", expose))
    panel.db.x("INSERT INTO service_ports(service_id,host_port,container_port) VALUES(?,?,?)", (sid, port, cport))
    panel._service_start(panel._svc(sid))
    return sid


def net(panel, name):
    return next(n for n in panel.networks_overview()["networks"] if n["name"] == name)


# ---------------------------------------------------------------- redes
def test_create_connect_disconnect_and_remove(panel, admin, engine):
    ext(engine, "legado")
    panel.network_create(admin, {"name": "integracao", "note": "Site antigo"})
    assert net(panel, "integracao")["removable"] and net(panel, "integracao")["about"] == "Site antigo"
    panel.network_connect(admin, "integracao", "legado")
    view = panel.network_view("integracao")
    assert [m["name"] for m in view["members"]] == ["legado"] and not view["removable"] and "legado" in view["keep_reason"]
    with pytest.raises(PanelError, match="em uso por legado"):
        panel.network_remove(admin, "integracao")
    panel.network_disconnect(admin, "integracao", "legado")
    panel.network_remove(admin, "integracao")
    assert all(n["name"] != "integracao" for n in panel.networks_overview()["networks"])
    assert [a["action"] for a in panel.audit_log()][:4] == ["rede.removida", "rede.desligada", "rede.ligada", "rede.criada"]


@pytest.mark.parametrize("name", ["tb-org-1", "bridge", "host", "A b", "x", "opsteira", "-a-", "--internal"])
def test_reserved_or_invalid_names_are_refused(panel, admin, name):
    with pytest.raises(PanelError):
        panel.network_create(admin, {"name": name})


@pytest.mark.parametrize("subnet,why", [("8.8.8.0/24", "privada"), ("10.0.0.0/8", "privada"), ("banana", "inválida"), ("172.17.5.0/24", "bate com"), ("192.168.0.0/24", "já usa")])
def test_bad_ranges_are_refused(panel, admin, subnet, why):
    import ipaddress
    panel.routes_reader = lambda: [ipaddress.ip_network("192.168.0.0/16")]
    with pytest.raises(PanelError, match=why):
        panel.network_create(admin, {"name": "nova", "subnet": subnet})


def test_full_address_pool_has_a_readable_message(panel, admin, engine):
    engine.shared["no_pools"] = True
    with pytest.raises(PanelError, match="faixas de endereço livres"):
        panel.network_create(admin, {"name": "nova"})


def test_panel_networks_cannot_be_touched(panel, admin, engine):
    ext(engine, "legado")
    panel.create_database(admin, "cache", "redis")
    for change in (lambda: panel.network_remove(admin, "opsteira"), lambda: panel.network_remove(admin, "bridge"),
                   lambda: panel.network_disconnect(admin, "opsteira", "tb-db-cache"), lambda: panel.network_connect(admin, "bridge", "tb-db-cache")):
        with pytest.raises(PanelError):
            change()
    panel.network_connect(admin, "opsteira", "legado")          # algo de fora pode entrar na comum, para alcançar um banco
    panel.network_disconnect(admin, "opsteira", "legado")


def test_warns_before_cutting_who_uses_whom(panel, admin, engine):
    panel.network_create(admin, {"name": "loja"})
    ext(engine, "site", env={"DB_URL": "mysql://u:p@banco:3306/x"}, nets=("bridge", "loja"))
    ext(engine, "banco", nets=("loja",))
    with pytest.raises(PanelError) as e:
        panel.network_disconnect(admin, "loja", "site")
    assert [(p["from"], p["to"]) for p in e.value.extra["problems"]] == [("site", "banco")] and "u:p" not in json.dumps(e.value.extra)
    with pytest.raises(PanelError) as e:
        panel.network_disconnect(admin, "loja", "banco")
    assert any("sem rede nenhuma" in p["text"] for p in e.value.extra["problems"])
    panel.network_disconnect(admin, "loja", "site", force=True)
    assert "loja" not in engine.container_networks("site")


def test_address_search_ignores_plain_words():
    assert uses(["REDIS=redis://cache:6379"], ["cache"]) and uses(["DB_HOST=cache"], ["cache"]) and uses(["X=http://u:p@cache/"], ["cache"])
    assert not uses(["POSTGRES_USER=postgres", "DB_NAME=postgres", "TXT=usa cachecol", "H=cache-2:80", "H=meu.cache:1"], ["postgres", "cache"])


def test_app_keeps_its_networks_after_a_new_deploy(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    assert deploy(panel, aid)["status"] == "success"
    panel.network_create(admin, {"name": "parceiros"})
    panel.network_connect(admin, "parceiros", "tb-demo-app")
    repo.commit("dois")
    assert deploy(panel, aid)["status"] == "success"
    assert engine.container_networks("tb-demo-app") == {"opsteira", "parceiros"}
    engine.shared["networks"].pop("parceiros")                  # alguém apagou pelo terminal: volta na próxima publicação
    engine._nets()[("local", "tb-demo-app")].discard("parceiros")
    assert net(panel, "opsteira") and panel.extra_networks("app", aid) == ["parceiros"]
    panel.delete_app(admin, aid)
    assert panel.db.q("SELECT * FROM network_links") == []


def test_service_and_database_keep_their_networks_when_recreated(panel, admin, engine):
    sid = service(panel)
    panel.create_database(admin, "cache", "redis")
    panel.network_create(admin, {"name": "parceiros"})
    for c in ("tb-svc-mural", "tb-db-cache"):
        panel.network_connect(admin, "parceiros", c)
    panel.service_expose(admin, sid, True)
    assert "parceiros" in engine.container_networks("tb-svc-mural")
    engine.stop("tb-db-cache")
    panel.database_action(admin, panel.databases(admin)[0]["id"], "start")
    assert "parceiros" in engine.container_networks("tb-db-cache")


def test_mixing_an_isolated_organization_asks_first(panel, admin, engine):
    ext(engine, "de-fora")
    ext(engine, "da-org", nets=("tb-org-7",))
    panel.network_create(admin, {"name": "ponte"})
    panel.network_connect(admin, "ponte", "da-org")
    with pytest.raises(PanelError) as e:
        panel.network_connect(admin, "ponte", "de-fora")
    assert e.value.extra["problems"]
    panel.network_connect(admin, "ponte", "de-fora", force=True)
    assert net(panel, "ponte")["mixes"] and not net(panel, "tb-org-7")["mixes"]


def test_host_network_and_proxy_cannot_be_connected(panel, admin, engine):
    ext(engine, "agente")
    engine.ext["agente"]["mode"] = "host"
    panel.network_create(admin, {"name": "nova"})
    with pytest.raises(PanelError, match="rede do próprio computador"):
        panel.network_connect(admin, "nova", "agente")


# ---------------------------------------------------------------- portas
def test_ports_say_who_uses_and_who_is_open(panel, admin, engine):
    service(panel, expose=1)
    panel.create_database(admin, "cache", "redis")
    dbport = panel.db.one("SELECT port FROM databases")["port"]
    panel.listen_reader = lambda: [("0.0.0.0", 631), ("127.0.0.1", 5432), ("0.0.0.0", 16100)]
    panel.process_reader = lambda: {5432: "postgres"}
    r = panel.ports_overview()
    by = {p["port"]: p for p in r["ports"]}
    assert by[16100]["kind"] == "service" and by[16100]["open"] and by[16100]["service_open"] is True
    assert by[dbport]["name"] == "cache" and not by[dbport]["open"]
    assert by[631]["guess"].startswith("impressoras") and by[5432]["name"] == "postgres" and not by[5432]["open"]
    assert r["open"] == 2 and r["conflicts"] == []
    panel.port_expected(admin, 631, True)
    assert next(p for p in panel.ports_overview()["ports"] if p["port"] == 631)["expected"] and panel.db.setting("allowed_ports") == "631"
    panel.port_expected(admin, 631, False)
    assert panel.db.setting("allowed_ports") == ""


def test_conflict_between_a_stopped_container_and_a_program(panel, admin, engine):
    sid = service(panel)
    engine.cstate["tb-svc-mural"] = "exited"
    assert panel.ports_overview()["conflicts"] == []
    panel.listen_reader = lambda: [("127.0.0.1", 16100)]
    c = panel.ports_overview()["conflicts"][0]
    assert c["port"] == 16100 and "Mural não consegue ligar" in c["text"] and c["services"][0]["id"] == sid
    panel.listen_reader = lambda: [("10.0.0.9", 16100)]          # outro endereço da mesma máquina: não disputa
    assert panel.ports_overview()["conflicts"] == []


def test_two_stopped_containers_wanting_the_same_port(panel, engine):
    ext(engine, "a", "exited", "0.0.0.0:8080->80/tcp")
    ext(engine, "b", "exited", "127.0.0.1:8080->80/tcp")
    ext(engine, "c", "exited", "0.0.0.0:8080->80/udp")
    c = panel.ports_overview()["conflicts"]
    assert len(c) == 1 and c[0]["names"] == ["a", "b"]


def test_change_a_service_port(panel, admin, engine):
    sid = service(panel)
    ext(engine, "ocupa", ports="0.0.0.0:16200->80/tcp")
    with pytest.raises(PanelError, match="ocupa"):
        panel.service_port(admin, sid, 16100, 16200)
    panel.service_port(admin, sid, 16100, 16300)
    assert engine.dbs["tb-svc-mural"]["port"] == 16300
    engine.start_service = lambda *a, **k: (False, "erro simulado")
    with pytest.raises(PanelError, match="ficou como estava"):
        panel.service_port(admin, sid, 16300, 16400)
    assert panel.services_list()[0]["ports"][0]["host_port"] == 16300


def test_ranges_apply_only_to_new_things(panel, admin):
    a = panel.create_database(admin, "primeiro", "redis")
    s = panel.port_settings()
    ranges = {r["key"]: [r["first"], r["last"]] for r in s["ranges"]}
    new = panel.port_settings_save(admin, {"ranges": {**ranges, "databases": [27100, 27200]}, "reserved": "27100, 27101"})
    assert new["reserved"] == [27100, 27101]
    b = panel.create_database(admin, "segundo", "redis")
    port = {d["id"]: d["port"] for d in panel.databases(admin)}
    assert 15000 <= port[a] < 17000 and 27102 <= port[b] <= 27200
    for bad in ([80, 200], [27200, 27100], [27100, 27105], ["x", 1]):
        with pytest.raises(PanelError):
            panel.port_settings_save(admin, {"ranges": {**ranges, "databases": bad}})


# ---------------------------------------------------------------- domínios
def test_domain_for_an_installed_service(panel, admin):
    sid = service(panel)
    panel.db.x("INSERT INTO service_ports(service_id,host_port,container_port) VALUES(?,?,?)", (sid, 16101, 9000))
    with pytest.raises(PanelError):
        panel.service_domain(admin, sid, "mural.exemplo.com.br", 1234)
    panel.service_domain(admin, sid, "mural.exemplo.com.br", 9000)
    assert panel.proxy_entries() == [{"domain": "mural.exemplo.com.br", "upstreams": ["tb-svc-mural:9000"], "health_path": ""}]
    d = panel.domains_overview()
    assert d["domains"][0]["domain"] == "mural.exemplo.com.br" and not d["free"] and not d["proxy"]["enabled"]
    panel.service_domain(admin, sid, "", None)
    assert panel.proxy_entries() == [] and panel.domains_overview()["free"][0]["name"] == "Mural"


def test_proxy_says_who_has_the_port_and_moves_when_it_changes(panel, admin, engine):
    ext(engine, "apache", ports="0.0.0.0:80->80/tcp")
    with pytest.raises(PanelError, match="porta 80 já está em uso por apache"):
        panel.proxy_configure(admin, True)
    assert not panel.proxy_status()["enabled"]
    panel.proxy_configure(admin, True, 8080, 8443)
    panel.proxy_configure(admin, True, 8081, 8443)
    assert engine.shared["proxy"]["ports"] == (8081, 8443)


# ---------------------------------------------------------------- acesso e leitura do Docker
def test_only_admins_change_and_no_value_leaks(panel, admin, engine):
    panel.create_user(admin, "leitor", "Pessoa-Teste-123", "dev")
    dev = panel.auth(panel.login("leitor", "Pessoa-Teste-123")[0])
    ext(engine, "legado", env={"SENHA": "valor-secreto"})
    for call in (lambda: panel.network_create(dev, {"name": "nova"}), lambda: panel.network_remove(dev, "x"), lambda: panel.network_connect(dev, "x", "legado"), lambda: panel.network_disconnect(dev, "bridge", "legado"),
                 lambda: panel.port_settings_save(dev, {}), lambda: panel.port_expected(dev, 1, True), lambda: panel.service_port(dev, 1, 1, 2), lambda: panel.service_domain(dev, 1, "", 0)):
        with pytest.raises(PanelError) as e:
            call()
        assert e.value.status == 403
    assert "valor-secreto" not in json.dumps([panel.networks_overview(), panel.network_view("bridge"), panel.ports_overview(), panel.domains_overview()])


def test_docker_output_is_read_even_when_a_container_vanishes():
    assert first_json('[{"Name": "/a"}]\nError: No such object: b') == [{"Name": "/a"}] and first_json("erro") == []
    c = {"NetworkSettings": {"Ports": {"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}, {"HostIp": "::", "HostPort": "8080"}], "9/udp": None}}, "HostConfig": {"PortBindings": {"80/tcp": [{"HostIp": "", "HostPort": "8081"}], "81/tcp": [{"HostPort": ""}]}}}
    assert [(p["ip"], p["host_port"]) for p in _ports(c, True)] == [("0.0.0.0", 8080)] and [p["host_port"] for p in _ports(c, False)] == [8081]
