"""Busca nos logs de todas as aplicações de uma vez."""
import os
import stat
import time

import pytest

from panel.engine import DockerEngine
from panel.errors import PanelError
from panel.logsearch import fold, split_line, stamp, words_of

from helpers import deploy, new_app

DEV = {"username": "dev", "role": "dev", "id": 5}


@pytest.fixture
def two_apps(panel, admin, repo, engine):
    ids = [new_app(panel, admin, repo, name=n) for n in ("loja", "fila")]
    for i in ids:
        deploy(panel, i)
    now = time.time()
    engine.write_log("tb-loja", "GET /pedidos 200", now - 7200)
    engine.write_log("tb-loja", "Conexão recusada pelo banco", now - 300)
    engine.write_log("tb-loja", "Error: pedido 42 sem total", now - 200)
    engine.write_log("tb-fila", "\x1b[31mconexao recusada\x1b[0m ao enviar pedido 42", now - 100)
    return ids


def texts(r):
    return [x["text"] for x in r["lines"]]


def test_finds_the_word_in_every_application(panel, two_apps):
    r = panel.logs_search(DEV, "CONEXAO recusada")
    assert texts(r) == ["conexao recusada ao enviar pedido 42", "Conexão recusada pelo banco"], "sem acento, sem cor e das mais novas às mais antigas"
    assert [(p["name"], p["total"]) for p in r["places"]] == [("fila", 1), ("loja", 1)] and r["total"] == 2 and r["searched"] == 2 and r["problems"] == []
    assert texts(panel.logs_search(DEV, '"pedido 42"', scope=two_apps[0])) == ["Error: pedido 42 sem total"]
    assert texts(panel.logs_search(DEV, "pedidos")) == [], "fora do período"
    assert texts(panel.logs_search(DEV, "pedidos", hours=3)) == ["GET /pedidos 200"]


def test_only_error_lines(panel, two_apps):
    assert texts(panel.logs_search(DEV, "", errors=True)) == ["Error: pedido 42 sem total"]
    with pytest.raises(PanelError, match="escreva o que procurar"):
        panel.logs_search(DEV, "  ")
    with pytest.raises(PanelError):
        panel.logs_search({"username": "v", "role": "viewer", "id": 6}, "x")
    with pytest.raises(PanelError, match="período"):
        panel.logs_search(DEV, "x", hours="abc")


def test_lines_around_a_result(panel, two_apps, engine):
    now = time.time()
    for i in range(40):
        engine.write_log("tb-fila", f"linha {i}", now - 90 + i)
    found = panel.logs_search(DEV, '"linha 20"')["lines"][0]
    r = panel.logs_around(DEV, found["container"], found["at"])
    got = [x["text"] for x in r["lines"]]
    assert got[0] == "linha 5" and got[-1] == "linha 35" and "linha 20" in got
    with pytest.raises(PanelError, match="não é do painel"):
        panel.logs_around(DEV, "container-de-outra-pessoa", now)


def test_previous_version_can_still_be_searched(panel, admin, two_apps, repo, engine):
    repo.commit("versão nova")
    deploy(panel, two_apps[0])
    assert engine.shared["logs"].get("tb-loja", []) == [], "o Docker apaga o log com o container"
    assert "Error: pedido 42 sem total" in texts(panel.logs_search(DEV, "pedido 42"))
    folder = panel.cfg.logs_dir / "apps" / "loja"
    kept = list(folder.glob("*.log.gz"))
    assert len(kept) == 1 and stat.S_IMODE(folder.stat().st_mode) == 0o700
    old = kept[0].with_name(f"tb-loja.{int(time.time()) - 9 * 86400:010d}.log.gz")
    old.write_bytes(kept[0].read_bytes())
    panel.kept_logs_cleanup()
    assert not old.exists() and kept[0].exists()
    panel.delete_app(admin, two_apps[0])
    assert not folder.exists()


def test_databases_services_and_scheduled_jobs(panel, admin, repo, engine):
    cron = new_app(panel, admin, repo, name="relatorio", kind="cron", schedule="0 3 * * *", run_command="node x.js")
    panel.db.x("INSERT INTO cron_runs(app_id,trigger,status,started_at,finished_at,log) VALUES(?,?,?,?,?,?)", (cron, "schedule", "success", time.time() - 60, time.time(), "inicio\n120 linhas geradas"))
    panel.create_database(admin, "pedidos-db", "postgres")
    engine.write_log("tb-db-pedidos-db", "FATAL: password authentication failed", time.time() - 10)
    assert texts(panel.logs_search(DEV, "linhas geradas")) == ["120 linhas geradas"]
    assert texts(panel.logs_search(DEV, "password")) == [], "sem pedir, só as aplicações"
    r = panel.logs_search(DEV, "password", scope="infra")
    assert r["places"][0]["kind"] == "database" and r["places"][0]["name"] == "pedidos-db"
    assert panel.logs_search(DEV, "password", scope="all")["total"] == 1
    panel.db.x("INSERT INTO services(name,image,container,env,created_at) VALUES('metabase','x','tb-svc-metabase','{}',0)")
    engine.dbs["tb-svc-metabase"] = {}
    engine.write_log("tb-svc-metabase", "senha trocada", time.time() - 5)
    assert panel.logs_search(DEV, "trocada", scope="all")["searched"] == 2 and panel.logs_search(DEV, "trocada", scope="all")["total"] == 0, "log de serviço é só para administradores"
    assert panel.logs_search(admin, "trocada", scope="all")["total"] == 1


def test_one_broken_place_does_not_hide_the_others(panel, two_apps, engine):
    engine.containers.pop("tb-loja")
    r = panel.logs_search(DEV, "recusada")
    assert r["total"] == 2 and r["problems"] == [{"name": "loja", "why": "o container não existe agora"}]


def test_only_the_newest_lines_come_but_all_are_counted(panel, two_apps, engine):
    now = time.time()
    for i in range(700):
        engine.write_log("tb-fila", f"repetida {i}", now - 60 + i / 100)
    r = panel.logs_search(DEV, "repetida")
    assert r["total"] == 700 and len(r["lines"]) == 500 and r["lines"][0]["text"] == "repetida 699"


def test_query_and_line_parsing():
    assert words_of('erro "não achei" X') == ["erro", "nao achei", "x"]
    assert fold("Ação CONCLUÍDA") == "acao concluida"
    assert stamp("2026-12-25T21:00:00.5Z") == stamp("2026-12-25T18:00:00.5-03:00")
    assert split_line("sem horário nenhum") == (None, "sem horário nenhum")


@pytest.fixture
def fake_docker(tmp_path, monkeypatch):
    def install(script):
        d = tmp_path / "bin"
        d.mkdir(exist_ok=True)
        (d / "docker").write_text("#!/bin/sh\n" + script)
        (d / "docker").chmod(0o755)
        monkeypatch.setenv("PATH", f"{d}:{os.environ['PATH']}")
        return DockerEngine()
    return install


def test_real_reader_stops_on_time_and_reports_failure(fake_docker):
    eng = fake_docker('echo "2026-12-25T21:00:00Z $*"; echo erro >&2; exec sleep 30\n')
    t0 = time.time()
    with eng.log_lines("tb-x", since=100, seconds=1) as (lines, state):
        got = list(lines)
    assert got[0].endswith("logs --timestamps --since 100 tb-x") and got[1] == "erro" and state["cut"] and time.time() - t0 < 5
    eng = fake_docker('echo "Error: No such container: tb-x"; exit 1\n')
    with eng.log_lines("tb-x") as (lines, state):
        list(lines)
    assert "No such container" in state["error"] and not state["cut"]
    # quem para de ler no meio não deixa processo para trás
    eng = fake_docker("yes 2026-12-25T21:00:00Z x\n")
    with eng.log_lines("tb-x") as (lines, state):
        assert next(lines)


def test_container_logs_have_a_size_limit(fake_docker, monkeypatch):
    eng = fake_docker('echo json-file\n')
    assert eng._log_args() == ["--log-opt", "max-size=20m", "--log-opt", "max-file=3"]
    assert eng._with_log_limit({"db": {"image": "x"}}) == {"db": {"image": "x", "logging": {"driver": "json-file", "options": {"max-size": "20m", "max-file": "3"}}}}
    other = fake_docker('echo journald\n')
    assert other._log_args() == [] and other._with_log_limit({"db": {}}) == {"db": {}}
    monkeypatch.setattr(DockerEngine, "log_max", "")
    assert fake_docker('echo json-file\n')._log_args() == []
