"""O servidor inteiro se perde e volta: cópia cifrada fora dele, folha de recuperação, painel em outra pasta e «Reconstruir nesta máquina»."""
import gzip
import time

from conftest import docker, in_box, page
from helpers import ADMIN_PW, new_app
from panel.config import Config
from panel.engine import DockerEngine
from panel.offsite import kit
from panel.rebuild import restore_panel_file
from panel.service import Panel
from test_data import SHELL, ready
from test_hardening import old_cipher
from test_publish import box_of, get, port_of, publish


def commands(d, engine):
    return [c.format(**{k: d[k] for k in ("db_user", "db_name")}) for c in SHELL[engine][:2]] + [SHELL[engine][3]]


def test_everything_comes_back_on_a_new_machine(panel, admin, repo, tag, tmp_path, ports):
    dbs = {}
    for engine in SHELL:
        did = dbs[engine] = panel.create_database(admin, f"{engine}-{tag}", engine)
        d = ready(panel, did)
        write, count, want = commands(d, engine)
        in_box(d["container"], write)
        assert in_box(d["container"], count).splitlines()[-1] == want, engine
    aid = new_app(panel, admin, repo, name=f"loja-{tag}", trivy=False)
    panel.set_volumes(admin, aid, [{"name": "dados", "path": "/tmp/dados"}])
    panel.set_env(admin, aid, [{"key": "CHAVE", "value": "ação 123", "secret": True}])
    panel.link_database(admin, aid, dbs["postgres"])
    page(repo, "versao do dia")
    dep = publish(panel, aid)
    assert dep["status"] == "success", dep["note"]
    docker("exec", "-u", "0", box_of(panel, aid), "sh", "-c", "echo guardado > /tmp/dados/a")
    volume = panel.volumes(aid)[0]["volume"]
    docker("run", "--rm", "-v", f"{volume}:/v", "busybox:1.36", "chown", "1234:1234", "/v/a")        # a aplicação não tem permissão de trocar o dono
    assert in_box(box_of(panel, aid), "stat -c %u /tmp/dados/a") == "1234"
    # um segredo como as versões antigas guardavam, sem AES: a máquina nova precisa abrir e converter
    panel.db.x("UPDATE envs SET value=? WHERE app_id=? AND key='CHAVE'", (old_cipher(panel.db.vault, "ação 123"), aid))

    files = {engine: panel.backup_database(admin, did)["file"] for engine, did in dbs.items()}
    panel.backup_volumes(admin, aid)
    panel.backup_panel()
    outside = tmp_path / "outro-lugar"
    panel.offsite_save(admin, {"kind": "folder", "path": str(outside), "passphrase": "uma-senha-so-da-copia", "keep": 2})
    end = time.time() + 60
    while panel._offsite and time.time() < end:
        time.sleep(0.1)
    sheet = tmp_path / "folha.txt"
    sheet.write_text(panel.offsite_kit(admin)["text"], encoding="utf-8")
    assert all("ação 123".encode() not in f.read_bytes() and f.read_bytes()[:2] != b"\x1f\x8b" for f in outside.iterdir() if f.is_file())

    # a máquina se perde: containers, volumes, imagens e a pasta do painel
    docker("rm", "-f", "-v", *docker("ps", "-aq", "--filter", f"name={tag}").split())
    docker("volume", "rm", "-f", *docker("volume", "ls", "-q", "--filter", f"name={tag}").split())
    docker("rmi", "-f", *docker("images", "-q", "--filter", f"reference=*/*{tag}*").split())
    panel.cfg.data_dir.rename(tmp_path / "perdido")
    # e uma das cópias estragou no caminho: o MariaDB não pode levar os outros junto
    broken = next(f for f in outside.iterdir() if f.name.startswith(files["mariadb"]))
    raw = broken.read_bytes()
    broken.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))

    cfg = Config(data_dir=tmp_path / "maquina-nova", allow_local_repos=True, background=False, network=panel.cfg.network, port_base=ports, temp_port_base=ports + 400)
    assert kit.main(cfg, [str(sheet)], restore_panel_file) == 1                       # diz que um arquivo falhou
    assert not (cfg.backups_dir / files["mariadb"]).exists()
    new = Panel(cfg, DockerEngine(network=cfg.network))
    new.health_timeout, new.worker_grace = 20, 2
    boss = new.auth(new.login("admin", ADMIN_PW)[0])                                  # a mesma senha de antes
    assert new.effective_env(aid)["CHAVE"] == "ação 123" and not new.db.not_aes()
    steps = {s["name"]: s for s in new.rebuild_run(boss["username"])}
    assert {n for n, s in steps.items() if s["status"] != "ok"} <= {f"mariadb-{tag}"}, [(n, s["status"], s["detail"]) for n, s in steps.items()]
    for engine, did in dbs.items():
        if engine == "mariadb":
            continue
        d = ready(new, did)
        _, count, want = commands(d, engine)
        assert in_box(d["container"], count).splitlines()[-1] == want, engine
    assert get(port_of(new, aid)) == "versao do dia" and in_box(box_of(new, aid), 'printf %s "$CHAVE"') == "ação 123"
    assert in_box(box_of(new, aid), "cat /tmp/dados/a; stat -c %u /tmp/dados/a").split() == ["guardado", "1234"]
    assert "postgres" in in_box(box_of(new, aid), "echo $DATABASE_URL")
    assert new.rebuild_plan() == []


def test_a_damaged_backup_is_refused_and_the_database_stays_up(panel, admin, tag):
    """Arquivo cortado e arquivo trocado, em todos os bancos: a restauração recusa e o que está no ar continua com os dados."""
    for engine in ("mysql", "mongo", "redis"):
        did = panel.create_database(admin, f"{engine}-{tag}", engine)
        d = ready(panel, did)
        write, count, want = commands(d, engine)
        in_box(d["container"], write)
        backup = panel.backup_database(admin, did)
        path = panel.cfg.backups_dir / backup["file"]
        good = path.read_bytes()
        for bad in (good[:len(good) // 2], gzip.compress(b"isto nao e um backup")):
            path.write_bytes(bad)
            try:
                panel.restore_backup(admin, backup["id"], d["name"])
            except panel.Error as e:
                assert str(e)
            else:
                raise AssertionError(f"{engine}: aceitou um arquivo estragado")
            assert in_box(d["container"], count).splitlines()[-1] == want, engine
