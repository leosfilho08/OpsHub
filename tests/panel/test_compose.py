"""Docker Compose como tipo de aplicação: regras de segurança (puras) e o ciclo de vida com o motor simulado."""
import json

import pytest

from helpers import deploy, new_app
from panel import compose
from panel.composeapp import release_id
from panel.composecli import ComposeCliMixin
from panel.engine_env import quoted_env_file

BASE = """services:
  web:
    build: ./web
    ports: ["8080:3000"]
    env_file: .env
    environment:
      SENHA: ${SENHA:?cadastre SENHA}
    volumes:
      - ./conf:/etc/app
      - ./uploads:/uploads
    depends_on:
      migrar: {condition: service_completed_successfully}
  migrar:
    image: redis:7-alpine
    command: ["true"]
  db:
    image: postgres:16.4
    ports: ["5432:5432"]
    volumes: ["dados:/var/lib/postgresql/data"]
volumes:
  dados:
"""
DOCKERFILE = "FROM node:22-alpine\nHEALTHCHECK CMD true\nUSER node\nCMD [\"node\"]\n"


@pytest.fixture
def crepo(repo):
    (repo.path / "web").mkdir()
    (repo.path / "conf").mkdir()
    repo.commit("compose", **{"docker-compose.yml": BASE, "web/Dockerfile": DOCKERFILE, "conf/app.conf": "a=1"})
    return repo


@pytest.fixture
def app(panel, admin, crepo):
    aid = new_app(panel, admin, crepo, name="loja", kind="compose")
    panel.set_env(admin, aid, [{"key": "SENHA", "value": "s$1\"x"}])
    return aid


def stage(d, name):
    return next(s for s in d["stages"] if s["name"] == name)


def build(services, tmp_path, main="web", **top):
    doc = {"services": services, **top}
    return compose.build_document(doc, slug="x", main=main, image="tb/x:1-abc", port=80, host_port=23000, env={"A": "b$c"}, root=tmp_path, files_dir=tmp_path / "files")


def refuse(services, tmp_path, **top):
    with pytest.raises(compose.ComposeError) as e:
        build(services, tmp_path, **top)
    return str(e.value)


# ------------------------------------------------------------------ regras
@pytest.mark.parametrize("opts,word", [
    ({"privileged": True}, "privileged"), ({"network_mode": "host"}, "network_mode"), ({"pid": "host"}, "pid"), ({"ipc": "host"}, "ipc"), ({"cap_add": ["SYS_ADMIN"]}, "SYS_ADMIN"),
    ({"cap_add": ["CAP_NET_ADMIN"]}, "NET_ADMIN"), ({"devices": ["/dev/sda"]}, "devices"), ({"security_opt": ["seccomp:unconfined"]}, "seccomp"), ({"userns_mode": "host"}, "userns_mode"),
    ({"cgroup_parent": "/"}, "cgroup_parent"), ({"sysctls": {"net.ipv4.ip_forward": "1"}}, "sysctls"), ({"volumes_from": ["outro"]}, "volumes_from"), ({"provider": {"type": "x"}}, "provider"),
    ({"network_mode": "container:tb-outra"}, "network_mode"), ({"opcao_nova": "x"}, "opcao_nova"), ({"volumes": [{"type": "bind", "source": "/var/run/docker.sock", "target": "/s"}]}, "docker.sock"),
    ({"volumes": [{"type": "bind", "source": "/", "target": "/h"}]}, "servidor"), ({"volumes": [{"type": "npipe", "source": "x", "target": "/h"}]}, "npipe"), ({"image": "--privileged"}, "imagem")])
def test_opcao_perigosa_e_recusada(tmp_path, opts, word):
    assert word in refuse({"web": {"image": "nginx:1.27", **opts}}, tmp_path)


def test_recusa_recursos_de_fora_do_compose(tmp_path):
    web = {"web": {"image": "nginx:1.27"}}
    assert "volume" in refuse(web, tmp_path, volumes={"v": {"external": True, "name": "tb-vol-outra-dados"}})
    assert "volume" in refuse(web, tmp_path, volumes={"v": {"driver_opts": {"device": "/etc", "o": "bind"}}})
    assert "rede" in refuse(web, tmp_path, networks={"n": {"external": True}})
    assert "fora do repositório" in refuse(web, tmp_path, secrets={"s": {"file": "/etc/shadow"}})


def test_atalho_para_fora_do_repositorio_e_recusado(tmp_path):
    (tmp_path / "atalho").symlink_to("/etc")
    assert "atalho" in refuse({"web": {"image": "nginx:1.27", "volumes": [{"type": "bind", "source": str(tmp_path / "atalho"), "target": "/x"}]}}, tmp_path)
    assert "fora do repositório" in refuse({"web": {"build": {"context": str(tmp_path / "atalho")}}}, tmp_path)


def test_todos_os_problemas_aparecem_de_uma_vez(tmp_path):
    msg = refuse({"web": {"image": "nginx:1.27", "privileged": True, "devices": ["x"]}, "db": {"image": "x", "pid": "host"}}, tmp_path)
    assert "privileged" in msg and "devices" in msg and "serviço db" in msg


@pytest.mark.parametrize("text", [
    "include:\n  - ../outro.yaml\nservices: {}\n", "\"include\" : [x]\nservices: {}\n", "  include: x\n  services: {}\n", "{include: [x], services: {}}\n", "--- {include: x}\n",
    "services:\n  a:\n    extends:\n      file: /x.yml\n      service: b\n", "services:\n  a:\n    extends: {service: b, file: x}\n", "services:\n  a:\n    extends: *fora\n", "? include\n: x\n",
    "\"\\x69nclude\": x\nservices: {}\n"])
def test_arquivo_que_le_outro_arquivo_e_recusado(text):
    with pytest.raises(compose.ComposeError):
        compose.check_source(text)


def test_arquivo_comum_passa_na_leitura():
    compose.check_source(BASE)
    compose.check_source("x-base: &base\n  restart: always\nservices:\n  a:\n    <<: *base\n    extends:\n      service: b\n    env_file: .env\n  include:\n    image: x\n")


def test_documento_final_isola_a_aplicacao(tmp_path):
    plan = build({"web": {"image": "nginx:1.27", "ports": [{"target": 80, "published": "80", "protocol": "tcp"}], "container_name": "tb-outra", "environment": {"A": "1", "B": "$$x"},
                          "labels": {"com.docker.compose.project": "tb-outra", "x": "y"}, "deploy": {"replicas": 3}},
                  "db": {"image": "postgres:16.4", "ports": [{"target": 5432, "published": "5432"}], "volumes": [{"type": "volume", "source": "dados", "target": "/d"}]}}, tmp_path,
                 volumes={"dados": {"name": "tb-vol-outra-dados"}})
    web, db = plan["doc"]["services"]["web"], plan["doc"]["services"]["db"]
    assert web["container_name"] == "tb-x" and db["container_name"] == "tb-x.db" and web["image"] == "tb/x:1-abc" and db["image"] == "postgres:16.4"
    assert web["ports"] == [{"host_ip": "127.0.0.1", "target": 80, "published": "23000", "protocol": "tcp"}] and "ports" not in db
    assert web["environment"] == {"A": "b$$c", "B": "$$x"} and "environment" not in db       # variáveis do painel só no principal, com $ protegido
    assert plan["doc"]["volumes"] == {"dados": {"name": "tb-vol-x-dados"}} and plan["volumes"] == [{"name": "dados", "path": "/d"}]
    assert web["labels"] == {"x": "y", "terabits.app": "x", "terabits.service": "web"} and web["security_opt"] == ["no-new-privileges:true"] == db["security_opt"]
    assert db["restart"] == "unless-stopped" and db["pids_limit"] == 512


def test_montagens_do_repositorio(tmp_path):
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "a").write_text("1")
    bind = lambda s, t: {"type": "bind", "source": str(tmp_path / s) if s else str(tmp_path), "target": t}  # noqa: E731
    svc = lambda: {"web": {"build": {"context": str(tmp_path)}, "volumes": [bind("", "/app"), bind("conf", "/c"), bind("dados", "/d")]}}  # noqa: E731
    p1, p2 = build(svc(), tmp_path), build(svc(), tmp_path)
    vols = p1["doc"]["services"]["web"]["volumes"]
    assert [v["type"] for v in vols] == ["bind", "volume"] and vols[0]["read_only"] and vols == p2["doc"]["services"]["web"]["volumes"]
    (tmp_path / "conf" / "a").write_text("2")
    assert build(svc(), tmp_path)["doc"]["services"]["web"]["volumes"][0]["source"] != vols[0]["source"]
    assert any("desenvolvimento" in n for n in p1["notes"])


def test_segredo_por_variavel_nao_usa_o_nome_original(tmp_path):
    p = compose.build_document({"services": {"web": {"image": "x:1", "secrets": [{"source": "s"}]}}, "secrets": {"s": {"environment": "DOCKER_HOST"}}}, slug="x", main="web", image="i:1", port=80, host_port=1,
                               env={"DOCKER_HOST": "tcp://fora"}, root=tmp_path, files_dir=tmp_path / "f")
    assert p["secret_env"] == {"TB_SECRET_0": "tcp://fora"} and p["doc"]["secrets"] == {"s": {"environment": "TB_SECRET_0"}}


def test_escolha_do_servico_principal():
    P = lambda *t: {"ports": [{"target": x} for x in t]}  # noqa: E731
    assert compose.pick_main({"a": {}, "b": P(80), "db": P(5432)}) == "b"
    assert compose.pick_main({"a": P(80), "b": P(3000)}, port=3000) == "b"
    assert compose.pick_main({"a": {"labels": {"terabits.main": "true"}}, "b": P(80)}) == "a"
    assert compose.pick_main({"a": P(80), "b": P(81)}, configured="a") == "a"
    for args in (({"a": P(80), "b": P(81)},), ({"a": {}, "b": {}},), ({"a": {}}, "x")):
        with pytest.raises(compose.ComposeError):
            compose.pick_main(*args)


def test_situacao_dos_servicos():
    s = [{"name": "web", "once": False}, {"name": "m", "once": True}]
    row = lambda n, st, code=0, h="": {"service": n, "state": st, "exit_code": code, "health": h}  # noqa: E731
    assert compose.progress(s, [row("web", "running"), row("m", "exited")]) == (["web", "m (concluído)"], [], [])
    assert compose.progress(s, [row("web", "running", h="starting"), row("m", "running")])[1] != []
    assert len(compose.progress(s, [row("web", "exited", 1), row("m", "exited", 2)])[2]) == 2
    assert compose.progress(s, [])[1] == ["web (não criado)", "m (não criado)"]


def test_ambiente_do_compose_nao_leva_segredos_do_painel(monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", "nao-pode-vazar")
    cli = ComposeCliMixin()
    cli._env = lambda: dict(__import__("os").environ)
    env = cli._compose_env()
    assert not any(k.startswith("PANEL_") for k in env) and env["COMPOSE_DISABLE_ENV_FILE"] == "1" and env["COMPOSE_EXPERIMENTAL_GIT_REMOTE"] == "0"


def test_arquivo_de_variaveis_do_compose_e_privado_e_escapado():
    with quoted_env_file({"A": 'a$b"c\\d'}) as p:
        import os
        assert os.stat(p).st_mode & 0o777 == 0o600 and open(p).read() == 'A="a\\$b\\"c\\\\d"\n'
    assert not os.path.exists(p)


# ------------------------------------------------------------------ ciclo de vida
def test_publica_todos_os_servicos(panel, admin, app, engine):
    d = deploy(panel, app)
    assert d["status"] == "success", [s["log"] for s in d["stages"] if s["status"] == "failed"]
    v = panel.app_view(panel.get_app(app))
    assert v["container_port"] == 3000 and {s["name"]: (s["main"], s["once"]) for s in v["compose_services"]} == {"web": (True, False), "migrar": (False, True), "db": (False, False)}
    assert {x["name"] for x in panel.volumes(app)} == {"dados", "uploads"}
    assert engine.containers["tb-loja"]["env"]["SENHA"] == 's$1"x' and engine.containers["tb-loja"]["env"]["APP_VERSION"] == d["commit_sha"][:7]
    assert "SENHA" not in engine.containers["tb-loja.db"]["env"]
    assert [s["status"] for s in panel.compose_status(app)["services"]] == ["ok"] * 3
    assert "web (principal)" in panel.app_logs(app) and "db" in panel.app_logs(app)
    panel.sample_once()
    s = panel.app_view(panel.get_app(app))["sample"]
    assert (s["up"], s["total"], s["cpu"]) == (2, 2, 3.0)


def test_nenhum_segredo_fica_gravado_nas_copias(panel, app):
    deploy(panel, app)
    for f in (panel.cfg.data_dir / "compose").rglob("*"):
        assert not f.is_file() or 's$1' not in f.read_text(errors="ignore"), f


def test_variavel_obrigatoria_ausente_explica(panel, admin, app):
    panel.set_env(admin, app, [], delete=["SENHA"])
    d = deploy(panel, app)
    assert d["status"] == "failed" and "cadastre SENHA" in stage(d, "preflight")["log"] and "não foi alterada" in d["note"]


def test_versao_quebrada_volta_sozinha_e_rollback(panel, admin, app, crepo, engine):
    one = deploy(panel, app)
    crepo.commit("quebra", **{"web/BREAK": "x"})
    d = deploy(panel, app)
    assert d["status"] == "failed" and "rollback automático" in d["note"]
    assert engine.containers["tb-loja"]["image"] == one["image"]
    crepo.commit("conserta", **{"web/BREAK": None})
    two = deploy(panel, app)
    assert two["status"] == "success" and engine.containers["tb-loja"]["image"] == two["image"]
    assert panel.rollback_plan(app, one["id"])["safe"]
    panel.start_rollback(admin, app, one["id"])
    assert panel.wait_idle(20) and engine.containers["tb-loja"]["image"] == one["image"]


def test_primeira_versao_quebrada_nao_deixa_nada(panel, app, crepo, engine):
    crepo.commit("quebra", **{"web/BREAK": "x"})
    assert deploy(panel, app)["status"] == "failed" and not [c for c in engine.containers if c.startswith("tb-loja")]


def test_servico_removido_do_arquivo_sai_do_ar(panel, app, crepo, engine):
    deploy(panel, app)
    crepo.commit("sem db", **{"docker-compose.yml": BASE.replace(BASE[BASE.index("  db:"):BASE.index("volumes:\n  dados")], "")})
    assert deploy(panel, app)["status"] == "success" and "tb-loja.db" not in engine.containers


def test_reinicio_aplica_variavel_e_reinicia_sem_mudanca(panel, admin, app, engine):
    deploy(panel, app)
    panel.set_env(admin, app, [{"key": "NOVA", "value": "1"}])
    panel.restart_app(admin, app)
    assert engine.containers["tb-loja"]["env"]["NOVA"] == "1" and ("restart", "tb-loja") not in engine.history
    panel.restart_app(admin, app)
    assert ("restart", "tb-loja") in engine.history


def test_limpeza_guarda_as_ultimas_versoes(panel, app, crepo, monkeypatch):
    monkeypatch.setattr("panel.composeapp.KEEP", 2)
    ids = []
    for i in range(4):
        crepo.commit(f"v{i}", **{"conf/app.conf": f"a={i}"})
        ids.append(deploy(panel, app)["id"])
    base = panel.compose_dir(panel.get_app(app))
    assert sorted(int(d.name) for d in base.iterdir() if d.name.isdigit()) == ids[-2:] and len(list((base / "files").iterdir())) == 2
    plan = panel.rollback_plan(app, ids[0])
    assert not plan["safe"]


def test_excluir_remove_containers_e_copias(panel, admin, app, engine):
    deploy(panel, app)
    base = panel.compose_dir(panel.get_app(app))
    panel.delete_app(admin, app)
    assert ("compose-down", "tb-loja") in engine.history and not base.exists() and not [c for c in engine.containers if "loja" in c]


def test_combinacoes_sem_sentido_sao_recusadas(panel, admin, crepo, app):
    E = panel.Error
    for bad in ({"replicas": 2}, {"release_command": "x"}, {"strategy": "canary"}, {"compose_file": "../x.yml"}, {"compose_service": "a b"}):
        with pytest.raises(E):
            panel.update_app(admin, app, bad)
    with pytest.raises(E):
        panel.start_scale(admin, app, replicas=2)
    with pytest.raises(E):
        panel.set_volumes(admin, app, [{"name": "a", "path": "/a"}])
    deploy(panel, app)
    with pytest.raises(E):
        panel.update_app(admin, app, {"kind": "web"})


def test_validacao_sem_deploy_nao_publica(panel, app, engine):
    panel.start_deploy("teste", app, "check")
    assert panel.wait_idle(20) and "tb-loja" not in engine.containers and panel.get_app(app)["container_port"] == 3000


def test_sem_plugin_do_compose_explica(panel, app, engine):
    engine.shared["no_compose"] = True
    assert "docker-compose-v2" in stage(deploy(panel, app), "preflight")["log"]


def test_projeto_modelo_publica(panel, admin):
    r = panel.starter_create(admin, "node-compose", {"name": "mural"})
    assert panel.wait_idle(20) and panel.deployment_view(r["deployment"])["status"] == "success"


def test_exportar_e_importar_mantem_o_tipo(panel, admin, app):
    deploy(panel, app)
    d = json.loads(json.dumps(panel.export_app(admin, app)))
    n = panel.import_app(admin, d, repo_url=panel.get_app(app)["repo_url"], name="copia")
    assert panel.get_app(n["id"])["kind"] == "compose" and not panel.volumes(n["id"])


def test_numero_da_versao_vem_da_imagem():
    assert release_id("tb/a:12-abc1234") == 12 and release_id("nginx:latest") == 0 and release_id("") == 0
