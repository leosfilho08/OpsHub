"""As publicações e as rotinas em um processo, as telas em outro: o que cada lado pode fazer e o que acontece quando um deles some."""
import ast
import os
import re
import threading
import time
from collections import defaultdict
from pathlib import Path

import pytest

from panel import routines
from panel.config import Config
from panel.errors import PanelError
from panel.areas import AREAS
from panel.routines import SEEN, THERE, Routines, ScreensPanel, Server
from panel.service import Visitor
from panel.vault import Vault

from helpers import new_app, wait_until

ROOT = Path(__file__).resolve().parents[2]
# a migração da AWS roda no processo das telas, e por isso a memória dela não está aqui
OWNED = set(SEEN) | {"_mu", "_ans_current", "_ans_lock", "_ans_queue_mu", "_checks_last", "_inst_mu", "_inst_slots", "_offsite_retry", "_proxy_loaded", "_rebuild", "_restarting",
                     "_deploy_stops", "_test_git", "_test_slots", "_test_stops", "threads", "work"}


@pytest.fixture
def two(panel, engine):
    """(painel das rotinas, painel das telas), com um soquete de verdade entre eles."""
    server = Server(panel)
    threading.Thread(target=server.serve, daemon=True).start()
    screens = ScreensPanel(panel.cfg, engine)
    yield panel, screens, server
    server.close()


def test_screens_never_touch_the_memory_of_the_other_process():
    """Método novo que mexe no que está em andamento, chamado por uma tela, precisa entrar em THERE (ou o que ele lê, em SEEN)."""
    methods = {}
    for f in (ROOT / "panel").rglob("*.py"):
        if f.stem.startswith(("simulated", "demo", "routines")):
            continue
        for c in (n for n in ast.parse(f.read_text()).body if isinstance(n, ast.ClassDef) and (n.name.endswith("Mixin") or n.name == "Panel")):
            methods.update({m.name: m for m in c.body if isinstance(m, ast.FunctionDef)})
    assert set(THERE) <= set(methods)
    uses = defaultdict(dict)
    for name, m in methods.items():
        for n in ast.walk(m):
            if isinstance(n, ast.Attribute) and re.fullmatch(rf"(self|p|self\.p)(\.({'|'.join(AREAS)}))?|\w+Mixin", ast.unparse(n.value)):
                uses[name][n.attr] = uses[name].get(n.attr, False) or isinstance(n.ctx, ast.Store)
    guilty = {name for name, found in uses.items() if any(a in OWNED and (a not in SEEN or stored) for a, stored in found.items())} - {"free_port", "__init__", "start_background"}
    called = set()
    for f in [*(ROOT / "panel" / "routes").glob("*.py"), *(ROOT / "panel" / "web").glob("*.py")]:
        called |= set(re.findall(rf"\bp(?:anel)?\.(?:(?:{'|'.join(AREAS)})\.)?(\w+)", f.read_text())) & set(methods)
    assert len(called) > 300 and {"_claim", "infra_action", "run_job"} <= guilty
    bad = []
    for start in sorted(called):
        todo, seen = [(start,)], {start}
        while todo:
            path = todo.pop(0)
            if path[-1] in THERE:
                continue
            if path[-1] in guilty:
                bad.append(" > ".join(path))
                break
            new = {x for x in uses[path[-1]] if x in methods} - seen
            seen |= new
            todo += [(*path, x) for x in new]
    assert not bad


def test_publish_from_the_screens(two, admin, repo):
    panel, screens, _ = two
    aid = new_app(panel, admin, repo)
    did = screens.start_deploy("admin", aid)
    assert aid in screens._running and not panel.idle()                    # a tela vê na hora
    with pytest.raises(PanelError) as e:
        screens.start_deploy("admin", aid)
    assert e.value.status == 409 and "em andamento" in str(e.value)        # o erro chega igual
    assert panel.wait_idle(30)
    assert screens.deployment_view(did)["status"] == "success"
    time.sleep(routines.SEEN_SECONDS)
    assert not screens._running
    wait_until(panel.idle)


def test_opening_the_database_does_not_end_the_work(two):
    """Reiniciar as telas, ou um comando no terminal, não dá por interrompido o que está rodando."""
    panel, _, _ = two
    panel.db.x("INSERT INTO ansible_jobs(status,mode,playbook,actor,started_at) VALUES('running','check','site','admin',?)", (time.time(),))
    panel.db.x("INSERT INTO catalog_installs(name,kind,status,created_at) VALUES('x','item','running',?)", (time.time(),))
    ScreensPanel(panel.cfg, panel.engine)
    Visitor(panel.cfg, panel.engine)
    assert [panel.db.one(f"SELECT status FROM {t}")["status"] for t in ("ansible_jobs", "catalog_installs")] == ["running"] * 2


def test_master_key_changes_on_both_sides(two, admin):
    panel, screens, _ = two
    panel.db.set_setting("smtp_password", "segredo")
    old = panel.db.vault
    screens.rotate_master_key(admin)
    assert panel.db.vault is not old and panel.db.setting("smtp_password") == screens.db.setting("smtp_password") == "segredo"
    screens.db.set_setting("smtp_password", "outro")
    assert panel.db.setting("smtp_password") == "outro"
    with pytest.raises(ZeroDivisionError), screens.routines.held():
        1 / 0
    panel.db.set_setting("smtp_password", "depois")                       # a trava foi solta e a chave continua a mesma
    assert screens.db.setting("smtp_password") == "depois"
    assert isinstance(panel.db.vault, Vault)


def test_away(two, admin, monkeypatch):
    panel, screens, server = two
    panel._running.add(7)
    assert screens._running == {7}
    server.close()
    monkeypatch.setattr(routines, "WAIT_SECONDS", 0.2)
    screens.routines.free.clear()
    time.sleep(routines.SEEN_SECONDS)
    assert screens._running == {7}                                        # o último estado conhecido
    with pytest.raises(PanelError) as e:
        screens.routines.call("run_checks", wait=0.2)
    assert e.value.status == 503


def test_only_the_listed_methods_and_private_socket(two):
    _, screens, _ = two
    with pytest.raises(PanelError) as e:
        screens.routines.call("reset_password_local", "admin")
    assert e.value.status == 503
    assert os.stat(screens.cfg.data_dir / "rotinas.sock").st_mode & 0o077 == 0


def watching(cfg, version):
    r = Routines(cfg)
    r.version, r._launch = version, lambda: None
    r.start()
    assert r.up.wait(5)
    return r


def test_leaves_only_when_the_work_is_done(two):
    """O painel voltou com outra versão: este processo termina o que está fazendo e só então dá lugar ao novo."""
    panel, screens, server = two
    same = watching(panel.cfg, server.version)
    assert not server.done()
    same.closing.set()
    watching(panel.cfg, "outra versão")
    panel._running.add(3)
    assert not server.done()
    panel._running.clear()
    assert server.done()


def test_reservation_dies_with_the_screens(two, monkeypatch):
    panel, screens, server = two
    r = Routines(panel.cfg)
    line = routines.Client(r.address, "AF_UNIX")
    line.send(("_watch", (server.version,), {}))
    line.recv()
    screens._claim(5)
    assert panel._running == {5}
    line.close()
    wait_until(lambda: not panel._running)
    server.alone_since -= routines.ALONE_SECONDS + 1
    assert server.done()                                                  # ninguém mais usa, e não há trabalho


def test_first_start_creates_the_folder(tmp_path, engine):
    ScreensPanel(Config(data_dir=tmp_path / "nova"), engine)
    assert (tmp_path / "nova" / "panel.db").exists()


def test_one_process_per_folder(panel):
    held = routines.lock(panel.cfg.data_dir)
    assert held and routines.lock(panel.cfg.data_dir) is None
    assert routines.main(panel.cfg) == 0                                  # o segundo sai sem mexer em nada
    held.close()
    routines.lock(panel.cfg.data_dir).close()


def test_restart_note_of_the_installer(tmp_path, monkeypatch):
    monkeypatch.setattr(routines, "keeps_children", lambda: True)
    note = tmp_path / routines.STAY
    assert not routines.leaving_work(tmp_path)
    note.touch()
    assert routines.leaving_work(tmp_path) and not note.exists()
    note.touch()
    os.utime(note, (0, 0))
    assert not routines.leaving_work(tmp_path)
    script = (ROOT / "scripts" / "opsteira.sh").read_text()
    assert f"data/{routines.STAY}" in script and "KillMode=process" in script


def test_service_that_ends_both(tmp_path, monkeypatch):
    group = tmp_path / "cgroup"
    group.write_text("0::/user.slice\n")
    assert routines.keeps_children(group)                                 # fora do systemd
    group.write_text("0::/system.slice/opsteira.service\n")
    for mode, kept in (("control-group", False), ("process", True)):
        monkeypatch.setattr(routines.subprocess, "run", lambda args, mode=mode, **k: type("R", (), {"stdout": mode + "\n"}))
        assert routines.keeps_children(group) is kept
