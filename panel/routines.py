"""O segundo processo do painel: publicações, rotinas de fundo e tudo o que leva tempo. O primeiro só atende as telas.

Com os dois separados, reiniciar o painel (para atualizar, por exemplo) não interrompe uma publicação: o processo das telas volta e encontra
este trabalhando. Se a versão do código mudou, este termina o que está fazendo, sai, e o das telas liga outro com o código novo.

Os dois usam o mesmo banco. O que vive só na memória (quem está publicando, a fila, o tráfego do canário) pertence a este processo. O das telas
pede por um arquivo de soquete na pasta de dados, que só o usuário do painel abre: `THERE` são os métodos executados aqui, e `SEEN`, o que as
telas apenas leem. tests/panel/test_routines.py confere que nenhuma tela mexe nessa memória por fora desta lista."""
import contextlib
import fcntl
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from multiprocessing.connection import Client, Listener
from pathlib import Path
from typing import Any

from . import bootguard, extras, snapbin
from .area import Area
from .errors import PanelError
from .logs import get_logger
from .service import OWNER, Panel, Visitor
from .vault import Vault

THERE = (
    "start_deploy", "deploy_cancel", "start_rollback", "start_scale", "start_promotion", "restart_app", "stop_app", "start_app", "sync_proxy", "run_job", "restore_backup", "database_password", "database_import",
    "tunnel_start", "tunnel_stop", "tunnel_take", "tunnel_tick",
    "_claim", "release", "start_test", "test_cancel", "ai_fix_start", "deps_start", "infra_action",
    "install_item", "install_start", "service_move_start", "service_update_start", "install_cancel", "install_retry",
    "ansible_start", "ansible_cancel", "ansible_jobs", "ansible_tasks", "ansible_task_run", "ansible_file_save", "ansible_file_delete",
    "ansible_repo_add", "ansible_repo_delete", "ansible_repo_news", "ansible_repo_sync", "ansible_repo_update",
    "pitr_set", "pitr_back", "pitr_drop_state", "restore_test_now", "offsite_fetch", "offsite_off", "offsite_save", "offsite_send_now",
    "heartbeat_save", "heartbeat_off", "monitoring_update", "monitoring_start", "monitoring_stop", "rebuild_start", "rebuild_status", "rebuild_alert", "rescan_start", "tools_start", "run_checks", "_publish_in_turn")
SEEN = {"_running": set(), "_restarting": set(), "_health": {}, "traffic": {}, "_temp_ports": set(), "_pitr_jobs": {}, "_inst_live": {}, "_inst_stop": set(), "_heartbeat": None,
        "_restoring": None, "_offsite": None, "_mon_update": None, "_port_state": {}}
SEEN_SECONDS = 0.2           # uma tela lê a mesma lista dezenas de vezes
TOUCH_SECONDS = 30
WAIT_SECONDS = 15            # quanto um pedido espera o processo ligar
ALONE_SECONDS = 120          # sem o processo das telas e sem trabalho, este não fica para trás
STOP_SECONDS = 20
AWAY = "as rotinas do painel estão reiniciando; tente de novo em alguns segundos"
STAY = "rotinas-ficam"       # bilhete do opsteira.sh: o serviço vai só reiniciar, e o trabalho continua


def code_version():
    return bootguard.git("rev-parse", "HEAD")


def socket_path(data_dir) -> str:
    """O caminho de um soquete não passa de 107 letras; pela pasta aberta, o tamanho da pasta de dados não importa."""
    return f"/proc/self/fd/{os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY)}/rotinas.sock"


# ---------------------------------------------------------------------- o processo das rotinas
class Server:
    def __init__(self, panel) -> None:
        self.panel, self.version = panel, code_version()
        self.mu, self.asked, self.watchers, self.alone_since = threading.Lock(), 0, 0, time.monotonic()
        self.held = set()                # aplicações que o processo das telas reservou (troca de rede)
        self.stop, self.retire = threading.Event(), False
        self.address = socket_path(panel.cfg.data_dir)
        Path(self.address).unlink(missing_ok=True)          # quem tem a trava é este processo: um soquete antigo não tem dono
        self.listener = Listener(self.address, "AF_UNIX", backlog=64)
        os.chmod(self.address, stat.S_IRUSR | stat.S_IWUSR)
        self.log = get_logger(panel.cfg.logs_dir, "panel")

    def serve(self) -> None:
        while not self.stop.is_set():
            try:
                conn = self.listener.accept()
            except OSError:
                if self.stop.is_set():
                    return
                continue
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def close(self) -> None:
        self.stop.set()
        with contextlib.suppress(OSError):
            self.listener.close()          # apaga o soquete: quem chegar agora espera o próximo processo

    def _talk(self, conn) -> None:
        with conn, contextlib.suppress(EOFError, OSError):
            while True:
                name, args, kwargs = conn.recv()
                if name == "_watch":
                    return self._watch(conn, *args)
                if name == "_hold":
                    self._hold(conn)
                    continue
                with self.mu:
                    self.asked += 1
                try:
                    conn.send(self._answer(name, args, kwargs))
                finally:
                    with self.mu:
                        self.asked -= 1

    def _answer(self, name, args, kwargs):
        try:
            if name == "_seen":
                return True, {k: _copy(getattr(self.panel, k, SEEN.get(k))) for k in args[0]}
            if name == "_stop":
                return True, self.stop.set()
            if name == "touch":
                return True, self.panel.system.touch()
            if name not in THERE:
                raise PanelError("uma tarefa em andamento ainda usa a versão anterior do painel; tente de novo quando ela terminar", 503)
            value = getattr(self.panel, name)(*args, **kwargs)
            if name in ("_claim", "release"):
                (self.held.add if name == "_claim" else self.held.discard)(*args)
            return True, value
        except PanelError as e:
            return False, (str(e), e.status, e.extra)
        except Exception:  # noqa: BLE001
            self.log.exception("%s falhou", name)
            return False, None

    def _watch(self, conn, version) -> None:
        """O processo das telas fica ligado aqui enquanto existir. Se ele voltou com outra versão, este sai quando puder."""
        with self.mu:
            self.watchers += 1
            self.retire = version != self.version
        try:
            conn.send((True, self.version))
            conn.recv()                    # só termina quando o outro lado fecha
        finally:
            with self.mu:
                self.watchers -= 1
                self.alone_since = time.monotonic()
                left = [] if self.watchers else [self.held.pop() for _ in range(len(self.held))]
            for app_id in left:                # quem reservou não existe mais para soltar
                self.panel.deploys.release(app_id)

    def _hold(self, conn) -> None:
        """Troca da chave mestra: ninguém aqui lê nem grava segredo até o outro processo terminar e mandar a chave nova."""
        with self.panel.db.lock:
            conn.send((True, None))
            key = conn.recv()
            if key:
                self.panel.db.vault = Vault.from_text(key)
            conn.send((True, None))

    def done(self):
        """Hora de sair: mandaram parar, ou não há trabalho e a versão mudou ou ninguém mais usa este processo."""
        if self.stop.is_set():
            return True
        with self.mu:
            alone = not self.watchers and time.monotonic() - self.alone_since > ALONE_SECONDS
            return (self.retire or alone) and not self.asked and self.panel.system.idle()


def _copy(value):
    """Outra linha de execução pode mudar a coleção no meio da cópia."""
    for _ in range(20):
        try:
            return {k: dict(v) if isinstance(v, dict) else v for k, v in value.items()} if isinstance(value, dict) else set(value) if isinstance(value, set) else value
        except RuntimeError:
            time.sleep(0.001)
    return type(value)()


def lock(data_dir):
    """A trava de quem é o processo das rotinas desta pasta de dados; None se já há um. Vale enquanto o arquivo devolvido estiver aberto."""
    f = open(Path(data_dir) / "rotinas.trava", "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def main(cfg) -> int:
    held = lock(cfg.data_dir)
    if not held:
        return 0
    extras.open_path(cfg.data_dir)
    snapbin.open_folder(cfg.data_dir)
    held.truncate(0)
    held.write(str(os.getpid()))
    held.flush()
    p = Panel(cfg)
    server = Server(p)
    signal.signal(signal.SIGTERM, lambda *_: server.stop.set())
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    threading.Thread(target=server.serve, daemon=True).start()
    p.system.start_background()
    threading.Thread(target=p.copies.rebuild_alert, daemon=True).start()
    while not server.done():
        server.stop.wait(1)
    server.close()
    p.stop_flag.set()
    p.system.wait_idle(STOP_SECONDS)
    with contextlib.suppress(sqlite3.Error):
        p.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return 0


# ---------------------------------------------------------------------- o processo das telas
class Routines:
    """Liga o processo das rotinas, religa se ele cair e leva os pedidos até ele."""

    def __init__(self, cfg) -> None:
        self.cfg, self.version = cfg, code_version()
        self.address = socket_path(cfg.data_dir)
        self.closing, self.up = threading.Event(), threading.Event()
        self.proc: Any = None
        self.free, self.mu = [], threading.Lock()
        self.last, self.read_at = dict(SEEN), 0.0
        self.log = get_logger(cfg.logs_dir, "panel")
        self.watcher = threading.Thread(target=self._watch, daemon=True, name="vigia-rotinas")

    def start(self) -> None:
        self.watcher.start()

    def _launch(self) -> None:
        # grupo próprio: o Ctrl+C no terminal chega só ao processo das telas, que avisa este e espera
        self.proc = subprocess.Popen([sys.executable, "-m", "panel", "routines"], cwd=str(bootguard.ROOT), stdin=subprocess.DEVNULL, start_new_session=True,
                                     env={**os.environ, "PANEL_DATA": str(self.cfg.data_dir)})

    def _watch(self) -> None:
        pause, born = 0.5, 0.0
        while not self.closing.is_set():
            try:
                conn = Client(self.address, "AF_UNIX")
            except OSError:
                if self.proc is None or self.proc.poll() is not None:
                    if self.proc and self.proc.returncode:
                        self.log.error("o processo das rotinas parou (código %s); ligando de novo", self.proc.returncode)
                    pause = min(pause * 2, 30) if time.monotonic() - born < 10 else 0.5
                    if self.closing.wait(pause if self.proc else 0):
                        return
                    born = time.monotonic()
                    self._launch()
                self.closing.wait(0.1)
                continue
            with conn, contextlib.suppress(EOFError, OSError):
                conn.send(("_watch", (self.version,), {}))
                conn.recv()
                self.up.set()
                conn.recv()
            self.up.clear()

    @contextlib.contextmanager
    def _line(self, wait) -> Iterator[Any]:
        """Uma conexão livre, ou uma nova. A que falhou não volta para a lista."""
        conn, end = None, time.monotonic() + wait
        with self.mu:
            while self.free and conn is None:
                conn = self.free.pop()
                if conn.poll():             # havia algo a ler sem ninguém ter perguntado: o outro lado fechou
                    conn.close()
                    conn = None
        while conn is None:
            try:
                conn = Client(self.address, "AF_UNIX")
            except OSError:
                if time.monotonic() > end or self.closing.is_set():
                    raise PanelError(AWAY, 503) from None
                time.sleep(0.1)
        try:
            yield conn
        except BaseException:
            conn.close()
            raise
        with self.mu:
            self.free.append(conn)

    def call(self, name, *args, wait=WAIT_SECONDS, **kwargs):
        try:
            with self._line(wait) as conn:
                conn.send((name, args, kwargs))
                ok, value = conn.recv()
        except (EOFError, OSError):
            raise PanelError("as rotinas do painel pararam no meio deste pedido; confira o resultado antes de repetir", 503) from None
        self.read_at = 0.0                  # o pedido pode ter mudado o que as telas leem
        if ok:
            return value
        if value is None:
            raise RuntimeError(f"{name} falhou no processo das rotinas; o motivo está no log do painel")
        raise PanelError(*value)

    def seen(self, name):
        """O último estado conhecido: com as rotinas reiniciando, a tela continua abrindo."""
        now = time.monotonic()
        if now - self.read_at > SEEN_SECONDS:
            try:
                last = {**SEEN, **self.call("_seen", tuple(SEEN), wait=0)}
            except PanelError:
                last = self.last
            self.last, self.read_at = last, now
        return self.last[name]

    @contextlib.contextmanager
    def held(self) -> Iterator[Any]:
        """Segura o banco do outro lado. Quem usa chama a função recebida com a chave nova; sem isso, a chave de lá não muda."""
        new = []
        with self._line(WAIT_SECONDS) as conn:
            conn.send(("_hold", (), {}))
            conn.recv()
            try:
                yield new.append
            finally:
                conn.send(new[0] if new else None)
                conn.recv()

    def stop(self):
        """Encerra as duas metades juntas. As publicações têm STOP_SECONDS para terminar."""
        self.closing.set()
        with contextlib.suppress(PanelError):
            self.call("_stop", wait=0)
        end = time.monotonic() + STOP_SECONDS + 10
        while time.monotonic() < end:
            if self.proc:
                self.proc.poll()
            free = lock(self.cfg.data_dir)
            if free:
                return free.close()
            time.sleep(0.1)


class ScreensPanel(Visitor):
    """O painel visto pelo processo das telas."""

    def __init__(self, cfg, engine=None) -> None:
        cfg.ensure_dirs()                   # na primeira vez, a pasta de dados ainda não existe
        self.routines = Routines(cfg)
        self._touched = 0.0
        super().__init__(cfg, engine)

    def _area(self, key, cls):
        """A mesma área, com o que roda no outro processo trocado pelo pedido a ele. Vale também para quem chama de dentro de outra área."""
        there = {name: _there(name) for name in THERE if OWNER[name] == key}
        return type(cls.__name__, (*HERE.get(key, ()), cls), {**{name: _seen(name) for name in SEEN}, **there})(self)


def _there(name):
    def ask(self, *args, **kwargs):
        return self.p.routines.call(name, *args, **kwargs)
    ask.__name__ = name
    return ask


def _seen(name):
    """No próprio painel ou em uma das áreas dele. O valor inicial que cada um dá ao ligar não vale aqui."""
    return property(lambda self: (self.routines if isinstance(self, Panel) else self.p.routines).seen(name), lambda self, value: None)


for _name in SEEN:
    setattr(ScreensPanel, _name, _seen(_name))


class ScreensSystem(Area):
    """O que muda na área `system` do processo das telas."""

    def start_background(self) -> None:
        self.p.routines.start()

    def touch(self) -> None:
        now = time.monotonic()
        if now - self.p._touched > TOUCH_SECONDS:
            self.p._touched = now
            with contextlib.suppress(PanelError):
                self.p.routines.call("touch", wait=0)

    def restart_keeps_work(self) -> bool:
        return keeps_children()


class ScreensSecurity(Area):
    def rekey(self, new):
        with self.p.routines.held() as changed:
            n = super().rekey(new)      # type: ignore[misc]  # vem da área de verdade, à qual esta se soma (_area)
            changed(new.text())
        return n


HERE = {"system": (ScreensSystem,), "security": (ScreensSecurity,)}


def keeps_children(cgroup=Path("/proc/self/cgroup")) -> bool:
    """O systemd deixa este processo reiniciar sem encerrar o outro? Serviços registrados por versões antigas encerram os dois."""
    try:
        unit = next((p for line in cgroup.read_text().splitlines() for p in reversed(line.split("/")) if p.endswith(".service")), "")
        if not unit:
            return True
        r = subprocess.run(["systemctl", "show", "-p", "KillMode", "--value", unit], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        return r.stdout.strip() == "process"
    except (OSError, subprocess.SubprocessError):
        return False


def leaving_work(data_dir) -> bool:
    """O opsteira.sh deixou o bilhete de que o serviço só vai reiniciar? Vale uma vez, e por pouco tempo."""
    note = Path(data_dir) / STAY
    try:
        fresh = time.time() - note.stat().st_mtime < 60
        note.unlink()
        return fresh and keeps_children()
    except OSError:
        return False
