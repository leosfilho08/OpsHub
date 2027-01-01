"""O motor do Docker de verdade, com um `docker` de mentira: construir, enviar, baixar e conferir imagens."""
import json
import os
import stat

import pytest

from panel import halt, progress
from panel.engine import TRIVY_IMAGE, DockerEngine
from panel.imagepull import friendly
from panel.stackbase import GENERATED

SHA = "sha256:" + "a" * 64


@pytest.fixture
def eng(docker):
    return DockerEngine("rede")


def tool(docker_folder, name, text):
    path = docker_folder / name
    path.write_text("#!/bin/sh\n" + text)
    path.chmod(0o755)


@pytest.fixture
def bin_(docker, tmp_path, monkeypatch):
    """Uma pasta no PATH para outras ferramentas (cosign, syft)."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH'].split(os.pathsep)[0]}{os.pathsep}/usr/bin{os.pathsep}/bin")
    return folder


# ---------------------------------------------------------------------- construir
def test_build_sends_every_choice(eng, docker, tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text("FROM node\n")
    docker.on(r"^(--config \S+ )?build ", "x" * 7000 + "fim")
    ok, out = eng.build("tb/loja:1", tmp_path, df, {"A": "1", "B": "com espaço"}, config="/cfg", cache_ref="reg/loja:buildcache", target="final")
    b = docker.one(r" build ")
    assert ok and len(out) == 6000 and out.endswith("fim")
    assert b.args[:3] == ["--config", "/cfg", "build"] and b.args[-1] == str(tmp_path) and b.after("-f") == [str(df)] and b.after("--target") == ["final"] and b.after("--cache-from") == ["reg/loja:buildcache"]
    assert b.after("--build-arg") == ["BUILDKIT_INLINE_CACHE=1", "A=1", "B=com espaço"]
    docker.on(r"build", code=1, err="erro na linha 3")
    assert eng.build("tb/loja:1", tmp_path, df, {}) == (False, "erro na linha 3")


def test_generated_dockerfile_gets_the_package_cache_and_leaves_no_copy(eng, docker, tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text(GENERATED + "\nFROM node\nRUN npm ci\n")
    (tmp_path / "Dockerfile.dockerignore").write_text("node_modules\n")
    used = {}

    def look(call):
        path = call.after("-f")[0]
        used.update(path=path, text=open(path).read(), ignore=open(path + ".dockerignore").read())
        return ""
    docker.on(r"^build ", look)
    assert eng.build("tb/loja:1", tmp_path, df, {})[0]
    assert "--mount=type=cache,id=opsteira-loja-npm" in used["text"] and used["ignore"] == "node_modules\n" and used["path"] != str(df)
    assert not os.path.exists(os.path.dirname(used["path"])) and "--mount" not in df.read_text()
    docker.on(r"buildx version", code=1)                     # sem BuildKit, o arquivo vai como está
    docker.on(r"^build ")
    eng.build("tb/loja:1", tmp_path, df, {})
    assert docker.calls[-1].after("-f") == [str(df)]
    assert eng._with_packages(tmp_path / "nao-existe", "tb/loja:1") is None


# ---------------------------------------------------------------------- registry
def test_registry_password_never_reaches_the_command_line(eng, docker):
    docker.on(r" login ", err="unauthorized: senha-do-registry recusada", code=1)
    ok, out = eng.login_registry("ghcr.io", "ana", "senha-do-registry", "/cfg")
    assert not ok and "senha-do-registry" not in out and "***" in out
    assert docker.calls[0].given == b"senha-do-registry" and docker.calls[0].args == ["--config", "/cfg", "login", "ghcr.io", "-u", "ana", "--password-stdin"]
    docker.never_said("senha-do-registry")


def test_push_leaves_no_extra_tag(eng, docker):
    assert eng.push_as("tb/a:1", "reg/a:1", config="/cfg") == (True, "")
    assert docker.lines == ["tag tb/a:1 reg/a:1", "--config /cfg push --quiet reg/a:1", "rmi reg/a:1"]
    docker.on(r" push|^push", code=1, err="denied")
    assert eng.push_as("tb/a:1", "reg/a:1") == (False, "denied") and docker.lines[-1] == "rmi reg/a:1"
    assert eng.push_cache("tb/a:1", "reg/a:buildcache") == (False, "denied")
    docker.on(r"^tag", code=1, err="No such image")
    assert eng.push_as("tb/a:1", "reg/a:1") == (False, "No such image") and eng.push_cache("tb/a:1", "x") == (False, "No such image") and eng.tag("a", "b") is False


def test_image_here_or_in_the_registry(eng, docker):
    assert eng.image_available("img") == (True, "presente localmente")
    docker.on(r"image inspect", code=1)
    assert eng.image_available("img") == (True, "encontrada no registry")
    docker.on(r"manifest inspect", code=1, err="manifest unknown")
    assert eng.image_available("img") == (False, "manifest unknown")


def test_only_images_docker_denies_are_missing(eng, docker):
    assert eng.images_present([]) == set() and eng.images_present(["a:1", "a:1", "b:1"]) == {"a:1", "b:1"} and docker.calls[-1].args[-2:] == ["a:1", "b:1"]
    docker.on(r"RepoTags", '["a:1"]\n', err="Error: No such image: b:1\n", code=1)
    docker.on(r"image inspect c@x$", "[]")
    assert eng.images_present(["a:1", "b:1", "c@x"]) == {"a:1", "c@x"}


def test_what_an_image_is_inside(eng, docker):
    docker.on(r"image inspect img$", json.dumps([{"RootFS": {"Layers": ["l1"]}, "Config": {"Cmd": ["node"], "User": "", "Labels": {"x": "1"}}}]))
    assert eng.image_fingerprint("img") == {"layers": ["l1"], "Cmd": ["node"]}
    for answer in ("[]", "não é json", '[{"RootFS": null}]'):
        docker.on(r"image inspect img$", answer)
        assert eng.image_fingerprint("img") is None
    docker.on(r"\{\{\.Id\}\}", SHA + "\n").on(r"\{\{\.Image\}\}", SHA + "\n").on(r"RepoDigests", f"reg/a@sha256:{'b' * 64}\n")
    assert eng.image_id("img") == SHA and eng.container_image("c") == SHA and eng.container_digests("c") == {SHA, "sha256:" + "b" * 64}
    docker.on(r".", code=1)
    assert eng.image_id("img") is None and eng.container_image("c") == "" and eng.container_digests("c") == set()


def test_registry_digest_without_downloading(eng, docker):
    docker.on(r"imagetools", f"aviso qualquer\n{SHA}\n")
    assert eng.remote_digest("a:1") == SHA
    docker.on(r"imagetools", "sha256:curto")
    assert eng.remote_digest("a:1") == ""


# ---------------------------------------------------------------------- baixar
def layer(n, text):
    return f"{n:012x}: {text}\r\n"


def test_download_tells_how_far_it_is(eng, docker):
    docker.on(r"^pull ", layer(1, "Pulling fs layer") + layer(1, "Downloading [=>  ]  5MB/10MB") + layer(1, "Pull complete") + layer(2, "Already exists") + "Status: Downloaded newer image\n")
    seen = []
    ok, out = eng.pull_progress("redis:7", seen.append)
    assert ok and "Downloaded newer image" in out and seen[-1]["fraction"] == 1.0 and seen[-1]["layers_done"] == 1 and seen[-1]["total"] == 10_000_000


def test_download_tries_again_only_when_it_may_help(eng, docker, monkeypatch):
    monkeypatch.setattr("panel.imagepull.time.sleep", lambda s: None)
    docker.on(r"^pull ", "feito\n").on(r"^pull ", "connection reset by peer\n", code=1, times=2)
    assert eng.pull_progress("a:1")[0] and len(docker.calls) == 3
    docker.on(r"^pull ", "manifest unknown\n", code=1)
    assert eng.pull_progress("a:1") == (False, "manifest unknown") and len(docker.calls) == 4


def test_download_stops_when_asked_or_when_it_hangs(eng, docker):
    docker.on(r"^pull ", wait=20)
    assert eng.pull_progress("a:1", stop=lambda: True, attempts=1) == (False, "cancelado")
    assert eng.pull_progress("a:1", attempts=1, idle=0.3) == (False, "timeout: o download parou de andar")


def test_pull_inside_a_stage_is_visible_and_can_be_cancelled(eng, docker):
    docker.on(r"^pull ", "ok\n")
    assert eng.pull("a:1") == (True, "ok") and docker.lines == ["pull --quiet a:1"]
    said = []
    with progress.heard(said.append):
        assert eng.pull("a:1", config="/cfg")[0]
    assert said[0] == "Baixando a imagem a:1" and docker.lines[-1] == "--config /cfg pull a:1"
    docker.on(r"pull ", wait=20)
    stop = halt.Stop()
    with progress.heard(lambda text: stop.ask("ana")), halt.bound(stop), pytest.raises(halt.Cancelled):
        eng.pull("a:1")


def test_two_deploys_wait_for_the_same_download(eng):
    import threading
    go, runs = threading.Event(), []

    def work():
        runs.append(1)
        progress.say("Baixando: 10%")
        go.wait(5)
        return True, "pronto"
    said, notes = [], []
    first = eng.errand("lista", work)
    assert eng.errand("lista", work) is first
    with progress.heard(lambda t: (said.append(t), go.set()), notes.append):
        assert eng.bring("lista", "a lista", work) == (True, "pronto")
    assert runs == [1] and "Baixando: 10%" in said
    slow = threading.Event()
    assert eng.bring("outra", "a lista", lambda: slow.wait(5) and (True, ""), wait=0.1) == (False, "timeout: a lista ainda está baixando")
    slow.set()

    def broken():
        raise OSError("sem rede")
    assert eng.bring("quebrada", "x", broken) == (False, "sem rede")


def test_reasons_in_plain_words():
    assert "disco do Docker está cheio" in friendly("write /x: no space left on device") and friendly("") == "o Docker não disse o motivo" and friendly("algo novo") == "algo novo"


# ---------------------------------------------------------------------- outro servidor
def test_image_goes_to_another_server_without_a_registry(eng, docker):
    far = eng.for_server({"name": "vm", "ssh_user": "u", "host": "h", "ssh_port": 22})
    docker.on(r"^save", b"\x00\x01conteudo").on(r"^load", "Loaded image: a:1")
    assert eng.push_image_to("a:1", eng) == (True, "mesmo servidor") and docker.calls == []
    assert eng.push_image_to("a:1", far) == (True, "Loaded image: a:1")
    load, save = docker.one(r"^load"), docker.one(r"^save a:1")
    assert load.given == b"\x00\x01conteudo" and load.env["DOCKER_HOST"] == "ssh://u@h:22" and "DOCKER_HOST" not in save.env
    docker.on(r"^save", code=1, err="No such image")
    ok, out = eng.push_image_to("a:1", far)
    assert not ok and "No such image" in out


def test_image_to_another_server_without_docker(eng, docker, monkeypatch):
    far = eng.for_server({"name": "vm", "ssh_user": "u", "host": "h", "ssh_port": 22})
    monkeypatch.setenv("PATH", "/nada")
    assert eng.push_image_to("a:1", far) == (False, "docker não encontrado no PATH")


def test_first_connection_to_a_server(eng, bin_, tmp_path):
    tool(bin_, "ssh", f'echo "$@" >> {tmp_path}/ssh.txt\n')
    tool(bin_, "ssh-keygen", 'echo "$@" | grep -q "\\[h\\]:2222" && echo "256 SHA256:abc h (ED25519)"\n')
    assert eng.trust_host("h", "u", 2222) == "SHA256:abc" and eng.trust_host("h", "u", 22) == ""
    line = (tmp_path / "ssh.txt").read_text().splitlines()[0]
    assert "BatchMode=yes" in line and line.endswith("-p 2222 -l u -- h true")        # o endereço nunca é lido como opção
    assert eng.host_usage({"ssh_port": 22, "ssh_user": "u", "host": "h"}) is None


# ---------------------------------------------------------------------- assinatura e lista de componentes
def test_the_signature_checked_is_of_the_copy_that_will_run(eng, docker, bin_, tmp_path):
    assert eng.cosign_verify("a:1", "/k.pub") == (False, "cosign não instalado", False)
    tool(bin_, "cosign", f'echo "$DOCKER_CONFIG $@" >> {tmp_path}/c.txt\ncase "$*" in *insecure*) exit 0;; esac\nexit 1\n')
    docker.on(r"RepoDigests", f"outra/x@sha256:{'c' * 64}\nreg:5000/loja@{SHA}\n")
    ok, why, ran = eng.cosign_verify("reg:5000/loja:1", "/k.pub", config="/cfg")
    assert ok and ran and "sem registro público" in why and "aaaaaaaaaaaa" in why
    first = (tmp_path / "c.txt").read_text().splitlines()[0]
    assert first == f"/cfg verify --key /k.pub reg:5000/loja@{SHA}"
    tool(bin_, "cosign", "exit 0\n")
    assert "com registro público" in eng.cosign_verify("reg:5000/loja:1", "/k.pub")[1]
    for said, text in (("Error: no signatures found", "a imagem não foi assinada"), ("WARNING: x\\nError: error during command execution: coisa nova", "coisa nova")):
        tool(bin_, "cosign", f'printf "{said}\\n"; exit 1\n')
        assert eng.cosign_verify(f"reg/a@{SHA}", "/k.pub") == (False, text, True)
    docker.on(r"RepoDigests", "\n")
    ok, why, ran = eng.cosign_verify("tb/a:1", "/k.pub")
    assert not ok and ran and "só existe nesta máquina" in why


def test_component_list_uses_what_is_installed(eng, docker, bin_):
    docker.on(r"^run .*cyclonedx", 'aviso\n{"bomFormat":"CycloneDX"}')
    assert eng.sbom_image("a:1") == ('{"bomFormat":"CycloneDX"}', "trivy") and TRIVY_IMAGE in docker.calls[-1].args
    tool(bin_, "syft", "echo '{\"a\":1}'\n")
    assert eng.sbom_image("a:1") == ('{"a":1}\n', "syft")
    (bin_ / "syft").unlink()
    docker.on(r"image inspect", code=1)
    assert eng.sbom_image("a:1") == (None, "")


def test_secrets_file_is_only_readable_by_the_panel():
    from panel.engine_env import env_file, quoted_env_file
    with env_file({"A": 'x "$1'}) as path:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and open(path).read() == 'A=x "$1\n'
    assert not os.path.exists(path)
    with quoted_env_file({"A": 'x "$1\\'}) as path:
        assert open(path).read() == 'A="x \\"\\$1\\\\"\n'
