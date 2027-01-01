"""O motor do Docker de verdade, com um `docker` de mentira: cópias, histórico do banco, arquivos, redes, Compose e testes das aplicações."""
import gzip
import io
import json
import tarfile
import time
from datetime import datetime, timezone

import pytest

from panel import enginetests, pkgcache
from panel.engine import DockerEngine
from panel.enginepitr import DEAD, HISTORY, READY, RECOVERING, SHORT


@pytest.fixture
def eng(docker):
    return DockerEngine("rede")


# ---------------------------------------------------------------------- cópia de volumes e pastas
def test_volume_copy_freezes_the_users_and_always_releases_them(eng, docker, tmp_path):
    docker.on(r"^ps -q .*status=running", "c1\nc2\n").on(r"^run .* czf ", b"\x1f\x8bconteudo")
    assert eng.backup_volume("dados", str(tmp_path), "v.tgz") == (True, "") and (tmp_path / "v.tgz").read_bytes() == b"\x1f\x8bconteudo"
    kinds = [x.split()[0] for x in docker.lines if x.split()[0] in ("pause", "run", "unpause")]
    assert kinds == ["pause", "run", "unpause", "unpause"] and docker.one(r"^run ").after("-v") == ["dados:/data:ro"] and docker.one(r"^run ").after("--network") == ["none"]
    docker.on(r"^run ", code=2, err="tar: erro").on(r"^unpause c1", code=1)
    assert eng.backup_volume("dados", str(tmp_path), "v.tgz") == (False, "tar: erro") and docker.lines[-1] == "unpause c2"


def test_volume_in_use_is_not_overwritten(eng, docker, tmp_path):
    (tmp_path / "v.tgz").write_bytes(b"copia")
    docker.on(r"^ps ", "banco\n")
    assert eng.restore_volume("dados", str(tmp_path), "v.tgz") == (False, "o volume está em uso por banco") and not docker.seen(r"^run ")
    docker.on(r"^ps ", "")
    assert eng.restore_volume("dados", str(tmp_path), "v.tgz")[0] and docker.one(r"^run ").given == b"copia"


def test_service_folders_go_in_one_file(eng, docker, tmp_path):
    mounts = [("/mnt/a", "/config"), ("vol", "/config/cache")]
    docker.on(r"^run .*tar czf", b"tudo")
    assert eng.backup_folders("svc", mounts, str(tmp_path / "s.tgz"))[0]
    run = docker.one(r"^run ")
    assert run.after("--mount") == ["type=bind,source=/mnt/a,target=/data/config,readonly"] and run.after("-v") == ["vol:/data/config_cache:ro"]
    assert run.args[-3:] == ['["/config", "/config/cache"]', "config", "config_cache"] and [x.split()[0] for x in docker.lines if "pause" in x] == ["pause", "unpause"]
    docker.on(r"^pause", code=1)                       # parado: não há o que congelar, nem o que soltar
    before = len(docker.seen(r"^unpause"))
    eng.backup_folders("svc", mounts, str(tmp_path / "s.tgz"))
    assert len(docker.seen(r"^unpause")) == before
    assert eng.restore_folders(mounts, str(tmp_path / "s.tgz"))[0] and docker.calls[-1].given == b"tudo" and docker.calls[-1].args[-2:] == ["config", "config_cache"]
    docker.on(r"--entrypoint du", "10\t/data/config\n3\t/data/outra\n")
    assert eng.folder_sizes(mounts) == {"/config": 10240}
    docker.on(r"--entrypoint du", code=1)
    assert eng.folder_sizes(mounts) == {}


def test_volumes_by_name(eng, docker):
    docker.on(r"^volume ls", "tb-loja-a\nx-tb-loja-\n")
    assert eng.volumes_with("tb-loja-") == ["tb-loja-a"]
    eng.remove_volume("tb-loja-a")
    assert docker.lines[-1] == "volume rm -f tb-loja-a"


def test_rehearsal_database_is_isolated_and_leaves_nothing(eng, docker):
    assert eng.start_trial("ensaio", "postgres:16", {"PW": "segredo-x"}, ["-c", "a=b"])[0]
    run = docker.one(r"^run ")
    assert docker.one(r"^network create --internal") and not run.after("-p") and run.vars == {"PW": "segredo-x"} and run.args[-3:] == ["postgres:16", "-c", "a=b"]
    docker.never_said("segredo-x")
    docker.on(r"^ps -aq", "x1\nx2\n")
    eng.drop_trial()
    assert "rm -f -v x1 x2" in docker.lines


def test_database_dump_and_restore(eng, docker, tmp_path):
    docker.on(r"^exec db pg_dump", b"linha\n" * 1000, err="aviso")
    dest = tmp_path / "d.gz"
    assert eng.dump_to_file("db", ["pg_dump"], dest) == (True, "aviso") and gzip.open(dest).read() == b"linha\n" * 1000
    docker.on(r"^exec db pg_dump", b"", err="senha errada", code=1)
    assert eng.dump_to_file("db", ["pg_dump"], tmp_path / "e.gz") == (False, "senha errada")
    with gzip.open(dest, "wb") as f:
        f.write(b"insert")
    docker.on(r"^exec -i db psql", "INSERT 1")
    assert eng.restore_from_file("db", ["psql"], dest) == (True, "INSERT 1") and docker.calls[-1].given == b"insert"
    (tmp_path / "ruim.gz").write_bytes(b"isto nao e gzip")
    ok, why = eng.restore_from_file("db", ["psql"], tmp_path / "ruim.gz")
    assert not ok and why


# ---------------------------------------------------------------------- voltar a um minuto exato
def test_history_is_turned_on_without_losing_the_image_options(eng, docker):
    docker.on(r"Config.Cmd", '["postgres","-c","shared_preload_libraries=vector"]')
    cmd = eng.history_command("pgvector")
    assert cmd[:3] == ["postgres", "-c", "shared_preload_libraries=vector"] and "archive_mode=on" in cmd and any(x.startswith("archive_command=") for x in cmd)
    for other in ('["sh"]', "null", ""):
        docker.on(r"Config.Cmd", other)
        assert eng.history_command("x")[0:2] == ["postgres", "-c"]
    assert eng.history_prepare("img", "/mnt/h", fresh=True)[0] and docker.calls[-1].args[-1] == "novo"


def test_full_copy_counts_only_when_it_ended(eng, docker):
    docker.on(r"pg_basebackup", "pronta 1700000000\n")
    assert eng.history_base("db", "app")[0] and docker.calls[-1].args[:4] == ["exec", "-u", "postgres", "db"]
    docker.on(r"pg_basebackup", "parou no meio")
    assert eng.history_base("db", "app") == (False, "parou no meio")
    assert eng.history_prune("db", 1700000000.9)[0] and docker.calls[-1].args[-1] == "1700000000"


def test_history_can_be_read_with_the_database_stopped(eng, docker):
    docker.on(r"^exec ", "300\n100\nnova.tmp\n12\n")
    assert eng.history_list("db", "img", "/h") == ([100, 300], 12288)
    docker.on(r"^exec ", code=1).on(r"^run ", "200\n8\n")
    assert eng.history_list("db", "img", "/h") == ([200], 8192) and docker.calls[-1].after("--mount") == [f"type=bind,source=/h,target={HISTORY},readonly"]
    docker.on(r"^run ", "ls: erro")
    assert eng.history_list("db", "img", "/h") is None


def test_history_health_size_and_flush(eng, docker):
    docker.on(r"pg_stat_archiver", "10 0\n").on(r"pg_database_size", "4096\n")
    assert eng.history_health("db", "u") == (10, 0) and eng.cluster_bytes("db", "u") == 4096
    docker.on(r"last_archived_wal", "000A\n").on(r"pg_switch_wal", "000B\n")
    assert eng.history_flush("db", "u", seconds=0.5) is False
    docker.on(r"last_archived_wal", "000B\n")
    assert eng.history_flush("db", "u", seconds=5) is True
    docker.on(r"^exec", code=1)
    assert eng.history_health("db", "u") is None and eng.cluster_bytes("db", "u") == 0 and eng.history_flush("db", "u") is False


def test_replay_never_touches_the_history(eng, docker):
    assert eng.history_replay("e", "img", {"POSTGRES_PASSWORD": "pw-h"}, "/h", 100, "2026-01-01 10:00:00+00")[0]
    run = docker.one(r"^run ")
    assert run.after("--mount") == [f"type=bind,source=/h,target={HISTORY},readonly"] and run.after("--network") == ["none"] and run.vars["POSTGRES_PASSWORD"] == "pw-h"
    assert "recovery_target_time=2026-01-01 10:00:00+00" in run.args and "archive_mode=off" in run.args
    eng.history_replay("e", "img", {}, "/h", 100)
    assert not [x for x in docker.calls[-1].args if x.startswith("recovery_target")]


@pytest.mark.parametrize("asked, status, logs, expected", [
    ("false 1700", "running", "", (READY, 1700)), ("true 0", "running", "", (RECOVERING, "")), ("", "running", "", (RECOVERING, "")),
    ("", "exited", "FATAL:  recovery ended before configured recovery target was reached", (SHORT, "recovery ended before configured recovery target was reached")),
    ("", "exited", "PANIC:  disco cheio", (DEAD, "disco cheio")), ("", "exited", "saiu", (DEAD, "saiu"))])
def test_state_of_the_rehearsal(eng, docker, asked, status, logs, expected):
    docker.on(r"State.Status", status).on(r"^logs", logs).on(r"^exec", asked, code=0 if asked else 1)
    assert eng.history_state("e", "u") == expected


# ---------------------------------------------------------------------- arquivos de um volume
def test_files_of_a_volume(eng, docker, tmp_path):
    docker.on(r"alpine:3.20 -c cd ", "41ed|4096|1700|./pasta\n81a4|12|1701|./a|b.txt\na1ff|3|1702|./atalho\nlixo\n")
    rows = eng.folder_list("vol", "x; rm -rf /")
    assert [(r["name"], r["dir"], r["link"], r["size"]) for r in rows] == [("pasta", True, False, 4096), ("a|b.txt", False, False, 12), ("atalho", False, True, 3)]
    assert docker.calls[-1].args[-1] == "/data/x; rm -rf /"            # um argumento só, nunca parte do comando
    docker.on(r"alpine:3.20 -c cd ", code=3)
    assert eng.folder_list("vol", "") is None
    docker.on(r"du -sk", "4\t/data/x\npasta\n")
    assert eng.path_size("vol", "x") == (4096, True)
    docker.on(r"du -sk", "4\t/data/x\n")
    assert eng.path_size("vol", "x") is None
    docker.on(r"exec cat", b"abc")
    assert eng.path_read("vol", "a.txt", str(tmp_path / "out"))[0] and (tmp_path / "out").read_bytes() == b"abc"


def test_file_upload_explains_the_refusal(eng, docker, tmp_path):
    (tmp_path / "in").write_bytes(b"novo")
    assert eng.path_write("vol", "", "a.txt", str(tmp_path / "in"), replace=True) == (True, "")
    assert docker.calls[-1].given == b"novo" and docker.calls[-1].args[-3:] == ["/data", "a.txt", "sim"]
    for code, why in ((3, "não existe mais"), (4, "uma pasta com esse nome"), (5, "um arquivo com esse nome")):
        docker.on(r"^run ", code=code, err=f"fim:{code}\n")
        ok, out = eng.path_write("vol", "", "a.txt", str(tmp_path / "in"))
        assert not ok and why in out
    docker.on(r"^run ", code=1, err="docker caiu")
    assert eng.path_write("vol", "", "a.txt", str(tmp_path / "in")) == (False, "docker caiu")


# ---------------------------------------------------------------------- redes
def test_networks_and_who_is_in_them(eng, docker):
    docker.on(r"^network ls", "n1\n").on(r"^network inspect n1", json.dumps([{"Name": "minha", "Driver": "bridge", "Internal": True, "IPAM": {"Config": [{"Subnet": "10.9.0.0/24"}, {}]}, "Labels": {"opsteira.custom": "1"}}]))
    assert eng.list_networks() == [{"name": "minha", "driver": "bridge", "internal": True, "subnets": ["10.9.0.0/24"], "project": "", "custom": True}]
    on = {"Id": "0123456789abcdef", "Name": "/a", "State": {"Status": "running"}, "Config": {"Image": "img", "Env": ["A=1"]}, "HostConfig": {"NetworkMode": "minha"},
          "NetworkSettings": {"Networks": {"minha": {"IPAddress": "10.9.0.2", "Aliases": ["loja", "0123456789ab"]}}, "Ports": {"80/tcp": [{"HostIp": "::", "HostPort": "8080"}, {"HostIp": "0.0.0.0", "HostPort": "8080"}], "53/udp": None}}}
    off = {"Id": "f", "Name": "/b", "State": {"Status": "exited"}, "HostConfig": {"PortBindings": {"53/udp": [{"HostIp": "127.0.0.1", "HostPort": "53"}]}}}
    docker.on(r"^ps -aq", "a b sumiu\n").on(r"^inspect a b sumiu", json.dumps([on, off]) + "\nError: No such object", code=1)
    a, b = eng.network_members()
    assert a["networks"] == {"minha": {"ip": "10.9.0.2", "aliases": ["loja"]}} and a["ports"] == [{"ip": "0.0.0.0", "host_port": 8080, "container_port": 80, "proto": "tcp"}]
    assert b["running"] is False and b["ports"] == [{"ip": "127.0.0.1", "host_port": 53, "container_port": 53, "proto": "udp"}]
    docker.on(r"^ps -aq|^network ls", code=1)
    assert eng.network_members() == [] and eng.list_networks() == []


def test_joining_a_network(eng, docker):
    assert eng.join_net("n", "a", ["loja"])[0] and docker.lines[-1] == "network connect --gw-priority -1 --alias loja n a"
    docker.on(r"gw-priority", code=1, err="unknown flag: --gw-priority")          # Docker antes do 28
    assert eng.join_net("n", "a", ["loja"])[0] and docker.lines[-1] == "network connect --alias loja n a"
    docker.on(r"^network connect", code=1, err="endpoint with name a already exists in network n")
    assert eng.join_net("n", "a")[0] and eng.connect_net("n", "a")[0]
    docker.on(r"^network connect", code=1, err="network n not found")
    assert eng.join_net("n", "a") == (False, "network n not found")


def test_creating_and_removing_networks(eng, docker):
    docker.on(r"^network inspect", code=1)
    eng.ensure_network()
    assert docker.lines[-1] == "network create rede" and eng.ensure_net("org")[0] and docker.lines[-1].startswith("network create --label ")
    assert eng.create_network("m", internal=True, subnet="10.1.0.0/24")[0] and docker.lines[-1] == "network create --label opsteira.custom=1 --internal --subnet 10.1.0.0/24 m"
    docker.on(r"^network rm", code=1, err="has active endpoints")
    assert eng.remove_net("m") == (False, "has active endpoints") and "network disconnect m tb-proxy" in docker.lines
    docker.on(r"^network disconnect", code=1, err="container a is not connected to network m")
    assert eng.disconnect_net("m", "a")[0]
    docker.on(r"json .NetworkSettings.Networks", '{"a":{},"b":{}}')
    assert eng.container_networks("x") == {"a", "b"}
    docker.on(r"json .NetworkSettings.Networks", "lixo")
    assert eng.container_networks("x") is None
    docker.on(r"^network inspect", "")
    before = len(docker.seen("^network create"))
    eng.ensure_network()
    assert eng.ensure_net("org") == (True, "") and len(docker.seen("^network create")) == before


# ---------------------------------------------------------------------- Docker Compose
def test_compose_reads_the_file_without_the_panel_secrets(eng, docker, tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", "senha-do-painel")
    (tmp_path / ".env").write_text("S=do-repositorio\n")
    docker.on(r"^compose .* config", '{"services":{}}', err='time="x" level=warning msg="The \\"A\\" variable is not set"\n')
    doc, warns = eng.compose_config("p", tmp_path, "c.yml", {"S": 'a"$b'}, env_files=[tmp_path / ".env"])
    call = docker.calls[-1]
    assert doc == {"services": {}} and warns == 'The "A" variable is not set' and call.vars["S"] == '"a\\"\\$b"'
    assert "PANEL_ADMIN_PASSWORD" not in call.env and call.env["COMPOSE_DISABLE_ENV_FILE"] == "1" and call.after("--env-file")[0] == str(tmp_path / ".env")
    docker.on(r"^compose .* config", code=15, err=f"level=warning msg=\"x\"\nerro em {tmp_path}/c.yml")
    assert eng.compose_config("p", tmp_path, "c.yml", {}, resolve=False) == (None, "erro em c.yml") and docker.calls[-1].args[-1] == "--no-env-resolution"


def test_compose_joins_the_panel_network_before_starting(eng, docker, tmp_path):
    docker.on(r"LoggingDriver", "local\n").on(r"^compose .* up ", "ok")
    assert eng.compose_up("p", tmp_path, {"services": {"web": {"image": "x"}}}, network="rede", main="p-web-1", env={"DOCKER_CONFIG": "/cfg"}) == (True, "ok")
    steps = [x for x in docker.calls if x.args[0] in ("compose", "network")]
    assert ["--no-start" in steps[0].args, steps[1].line, "--no-start" in steps[2].args] == [True, "network connect rede p-web-1", False]
    sent = json.loads(steps[0].given)
    assert sent["services"]["web"]["logging"] == {"driver": "local", "options": {"max-size": "20m", "max-file": "3"}} and steps[0].env["DOCKER_CONFIG"] == "/cfg"
    docker.on(r"^network connect", code=1, err="sem rede")
    ok, why = eng.compose_up("p", tmp_path, {"services": {}}, network="rede", main="p-web-1")
    assert not ok and "sem rede" in why and "--no-start" in docker.seen(r"^compose")[-1].args        # não ligou nada pela metade


def test_compose_state_and_removal(eng, docker, tmp_path):
    docker.on(r"ps -a --format json", '{"Service":"web","Name":"p-web-1","State":"running","Health":"healthy"}\nlixo\n[{"Service":"db","ExitCode":1}]\n')
    assert [(r["service"], r["state"], r["exit_code"]) for r in eng.compose_ps("p")] == [("web", "running", 0), ("db", "", 1)]
    docker.on(r"compose version", "v2.30.1\n")
    assert eng.compose_version() == "2.30.1" and eng.compose_down("p")[0] and "-v" not in docker.calls[-1].args and "--volumes" not in docker.calls[-1].args
    docker.on(r"working_dir=", "web|p-web-1|img:1\nlixo\n")
    assert eng.compose_here(tmp_path) == {"web": {"name": "p-web-1", "image": "img:1"}}
    docker.on(r"working_dir=.*service=web", "p-web-1\n")
    assert eng.compose_container(tmp_path, "web") == "p-web-1"
    docker.on(r" pull --quiet", code=1, err="sem internet")
    assert eng.compose_refresh(tmp_path, "c.yml", ["web"], {}) == (False, "sem internet") and not docker.seen(r" up -d --no-deps")
    docker.on(r" pull --quiet")
    assert eng.compose_refresh(tmp_path, "c.yml", ["web"], {})[0] and eng.compose_remove(tmp_path, "c.yml", {})[0]
    docker.on(r"^compose", wait=3)
    assert eng._compose(["ps"], 0.2) == (124, "", "tempo esgotado (0.2s): docker compose")


def test_small_readings(eng, docker, monkeypatch):
    docker.on(r"IPAM", "fd00::1\n172.17.0.1\n").on(r"Config.Env", "A=1\nAB=2=3\n").on(r"StartedAt", "2026-01-01\n")
    assert eng.bridge_address() == "172.17.0.1" and eng.container_env("c", "AB") == "2=3" and eng.container_env("c", "Z") == "" and eng.container_started("c") == "2026-01-01"
    monkeypatch.setenv("PATH", "/nada")
    assert eng._compose(["ps"], 5) == (127, "", "docker não encontrado no PATH") and eng.compose_ps("p") == [] and eng.compose_version() == ""


# ---------------------------------------------------------------------- testes das aplicações
def report(**files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, text in files.items():
            info = tarfile.TarInfo(f"tb-report/{name}.xml")
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text))
    return out.getvalue()


def code_file(folder, data):
    path = folder / "codigo.tar"
    path.write_bytes(data)
    return open(path, "rb")


def test_isolated_test_sees_a_copy_and_leaves_nothing(eng, docker, tmp_path):
    docker.on(r"^wait", "3\n").on(r"OOMKilled", "false\n").on(r"^logs", "linha 1\n", err="linha 2\n").on(r"^cp t1:", report(junit=b"<x/>"))
    with code_file(tmp_path, b"tar-do-codigo") as tar:
        code, log, files = eng.run_isolated("t1", "node", "npm test", {"SEGREDO": "valor-x"}, [tar], cache="loja")
    assert code == 3 and set(log.split("\n")) == {"linha 1", "linha 2"} and files == {"junit.xml": b"<x/>"}
    made = docker.one(r"^create ")
    assert made.vars["SEGREDO"] == "valor-x" and made.after("-v") == [f"{pkgcache.VOLUME}loja:{pkgcache.FOLDER}"] and made.after("--cap-drop") == ["ALL"] and made.args[-1] == "npm test"
    assert docker.one(r"^cp - t1:/").given == b"tar-do-codigo" and docker.lines[-1] == "rm -f -v t1"
    docker.never_said("valor-x")


def test_isolated_test_reaches_the_application_by_name(eng, docker):
    docker.on(r"^wait", "0\n").on(r"network inspect .*Containers", "app t2 ")
    assert eng.run_isolated("t2", "node", "x", {}, join="app")[0] == 0
    assert docker.one(r"^network connect .*--alias aplicacao t2 app") and docker.one(r"^create ").after("--network") == ["t2"] and docker.lines[-1] == "network rm t2"
    docker.on(r"^network connect", code=1, err="app parou")
    assert eng.run_isolated("t2", "node", "x", {}, join="app") == (125, "não foi possível criar a rede do teste", {}) and docker.lines[-1] == "network rm t2"


@pytest.mark.parametrize("wait, oom, expected", [("0\n", "true", -9), ("", "false", 125), ("1\n", "false", 1)])
def test_how_an_isolated_test_ended(eng, docker, wait, oom, expected):
    docker.on(r"^wait", wait).on(r"OOMKilled", oom)
    assert eng.run_isolated("t", "node", "x", {})[0] == expected


def test_isolated_test_that_takes_too_long_or_does_not_start(eng, docker, tmp_path):
    docker.on(r"^wait", wait=3)
    assert eng.run_isolated("t", "node", "x", {}, timeout=0.3)[0] == enginetests.TIMED_OUT and "kill t" in docker.lines and docker.lines[-1] == "rm -f -v t"
    docker.on(r"^cp - ", code=1, err="sem espaço")
    with code_file(tmp_path, b"x") as tar:
        assert eng.run_isolated("t", "node", "x", {}, [tar])[:2] == (125, "sem espaço") and len(docker.seen(r"^start ")) == 1
    docker.on(r"^create", code=1, err="imagem não existe")
    assert eng.run_isolated("t", "node", "x", {})[:2] == (125, "imagem não existe")


def test_stage_test_that_hangs_does_not_keep_its_container(eng, docker, tmp_path):
    docker.on(r"^run ", wait=3)
    ok, out = eng.run_tests("node", "npm test", str(tmp_path), "api", name="tb-x", timeout=0.3)
    assert not ok and "tempo esgotado" in out and docker.lines[-1] == "rm -f -v tb-x" and docker.one(r"^run ").after("-w") == ["/src/api"]


def test_old_packages_and_leftovers_are_cleaned(eng, docker):
    now = time.time()

    def made(days):
        return datetime.fromtimestamp(now - days * 86400, timezone.utc).isoformat()
    docker.on(r"^volume ls", "velho novo estranho\n").on(r"inspect .* velho", made(40)).on(r"inspect .* novo", made(2)).on(r"inspect .* estranho", "ontem")
    eng.old_packages(now)
    assert [x.line for x in docker.seen(r"^volume rm")] == ["volume rm velho"]
    docker.on(r"^ps -aq", "c1\n").on(r"^network ls", f"{enginetests.TESTS_NET}\nt9\n").on(r"^volume create", code=1)
    eng.clean_tests()
    assert "rm -f -v c1" in docker.lines and "network rm t9" in docker.lines and f"network rm {enginetests.TESTS_NET}" not in docker.lines
    eng.stop_test("t9")
    assert docker.lines[-1] == "kill t9" and eng._packages("loja") == []


def test_report_from_a_stranger_is_read_with_limits(monkeypatch):
    monkeypatch.setattr(enginetests, "REPORT_FILES", 2)
    monkeypatch.setattr(enginetests, "FILE_BYTES", 5)
    assert enginetests.read_report(report(a=b"grande demais", b=b"1", c=b"2", d=b"3")) == {"b.xml": b"1", "c.xml": b"2"} and enginetests.read_report(b"lixo") == {}
