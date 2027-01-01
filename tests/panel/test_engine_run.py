"""O motor do Docker de verdade, com um `docker` de mentira: ligar, parar e olhar containers."""
import json
import time

import pytest

from panel import halt
from panel.engine import DockerEngine, _to_mb
from panel.errors import PanelError

HARD = ["--security-opt", "no-new-privileges", "--cap-drop", "ALL", "--cap-add", "NET_BIND_SERVICE"]


@pytest.fixture
def eng(docker):
    return DockerEngine("rede")


def has(args, part):
    return any(args[i:i + len(part)] == part for i in range(len(args)))


# ---------------------------------------------------------------------- ligar uma aplicação
def test_start_is_hardened_and_hides_the_secrets(eng, docker):
    docker.on(r"image inspect .*Entrypoint", 'null ["node","app.js"]').on(r"^run ", "abc123\n")
    ok, out = eng.start("tb-loja-1", "tb/loja:1", {"SENHA": "s3gr3do $x"}, 20001, 3000, labels={"opsteira.app": "loja"}, volumes=[("dados", "/data")], command="node 'meu app.js'")
    assert ok and out == "abc123"
    run = docker.one(r"^run ")
    assert run.vars == {"SENHA": "s3gr3do $x"}
    docker.never_said("s3gr3do")
    assert has(run.args, HARD) and "--init" in run.args and run.after("--memory") == ["512m"] and run.after("--pids-limit") == ["512"]
    assert run.after("-p") == ["127.0.0.1:20001:3000"] and run.after("-v") == ["dados:/data"] and run.after("--network") == ["rede"] and run.after("--label") == ["opsteira.app=loja"]
    assert run.args[-3:] == ["tb/loja:1", "node", "meu app.js"]
    # o container anterior com o mesmo nome recebe o pedido para encerrar antes de sair
    assert docker.lines[:2] == ["stop -t 10 tb-loja-1", "rm -f tb-loja-1"]


@pytest.mark.parametrize("entry", ['["/sbin/tini","--"] null', '["/init"] null', 'null ["/usr/lib/systemd/systemd"]'])
def test_an_image_with_its_own_init_stays_the_first_process(eng, docker, entry):
    docker.on(r"image inspect", entry)
    eng.start("a", "img", {}, 1, 1)
    assert "--init" not in docker.one(r"^run ").args


def test_start_with_the_hardening_chosen_for_the_app(eng, docker):
    eng.start("a", "img", {}, 1, None, hardened=False, runtime={"read_only": True, "tmpfs": ["/run"], "seccomp_path": "/s.json", "apparmor": "perfil", "user": "1000", "pids_limit": 99, "network": "org-1"})
    run = docker.one(r"^run ")
    assert "--read-only" in run.args and [t.split(":")[0] for t in run.after("--tmpfs")] == ["/run", "/tmp"]
    assert run.after("--security-opt") == ["seccomp=/s.json", "apparmor=perfil"] and run.after("--user") == ["1000"] and run.after("--pids-limit") == ["99"] and run.after("--network") == ["org-1"]
    assert not run.after("-p") and "--cap-drop" not in run.args


def test_start_joins_the_other_networks_before_the_app_runs(eng, docker):
    docker.on(r"network connect .* perdida ", err="network perdida not found", code=1)
    ok, out = eng.start("a", "img", {"K": "v"}, 1, 1, runtime={"extra_networks": ["bancos", "perdida"]})
    lines = [x for x in docker.lines if x.split()[0] in ("create", "network", "start", "run")]
    assert [x.split()[0] for x in lines] == ["create", "network", "network", "start"]
    assert ok and "não consegui ligar à rede perdida" in out and "bancos" not in out


def test_start_that_docker_refuses(eng, docker):
    docker.on(r"^run ", code=125, err="port is already allocated")
    assert eng.start("a", "img", {}, 1, 1) == (False, "port is already allocated")
    docker.on(r"^create ", code=1, err="no such image")
    assert eng.start("a", "img", {}, 1, 1, runtime={"extra_networks": ["x"]}) == (False, "no such image")
    assert not docker.seen(r"^start |^network connect")


def test_log_limit_only_where_docker_accepts_it(eng, docker):
    docker.on(r"LoggingDriver", "json-file\n")
    eng.start("a", "img", {}, 1, 1)
    assert docker.one(r"^run ").after("--log-opt") == ["max-size=20m", "max-file=3"]
    docker.on(r"LoggingDriver", "journald\n")
    other = DockerEngine("rede")
    other.start("b", "img", {}, 1, 1)
    assert not docker.one(r"^run .*--name b ").after("--log-opt")


# ---------------------------------------------------------------------- comando antes da publicação
def test_release_command_runs_isolated_and_explains_lack_of_memory(eng, docker):
    docker.on(r"^run ", "migrou")
    assert eng.run_release("img", "npm run migrate && echo ok", {"DB": "senha-do-banco"}, volumes=[("v", "/v")], runtime={"extra_networks": ["n2"]}, memory="256m") == (True, "migrou")
    run = docker.one(r"^run ")
    assert run.after("--network") == ["rede", "n2"] and run.after("--cap-drop") == ["ALL"] and run.args[-3:] == ["img", "-c", "npm run migrate && echo ok"] and run.vars == {"DB": "senha-do-banco"}
    docker.never_said("senha-do-banco")
    docker.on(r"^run ", code=137)
    ok, out = eng.run_release("img", "x", {}, memory="256m")
    assert not ok and "passou do limite de 256m" in out
    assert "limite" not in eng.run_release("img", "x", {})[1]


# ---------------------------------------------------------------------- quando o próprio comando falha
def test_docker_missing_or_too_slow(eng, docker, monkeypatch):
    docker.on(r"^info", wait=3)
    assert eng._run(["info", "x"], timeout=0.2) == (124, "tempo esgotado (0.2s): docker info x")
    monkeypatch.setenv("PATH", "/nada")
    assert eng._run(["info"]) == (127, "docker não encontrado no PATH")
    assert eng.available() == (False, "docker não encontrado no PATH")


def test_cancelling_the_deploy_stops_the_build(eng, docker, tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    docker.on(r"^build ", wait=20)
    stop, start = halt.Stop(), time.monotonic()
    import threading
    threading.Timer(0.5, stop.ask, ["ana"]).start()
    with halt.bound(stop), pytest.raises(halt.Cancelled, match="ana"):
        eng.build("img", tmp_path, tmp_path / "Dockerfile", {})
    assert time.monotonic() - start < 10


def test_another_server_uses_its_own_address(eng, docker, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://errado")
    far = eng.for_server({"name": "vm", "ssh_user": "u", "host": "10.0.0.5", "ssh_port": 2222})
    assert eng.for_server({"name": "vm", "ssh_user": "u", "host": "10.0.0.5", "ssh_port": 2222}) is far and eng.for_server(None) is eng
    eng.status("a")
    far.status("a")
    assert [c.env.get("DOCKER_HOST") for c in docker.calls] == [None, "ssh://u@10.0.0.5:2222"]
    assert eng.for_server({"name": "k", "kind": "kubernetes", "host": "", "ssh_user": "", "ssh_port": 0}).kind == "kubernetes"


# ---------------------------------------------------------------------- estado
def test_status_and_what_happened_to_a_container(eng, docker):
    docker.on(r"State.Status", "running\n")
    assert eng.status("a") == "running"
    docker.on(r"^ps -a ", "a\trunning\nb\texited\nlixo\n")
    assert eng.statuses() == {"a": "running", "b": "exited"}
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 50))
    docker.on(r"RestartCount", f"running|0|false|2|{since}.123Z\n")
    fate = eng.fate("a")
    assert 49 <= fate.pop("up") < 60 and fate == {"status": "running", "exit": 0, "oom": False, "restarts": 2}
    docker.on(r"RestartCount", "exited|137|true|4|sem-data\n")
    assert eng.fate("a") == {"status": "exited", "exit": 137, "oom": True, "restarts": 4, "up": 0}
    docker.on(r".", code=1, err="No such object")
    assert eng.status("a") == "absent" and eng.statuses() is None and eng.fate("a")["status"] == "absent"


def test_health_check_still_running(eng, docker):
    docker.on(r"State.Health", "starting\n")
    assert eng.warming("a")
    docker.on(r"State.Health", "healthy\n")
    assert not eng.warming("a")


def test_who_uses_a_volume_is_never_guessed(eng, docker):
    docker.on(r"volume=dados", "banco\napp\n")
    assert eng.volume_users("dados") == ["banco", "app"]
    docker.on(r"volume=dados", code=1, err="daemon parado")
    with pytest.raises(PanelError, match="daemon parado"):
        eng.volume_users("dados")


@pytest.mark.parametrize("call, line", [
    (lambda e: e.halt("a"), "stop -t 30 a"), (lambda e: e.resume("a"), "start a"), (lambda e: e.restart("a"), "restart a"),
    (lambda e: e.cp_from("a", "/x", "/tmp/y"), "cp a:/x /tmp/y"), (lambda e: e.cp_to("a", "/tmp/y", "/x"), "cp /tmp/y a:/x"),
    (lambda e: e.container_action("a", "stop"), "stop -t 20 a"), (lambda e: e.container_action("a", "remove"), "rm -f a"),
    (lambda e: e.container_update("a", "256m", 0.5, "always"), "update --memory 256m --memory-swap 256m --cpus 0.5 --restart always a")])
def test_simple_requests_report_what_docker_said(eng, docker, call, line):
    docker.on(r".", "feito\n")
    assert call(eng) == (True, "feito")
    docker.on(r".", code=1, err="não deu\n")
    assert call(eng) == (False, "não deu")
    assert docker.lines == [line, line]


def test_exec_passes_the_input_and_keeps_the_answer(eng, docker):
    docker.on(r"^exec", "1 linha\n")
    assert eng.exec("db", ["psql"], input_="select 1") == (True, "1 linha\n")
    assert docker.calls[0].line == "exec -i db psql" and docker.calls[0].given == b"select 1"
    eng.exec("db", ["ls"])
    assert docker.calls[1].line == "exec db ls"
    argv, env = eng.terminal_command("db")
    assert argv[:3] == ["docker", "exec", "-it"] and "db" in argv and "DOCKER_HOST" not in env


def test_limits_and_logs(eng, docker):
    docker.on(r"NanoCpus", "268435456|500000000|always\n").on(r"^logs", "linha", err=" erro")
    assert eng.container_limits("a") == {"memory_mb": 256, "cpus": 0.5, "restart": "always"} and eng.logs("a", 5) == "linha erro"
    docker.on(r".", code=1, err="sumiu")
    assert eng.container_limits("a") == {"memory_mb": 0, "cpus": 0, "restart": ""} and eng.logs("a") == "(sem logs: sumiu)"


def test_ports_and_containers_of_the_machine(eng, docker):
    docker.on(r"\.Ports", "a\t0.0.0.0:8080->80/tcp, [::]:8080->80/tcp, 53/udp\nb\t127.0.0.1:5432->5432/tcp\nc\t\n")
    assert [(p["name"], p["ip"], p["host_port"], p["container_port"]) for p in eng.published_ports()] == [("a", "0.0.0.0", 8080, 80), ("a", "::", 8080, 80), ("b", "127.0.0.1", 5432, 5432)]
    row = {"Names": "a,apelido", "ID": "0123456789abcdef", "Image": "img", "State": "running", "Status": "Up", "Ports": "", "CreatedAt": "hoje", "Labels": "x=1,y=a=b,solto"}
    docker.on(r"--no-trunc", json.dumps(row) + "\nnão é json\n")
    assert eng.list_containers() == [{"name": "a", "id": "0123456789ab", "image": "img", "state": "running", "status": "Up", "ports": "", "created": "hoje", "labels": {"x": "1", "y": "a=b"}}]
    docker.on(r".", code=1)
    assert eng.published_ports() == [] and eng.list_containers() == []


def test_consumption_through_the_command(eng, docker):
    docker.on(r"^context", "tcp://longe\n")
    docker.on(r"^stats", '{"Name":"a","CPUPerc":"12.5%","MemUsage":"1.5GiB / 8GiB"}\nlixo\n{"Name":"b","CPUPerc":"0%","MemUsage":"512KiB / 8GiB"}\n')
    assert eng.stats() == {"a": (12.5, 1536.0), "b": (0.0, 0.5)}
    docker.on(r"^stats", code=1)
    assert eng.stats() == {}
    assert _to_mb("x GiB") == 0.0 and _to_mb("7") == 0.0 and _to_mb("1048576B") == 1.0


def test_real_settings_of_the_containers(eng, docker):
    c = {"Name": "/a", "Image": "sha256:1", "RestartCount": 3, "Config": {"Image": "img", "User": "node"}, "State": {"Running": True, "OOMKilled": True}, "Mounts": [{"Source": "/s"}],
         "HostConfig": {"Privileged": True, "CapAdd": ["SYS_ADMIN"], "NetworkMode": "host"}, "NetworkSettings": {"Networks": {"z": {}, "b": {}}}}
    docker.on(r"^inspect --type container a falta", json.dumps([c]) + "\nError: No such container: falta", code=1)
    got = eng.inspect_runtimes(["a", "falta"])
    assert list(got) == ["a"] and got["a"]["privileged"] and got["a"]["cap_add"] == ["SYS_ADMIN"] and got["a"]["networks"] == ["b", "z"] and got["a"]["mounts"] == ["/s"] and got["a"]["oom_killed"]
    assert eng.inspect_runtimes([]) == {} and eng.inspect_runtime("falta") is None
    docker.on(r"^info", '{"Driver":"overlay2"}')
    assert eng.daemon_info() == {"Driver": "overlay2"}
    docker.on(r"^info", "não é json")
    assert eng.daemon_info() is None


def test_names_inside_a_database_volume(eng, docker):
    docker.on(r"--entrypoint ls", "PG_VERSION\nbase\n")
    assert eng.data_names("vol", "postgres:16") == ["PG_VERSION", "base"]
    assert "-v vol:/dados" in docker.calls[0].line and docker.calls[0].after("--network") == ["none"]
    docker.on(r"--entrypoint ls", code=1)
    assert eng.data_names("vol", "postgres:16") is None


# ---------------------------------------------------------------------- bancos, serviços e pastas
def test_database_and_catalog_service(eng, docker):
    docker.on(r"^run ", "id\n")
    assert eng.start_db("db", "postgres:16", {"POSTGRES_PASSWORD": "pw-secreta"}, "vol", "/var/lib/postgresql/data", 25432, 5432, command=["-c", "x=1"], extra=[("/mnt/hist", "/hist")]) == (True, "id")
    db = docker.one(r"--name db ")
    assert db.after("-v") == ["vol:/var/lib/postgresql/data"] and db.after("--mount") == ["type=bind,source=/mnt/hist,target=/hist"] and db.after("-p") == ["127.0.0.1:25432:5432"]
    assert db.vars == {"POSTGRES_PASSWORD": "pw-secreta"} and db.args[-3:] == ["postgres:16", "-c", "x=1"]
    docker.never_said("pw-secreta")
    assert eng.start_service("svc", "jellyfin", {}, [(8096, 8096, "tcp"), (7359, 7359, "udp")], [("/mnt/a", "/config")], bind="0.0.0.0")[0]
    svc = docker.one(r"--name svc ")
    assert svc.after("-p") == ["0.0.0.0:8096:8096/tcp", "0.0.0.0:7359:7359/udp"] and "no-new-privileges" in svc.args and "--privileged" not in svc.args
    # o antigo sai antes, senão o nome estaria ocupado
    assert docker.lines[0] == "rm -f db"


def test_folders_are_created_for_the_user_of_the_image(eng, docker):
    docker.on(r"Config.User", "app:app\n")
    assert eng.ensure_dirs("/mnt/d", ["opsteira/svc-a/1-config"], "img") == (True, "")
    run = docker.one(r"^run ")
    assert run.after("--mount") == ["type=bind,source=/mnt/d,target=/b"] and run.args[-2:] == ["app:app", "/b/opsteira/svc-a/1-config"]
    docker.on(r"Config.User", "0:0\n")                                  # roda como root: um mkdir simples basta
    eng.ensure_dirs("/mnt/d", ["x"], "img2")
    assert docker.one(r"^run .*img2").after("--entrypoint") == ["mkdir"]
    docker.on(r"Config.User", "app; rm -rf /\n")                        # um nome estranho nunca vira argumento
    eng.ensure_dirs("/mnt/d", ["x"], "img3")
    docker.never_said("rm -rf /")


def test_folder_helper_tries_a_second_image(eng, docker):
    docker.on(r"^run .* sem-shell ", code=127, err="mkdir: not found")
    assert eng.ensure_dirs("/mnt/d", ["x"], "sem-shell") == (True, "") and docker.seen(r"alpine:3 ")
    docker.on(r"^run ", code=1, err="disco cheio")
    assert eng.ensure_dirs("/mnt/d", ["x"]) == (False, "disco cheio")


def test_only_folders_of_the_panel_can_be_removed_or_copied(eng, docker):
    for rel in ("", "..", "opsteira/../etc", "/etc", "home"):
        assert eng.remove_dirs("/mnt/d", rel) == (False, "caminho recusado") and eng.copy_dir("/mnt/d", "/mnt/e", rel) == (False, "caminho recusado")
    assert docker.calls == []
    assert eng.remove_dirs("/mnt/d", "opsteira/svc-a") == (True, "") and docker.one(r"^run ").args[-2:] == ["-rf", "/b/opsteira/svc-a"]


def test_folder_copy_retries_only_when_the_image_has_no_shell(eng, docker):
    docker.on(r"^run .* pelada ", code=127)
    assert eng.copy_dir("/mnt/d", "/mnt/e", "opsteira/svc-a", "pelada")[0] and docker.calls[-1].after("--mount") == ["type=bind,source=/mnt/d,target=/a,readonly", "type=bind,source=/mnt/e,target=/b"]
    docker.on(r"^run ", code=9, err="já existe uma pasta")
    before = len(docker.calls)
    assert eng.copy_dir("/mnt/d", "/mnt/e", "opsteira/svc-a", "img") == (False, "já existe uma pasta") and len(docker.calls) == before + 1


def test_protected_folder(eng, docker):
    docker.on(r"image inspect", code=1)
    assert eng.create_folder("/mnt/x", 1000, 1000) == (True, "") and docker.one(r"^pull ")
    run = docker.one(r"^run ")
    assert run.after("--cap-drop") == ["ALL"] and run.after("--cap-add") == ["CHOWN", "FOWNER"] and run.args[-1] == "1000:1000"
    docker.on(r"^pull", code=1, err="sem internet")
    assert eng.create_folder("/mnt/x", 1, 1) == (False, "sem internet") and len(docker.seen(r"^run ")) == 1


# ---------------------------------------------------------------------- proxy e túnel
def test_proxy_is_started_once_and_reloaded(eng, docker):
    docker.on(r"State.Status", code=1)
    assert eng.ensure_proxy("/d/Caddyfile", 80, 443)[0]
    run = docker.one(r"^run ")
    assert run.after("-p") == ["80:80", "443:443"] and "tb-caddy-data:/data" in run.after("-v")
    docker.on(r"State.Status", "running")
    assert eng.ensure_proxy("/d/Caddyfile", 80, 443) == (True, "já em execução") and len(docker.seen(r"^run ")) == 1
    docker.on(r"caddy reload", code=1, err="Caddyfile:3 erro")
    assert eng.reload_proxy() == (False, "Caddyfile:3 erro")
    docker.on(r"caddy version", "v2.8.4\n")
    assert eng.proxy_version() == "v2.8.4"
    eng.remove_proxy()
    eng.remove_tunnel()
    assert docker.lines[-2:] == ["rm -f tb-proxy", "rm -f tb-tunel"]


def test_tunnel_and_password_keep_the_secret_out_of_the_command(eng, docker):
    assert eng.ensure_tunnel("token-do-tunel")[0]
    run = docker.one(r"^run ")
    assert run.vars == {"TUNNEL_TOKEN": "token-do-tunel"} and "--read-only" in run.args and not run.after("-p")
    digest = "$2a$14$" + "a" * 53
    docker.on(r"hash-password", f"{digest}\n")
    assert eng.hash_password("minha-senha") == digest and docker.calls[-1].given == b"minha-senha\n"
    docker.on(r"hash-password", "algo inesperado")
    assert eng.hash_password("minha-senha") == ""
    docker.never_said("token-do-tunel")
    docker.never_said("minha-senha")


def test_proxy_log_continues_where_it_stopped(eng, docker):
    docker.on(r" stat ", "77 1000\n").on(r"tail -c", b"linhas")
    assert eng.read_proxy_log("/l", None, 300) == (b"linhas", (77, 700))
    assert "tail -c +701 \"$0\" | head -c 300" in docker.calls[-1].line
    assert eng.read_proxy_log("/l", (77, 1000), 300) == (b"", (77, 1000))
    assert eng.read_proxy_log("/l", (77, 900), 300)[1] == (77, 900)
    assert eng.read_proxy_log("/l", (12, 900), 5000)[1] == (77, 0)        # o arquivo foi trocado: lê o novo desde o começo
    docker.on(r"tail -c", code=1)
    assert eng.read_proxy_log("/l", None, 300) == (b"", None)
    docker.on(r" stat ", code=1)
    assert eng.read_proxy_log("/l", None, 300) == (b"", None)
