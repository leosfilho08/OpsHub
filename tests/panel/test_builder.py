"""A máquina de build conversando com o painel: o código vai, os testes e o build rodam lá, e a imagem volta. O Redis e o Docker são de
mentira (miniredis.py e dockercli.py), mas a fila, a cifra, os arquivos em pedaços e a volta para este servidor são os de verdade."""
import gzip
import os
import signal
import sys
import threading
import time

import pytest

from helpers import deploy, new_app, wait_until
from miniredis import MiniRedis
from panel import builder, farm, redislink
from panel.builder import Builder
from panel.config import Config
from panel.engine import DockerEngine
from panel.farm import Farm
from panel.redislink import Channel, Lost, Redis, Sealer
from panel.vault import Vault, VaultError

IMAGE = os.urandom(3 << 20)          # três pedaços: a imagem passa em partes


@pytest.fixture
def redis():
    r = MiniRedis("se:nha")
    r.password = "se%3Anha"          # no endereço, os dois-pontos da senha vão escapados
    url = r.url()
    r.password = "se:nha"
    r.address = url
    yield r
    r.fall()


@pytest.fixture
def key():
    return Vault.generate_key()


@pytest.fixture
def far(panel, redis, key):
    """O painel ligado à fila."""
    panel.cfg.redis_url, panel.cfg.queue_key = redis.address, key
    panel.farm = Farm(panel.cfg)
    return panel


@pytest.fixture
def machine(redis, key, docker, tmp_path):
    """Liga uma máquina de build em outra linha de execução."""
    on = []

    def start(name="maquina-1", key_=""):
        b = Builder(Config(data_dir=tmp_path / name, redis_url=redis.address, queue_key=key_ or key, builder_name=name, build_memory_mb=1), DockerEngine())
        t = threading.Thread(target=b.run, daemon=True)
        t.start()
        on.append((b, t))
        return b
    docker.on(r"^image inspect alpine:3$").on(r"^build ", "camadas").on(r"^save ", IMAGE)
    yield start
    for b, _ in on:
        b.stop.set()
    for _, t in on:
        t.join(20)
        assert not t.is_alive()


def ready(panel, n=1):
    wait_until(lambda: len(panel.farm.machines()) == n, "a máquina")


def logs(d):
    return {s["name"]: s["log"] or "" for s in d["stages"]}


# ---------------------------------------------------------------------- o caminho inteiro
def test_the_machine_tests_builds_and_returns_the_image(far, machine, admin, repo, docker, redis, engine):
    seen = {}

    def loaded(call):
        ref = docker.one(r"^build ").after("-t")[0]
        engine.build(ref, repo.path, None, {})          # o Docker do painel passa a ter a imagem que veio de lá
        return f"Loaded image: {ref}"

    def tests_ran(call):
        folder = call.after("-v")[0].split(":")[0]
        seen["code"] = sorted(os.listdir(folder))
        return "12 testes certos"

    def built(call):
        seen["dockerfile"] = open(call.after("-f")[0]).read()
        return "camadas"
    docker.on(r"^run .* npm test$", tests_ran).on(r"^build ", built).on(r"^load", loaded)
    machine()
    ready(far)
    aid = new_app(far, admin, repo, test_image="alpine:3", test_command="npm test")
    d = deploy(far, aid)
    said = logs(d)
    assert d["status"] == "success", said
    assert "(em maquina-1)\n12 testes certos" in said["test"] and "(em maquina-1, e a imagem chegou aqui em" in said["build"]
    assert "Dockerfile" in seen["code"] and seen["dockerfile"].startswith("FROM node:22-alpine")
    assert gzip.decompress(docker.one(r"^load").given) == IMAGE            # chegou byte a byte
    made = docker.one(r"^build ").after("-t")[0]
    assert made.startswith("tb-maquina:") and f"rmi {made}" in docker.lines
    wait_until(lambda: not [k for k in redis.keys() if b":maquina:" not in k], "a limpeza do Redis")
    assert docker.one(r"rm -rf /tudo/codigo").after("--user") == ["0"] and made not in engine.images
    assert not any(b"FROM node" in part for call in redis.log for part in call)        # o Redis só viu texto cifrado
    assert all(not os.path.exists(c.after("-v")[0].split(":")[0]) for c in docker.seen(r"npm test$"))


def test_a_test_that_fails_there_stops_the_deploy(far, machine, admin, repo, docker):
    docker.on(r"^run .* npm test$", "1 teste falhou", code=1)
    machine()
    ready(far)
    d = deploy(far, new_app(far, admin, repo, test_image="alpine:3", test_command="npm test"))
    assert d["status"] == "failed" and "1 teste falhou" in logs(d)["test"] and not docker.seen(r"^build ")


def test_a_build_that_fails_there_is_not_repeated_here(far, machine, admin, repo, docker, engine):
    docker.on(r"^build ", code=1, err="erro no RUN 3")
    machine()
    ready(far)
    d = deploy(far, new_app(far, admin, repo))
    assert d["status"] == "failed" and "erro no RUN 3" in logs(d)["build"] and not docker.seen(r"^save|^load")


def test_an_image_that_arrives_broken_is_built_here(far, machine, admin, repo, docker):
    docker.on(r"^load", code=1, err="unexpected EOF")
    machine()
    ready(far)
    d = deploy(far, new_app(far, admin, repo))
    said = logs(d)["build"]
    assert d["status"] == "success" and "construiu, mas a imagem não chegou inteira" in said and "continuando neste servidor" in said


def test_what_the_machine_lacks_is_not_an_error_of_the_app(far, machine, admin, repo, docker):
    docker.on(r"^image inspect alpine:3$", code=1).on(r"^pull ", code=1, err="sem acesso")
    machine()
    ready(far)
    d = deploy(far, new_app(far, admin, repo, test_image="alpine:3", test_command="npm test"))
    said = logs(d)["test"]
    assert d["status"] == "success" and "não conseguiu baixar a imagem alpine:3 (sem acesso)" in said and "continuando neste servidor" in said


def test_a_machine_that_dies_in_the_middle(far, machine, admin, repo, docker, monkeypatch):
    """Os testes já tinham rodado lá e podem ter criado arquivos: aqui eles rodam de novo antes do build."""
    monkeypatch.setattr(redislink, "ALIVE_SECONDS", 1)
    again = []
    real = far.engine.run_tests
    monkeypatch.setattr(far.engine, "run_tests", lambda *a, **k: again.append(a[1]) or real(*a, **k))
    monkeypatch.setattr(builder.Session, "_build", lambda self, ask: self.channel.close() or (_ for _ in ()).throw(Lost("caiu")))
    machine()
    ready(far)
    d = deploy(far, new_app(far, admin, repo, test_image="alpine:3", test_command="npm test"))
    assert d["status"] == "success" and again == ["npm test"] and "maquina-1 parou de responder; continuando neste servidor" in logs(d)["build"]


def test_registry_login_lasts_only_for_the_request(redis, key, docker, tmp_path):
    seen = {}

    def build(call):
        folder = call.after("--config")[0]
        seen.update(folder=folder, text=open(f"{folder}/config.json").read(), mode=os.stat(folder).st_mode & 0o777)
        return ""
    docker.on(r"^--config \S+ build ", build)

    class Quiet:
        send = send_file = lambda self, x: None
    s = builder.Session(DockerEngine(), Quiet(), tmp_path)
    s._build({"login": '{"auths":{}}', "context": ".", "dockerfile": "Dockerfile", "args": {}, "cache": "", "target": ""})
    assert seen["text"] == '{"auths":{}}' and seen["mode"] == 0o700 and not os.path.exists(seen["folder"])


# ---------------------------------------------------------------------- quem pega a publicação
def test_without_a_machine_the_panel_builds(far, admin, repo, redis):
    d = deploy(far, new_app(far, admin, repo))
    assert d["status"] == "success" and "(em " not in logs(d)["build"] and redis.keys() == []


def test_a_machine_with_another_key_sees_nothing(far, machine, redis):
    machine("intrusa", key_=Vault.generate_key())
    wait_until(lambda: any(b":maquina:" in k for k in redis.keys()), "a intrusa")
    assert far.farm.machines() == [] and far.farm.offer() is None


def test_machines_say_who_they_are_and_leave_clean(far, machine, redis, capsys):
    a = machine("b-maquina")
    machine("a-maquina")
    ready(far, 2)
    assert [(m["name"], m["doing"]) for m in far.farm.machines()] == [("a-maquina", 0), ("b-maquina", 0)] and "b-maquina: ligada à fila" in capsys.readouterr().out
    a.stop.set()
    ready(far, 1)


def test_an_offer_nobody_takes_goes_back_to_the_panel(far, redis, monkeypatch):
    offer = farm.Offer(far.farm)
    assert not offer.taken() and offer.waiting()
    monkeypatch.setattr(farm, "PREFER_SECONDS", 0)
    assert not offer.waiting() and offer.withdraw() and offer.dead and offer.withdraw() and not offer.taken()
    assert not [k for k in redis.keys() if k.endswith(b":fila")]


def test_a_machine_that_took_it_and_vanished(far, redis, monkeypatch):
    offer = farm.Offer(far.farm)
    redis.data.pop(offer.list.encode())                 # alguém tirou da lista e não apareceu
    assert not offer.withdraw() and not offer.dead
    monkeypatch.setattr(farm, "PICKED_SECONDS", -1)
    assert offer.withdraw() and offer.dead


def test_redis_that_falls_does_not_hold_the_deploy(far, redis):
    one, two = farm.Offer(far.farm), farm.Offer(far.farm)
    redis.fall()
    assert not one.taken() and one.dead and two.withdraw() and two.dead and far.farm.offer() is None


def test_a_deploy_the_panel_already_did_is_ignored(redis, key, docker, tmp_path, capsys):
    b = Builder(Config(data_dir=tmp_path, redis_url=redis.address, queue_key=key, builder_name="m"), DockerEngine())
    where = f"{b.sealer.space}:fila"
    b._do(b.sealer.seal(b"sumiu", where), where)
    assert b.doing == 0 and capsys.readouterr().out == ""
    b._do(b"mensagem de outra chave, bem comprida", where)
    assert b.doing == 0 and "não foi escrita com a nossa chave" in capsys.readouterr().out


# ---------------------------------------------------------------------- a conversa
@pytest.fixture
def pair(redis, key):
    s = Sealer(key)
    a, b = Channel(redis.address, s, "x1", "painel", "maquina"), Channel(redis.address, s, "x1", "maquina", "painel")
    yield a, b
    a.close()
    b.close()


def test_a_big_file_does_not_pile_up_in_redis(pair, redis, tmp_path, monkeypatch):
    monkeypatch.setattr(redislink, "PIECE", 1000)
    a, b = pair
    data = os.urandom(50_500)
    (tmp_path / "in").write_bytes(data)
    most = []
    sender = threading.Thread(target=lambda: a.send_file(open(tmp_path / "in", "rb")))
    sender.start()
    time.sleep(0.3)
    most.append(max(len(v) for v in redis.data.values() if isinstance(v, list)))
    with open(tmp_path / "out", "wb") as f:
        assert b.recv_file(f)
    sender.join(5)
    assert (tmp_path / "out").read_bytes() == data and most[0] <= redislink.WINDOW


def test_the_conversation_goes_on_after_a_write_that_fails(pair, tmp_path):
    class Full:
        def write(self, piece):
            raise OSError("disco cheio")
    a, b = pair
    (tmp_path / "in").write_bytes(b"x" * 10)
    a.send_file(open(tmp_path / "in", "rb"))
    a.send({"depois": 1})
    assert b.recv_file(Full()) is False and b.recv() == {"depois": 1}


def test_the_other_side_that_went_quiet(redis, key, monkeypatch):
    monkeypatch.setattr(redislink, "ALIVE_SECONDS", 1)
    a = Channel(redis.address, Sealer(key), "x2", "painel", "maquina")
    with pytest.raises(Lost, match="parou de responder"):
        a.recv()
    a.close()


# ---------------------------------------------------------------------- o cliente do Redis
def test_redis_answers_and_refusals(redis):
    r = Redis(redis.address)
    assert r("PING") == b"OK" and r("SET", "k", b"\r\n\x00") and r("GET", "k") == b"\r\n\x00" and r("GET", "nada") is None and r("DEL", "k", "z") == 1
    assert [c[0] for c in redis.log[:2]] == [b"AUTH", b"SELECT"]
    redis.refuse.add("GET")
    with pytest.raises(Lost, match="o Redis recusou: NOAUTH"):
        r("GET", "k")
    assert r.sock is None and r("PING")                 # a próxima pergunta abre outra conexão
    with pytest.raises(Lost, match="o Redis recusou: WRONGPASS"):
        Redis(redis.address.replace("se%3Anha", "errada"))("PING")
    redis.fall()
    with pytest.raises(Lost, match="não responde"):
        r("PING")


# ---------------------------------------------------------------------- o comando
def test_command_line(monkeypatch, capsys, docker, redis, key):
    for name in ("PANEL_REDIS_URL", "PANEL_QUEUE_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert builder.main(["--key"]) == 0 and Sealer(capsys.readouterr().out.strip())
    assert builder.main([]) == 1 and "PANEL_REDIS_URL e PANEL_QUEUE_KEY" in capsys.readouterr().err
    monkeypatch.setenv("PANEL_REDIS_URL", redis.address)
    monkeypatch.setenv("PANEL_QUEUE_KEY", "curta")
    assert builder.main([]) == 1 and "PANEL_QUEUE_KEY inválida" in capsys.readouterr().err
    monkeypatch.setenv("PANEL_QUEUE_KEY", key)
    docker.on(r"^info", code=1, err="daemon parado")
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)
    try:
        assert builder.main([]) == 1 and "o Docker desta máquina não responde: daemon parado" in capsys.readouterr().out
        docker.on(r"^info", "29")
        threading.Timer(1, os.kill, [os.getpid(), signal.SIGTERM]).start()
        assert builder.main([]) == 0                    # o pedido para encerrar termina com calma
    finally:
        signal.signal(signal.SIGTERM, before[0])
        signal.signal(signal.SIGINT, before[1])


def test_entry_point_needs_no_panel_libraries(monkeypatch, capsys):
    from panel import __main__ as entry
    monkeypatch.setattr(sys, "argv", ["panel", "builder", "--key"])
    monkeypatch.setattr(entry.libs, "ensure", lambda: pytest.fail("a máquina de build não instala nada"))
    assert entry.main() == 0 and len(capsys.readouterr().out.strip()) > 40


def test_key_of_the_queue(tmp_path):
    with pytest.raises(VaultError):
        Sealer("não é base64 \x00")
