"""O motor sozinho com Docker de verdade: registry, ações da tela Containers, consumo, redes, arquivos e pastas de outro dono."""
import json
import subprocess
import time

import pytest

from conftest import docker, in_box

IDLE = ["sh", "-c", "trap 'exit 0' TERM; echo pronto; sleep 9999 & wait"]


@pytest.fixture
def engine(panel):
    return panel.engine


@pytest.fixture
def box(engine, tag, ports):
    name = f"caixa-{tag}"
    ok, out = engine.start_service(name, "busybox:1.36", {"COR": "azul"}, [(ports + 1500, 8000, "tcp")], [], IDLE)
    assert ok, out
    return name


def test_image_goes_to_a_registry_and_comes_back(engine, tag, ports, tmp_path):
    host = f"localhost:{ports + 1501}"
    docker("run", "-d", "--name", f"registry-{tag}", "-p", f"127.0.0.1:{ports + 1501}:5000", "registry:2")
    (tmp_path / "Dockerfile").write_text(f"FROM busybox:1.36\nRUN echo {tag} > /marca\n")
    image, ref, config = f"tb/caixa-{tag}:1", f"{host}/time/caixa-{tag}:1", str(tmp_path / "cfg")
    ok, out = engine.build(image, tmp_path, tmp_path / "Dockerfile", {})
    assert ok, out
    for _ in range(50):
        ok, out = engine.login_registry(host, "ana", "senha-do-registry", config)
        if ok:
            break
        time.sleep(0.2)
    assert ok and "senha-do-registry" not in out and json.loads((tmp_path / "cfg" / "config.json").read_text())["auths"]
    inside = engine.image_fingerprint(image)
    ok, out = engine.push_as(image, ref, config)
    assert ok and not engine.image_exists(ref), out                  # não sobra uma etiqueta a mais no computador
    assert engine.push_cache(image, f"{host}/time/caixa-{tag}:buildcache", config)[0]
    docker("rmi", "-f", image, f"{host}/time/caixa-{tag}:buildcache")
    assert not engine.image_available(f"{host}/time/nada-{tag}:1", config)[0]
    assert engine.pull(ref, config)[0] and engine.image_fingerprint(ref) == inside and engine.signed_ref(ref).startswith(f"{host}/time/caixa-{tag}@sha256:")
    docker("rmi", "-f", ref)
    seen = []
    assert engine.pull_progress(ref, seen.append)[0] and seen and engine.image_exists(ref)         # o download com andamento, usado pelo Catálogo
    assert engine.build(f"tb/caixa-{tag}:2", tmp_path, tmp_path / "Dockerfile", {}, config, cache_ref=f"{host}/time/caixa-{tag}:buildcache")[0]


def test_container_screen_actions(engine, box, ports):
    row = next(c for c in engine.list_containers() if c["name"] == box)
    assert row["state"] == "running" and any(p["name"] == box and p["host_port"] == ports + 1500 and p["container_port"] == 8000 for p in engine.published_ports())
    for action, state in (("pause", "paused"), ("unpause", "running"), ("stop", "exited"), ("start", "running"), ("restart", "running")):
        ok, out = engine.container_action(box, action)
        assert ok and engine.status(box) == state, (action, out)
    assert engine.container_update(box, memory="64m", cpus=0.5, restart="no")[0]
    assert engine.container_limits(box) == {"memory_mb": 64, "cpus": 0.5, "restart": "no"}
    cpu, memory = engine.stats()[box]
    assert cpu >= 0 and 0 < memory < 64
    assert "pronto" in engine.logs(box) and engine.container_env(box, "COR") == "azul"
    argv, env = engine.terminal_command(box)
    assert subprocess.run([a for a in argv if a != "-it"], env=env, capture_output=True, text=True, input="", timeout=20).returncode == 0
    real = engine.inspect_runtime(box)
    assert real["running"] and not real["privileged"] and real["networks"] == [engine.network]
    assert engine.container_action(box, "remove")[0] and engine.status(box) == "absent"


def test_networks_join_leave_and_only_disappear_when_empty(engine, box, tag):
    other = f"outra-{tag}"
    assert engine.ensure_net(other)[0] and engine.ensure_net(other)[0]
    assert engine.connect_net(other, box, ["apelido"])[0] and engine.connect_net(other, box)[0]
    assert engine.container_networks(box) == {engine.network, other} and "apelido" in in_box(box, "nslookup apelido 2>&1")
    assert not engine.remove_net(other)[0]
    assert engine.disconnect_net(other, box)[0] and engine.disconnect_net(other, box)[0]
    assert engine.remove_net(other)[0] and engine.container_networks(f"nao-existe-{tag}") is None


def test_files_and_folders_keep_their_owner(engine, box, tag, tmp_path):
    (tmp_path / "a.txt").write_text("conteúdo")
    assert engine.cp_to(box, tmp_path / "a.txt", "/tmp/a.txt")[0] and in_box(box, "cat /tmp/a.txt") == "conteúdo"
    assert engine.cp_from(box, "/tmp/a.txt", tmp_path / "b.txt")[0] and (tmp_path / "b.txt").read_text() == "conteúdo"
    old, new, rel = tmp_path / "velho", tmp_path / "novo", f"opsteira/svc-{tag}"
    old.mkdir()
    new.mkdir()
    try:
        assert engine.ensure_dirs(str(old), [f"{rel}/dados"], "busybox:1.36")[0]
        docker("run", "--rm", "-v", f"{old}:/b", "busybox:1.36", "sh", "-c", f"echo x > /b/{rel}/dados/f; chown -R 1234:4321 /b/{rel}/dados; chmod 640 /b/{rel}/dados/f")
        assert engine.copy_dir(str(old), str(new), rel, "busybox:1.36")[0] and not engine.copy_dir(str(old), str(new), rel, "busybox:1.36")[0]      # nunca por cima
        f = (new / rel / "dados" / "f").stat()
        assert (f.st_uid, f.st_gid, oct(f.st_mode)[-3:]) == (1234, 4321, "640")
        assert not engine.remove_dirs(str(new), "../velho")[0] and engine.remove_dirs(str(new), rel, "busybox:1.36")[0] and not (new / rel).exists() and (old / rel).exists()
        ok, out = engine.create_folder(str(tmp_path / "protegida"), 1000, 1000)
        assert ok and (tmp_path / "protegida").stat().st_uid == 1000, out
    finally:
        docker("run", "--rm", "-v", f"{tmp_path}:/b", "busybox:1.36", "rm", "-rf", "/b/velho", "/b/novo", "/b/protegida")       # arquivos de outro dono: o pytest não conseguiria apagar


def test_many_at_once_match_one_by_one(engine, box, tag):
    """As leituras em lote dizem o mesmo que as de um por um, também para o que não existe."""
    gone = f"sumiu-{tag}"
    assert engine.inspect_runtimes([gone, box]) == {box: engine.inspect_runtime(box)} and engine.inspect_runtime(box)["running"]
    assert engine.inspect_runtimes([]) == {} and engine.inspect_runtimes([gone]) == {} and engine.inspect_runtime(gone) is None
    docker("stop", "-t", "1", box)
    found = engine.statuses()
    assert found[box] == engine.status(box) == "exited" and gone not in found
    docker("tag", "busybox:1.36", f"tb/{tag}:1")
    ours, ident = f"tb/{tag}:1", docker("image", "inspect", "-f", "{{.Id}}", "busybox:1.36")
    assert engine.images_present([ours, f"tb/{tag}:2", "docker.io/library/busybox:1.36", ident]) == {ours, "docker.io/library/busybox:1.36", ident}
    assert engine.images_present([ours, ours]) == {ours} and engine.images_present([]) == set() and engine.images_present([f"tb/{tag}:9"]) == set()
