"""Vigia da atualização: se a versão nova não abrir, o painel volta sozinho para a anterior.

A atualização deixa um bilhete na pasta de dados antes de reiniciar. Cada partida conta uma tentativa; quando o painel passa alguns segundos
atendendo, o bilhete é apagado. Depois de três partidas sem sucesso, o código volta ao commit anterior e o painel abre com ele.
Só biblioteca padrão e nenhum outro módulo do painel: é a parte que precisa funcionar quando o resto não funciona."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PENDING, UNDONE = "atualizacao.json", "atualizacao-desfeita.json"
MAX_TRIES = 3
OPEN_SECONDS = 60           # tempo que a versão nova tem para começar a atender
STEADY_SECONDS = 5          # e quanto precisa ficar atendendo para valer
EXIT_CODE = 75              # != 0: o systemd (Restart=on-failure) tenta de novo


def data_dir():
    return Path(os.environ.get("PANEL_DATA", "panel/data")).resolve()


def _read(path):
    try:
        found = json.loads(path.read_text())
        return found if isinstance(found, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, note) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(note, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def git(*args):
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return r.stdout.strip() if r.returncode == 0 else ""


def announce(folder, before, after) -> None:
    """Chamado pela versão que está saindo, com o código novo já no lugar e antes de reiniciar."""
    _write(Path(folder) / PENDING, {"from": before, "to": after, "tries": 0, "error": ""})


def take_undone(folder):
    """O que aconteceu com a última atualização desfeita (uma vez só), ou None."""
    path = Path(folder) / UNDONE
    note = _read(path)
    path.unlink(missing_ok=True)
    return note


class Guard:
    """Sem bilhete, não faz nada."""

    def __init__(self, path=None, note=None) -> None:
        self.path, self.note = path, note
        self.up_since: float | None = None
        self.timer: threading.Timer | None = None

    def watch(self) -> None:
        self.timer = timer = threading.Timer(OPEN_SECONDS, self._too_slow)
        timer.daemon = True
        timer.start()

    def _too_slow(self) -> None:
        self.failed(f"não começou a atender em {OPEN_SECONDS} segundos")
        os._exit(EXIT_CODE)

    def failed(self, error) -> None:
        if self.note:
            self.note["error"] = (f"{type(error).__name__}: {error}" if isinstance(error, Exception) else str(error))[:300]
            _write(self.path, self.note)

    def serving(self) -> None:
        """O servidor chama a cada volta do laço. Alguns segundos atendendo encerram a vigia."""
        if not self.note:
            return
        self.up_since = self.up_since or time.monotonic()
        if time.monotonic() - self.up_since >= STEADY_SECONDS:
            self.timer and self.timer.cancel()
            self.path.unlink(missing_ok=True)
            self.note = None


def _undo(folder, note) -> bool:
    if not git("rev-parse", "--verify", "--quiet", note["from"] + "^{commit}") or not git("reset", "--hard", note["from"]):
        return False
    _write(folder / UNDONE, {**note, "at": time.time()})
    return True


def begin() -> Guard:
    folder = data_dir()
    path = folder / PENDING
    note = _read(path)
    if not note or not note.get("from") or git("rev-parse", "HEAD") != note.get("to"):
        path.unlink(missing_ok=True)
        return Guard()
    if note["tries"] >= MAX_TRIES:
        path.unlink(missing_ok=True)
        if _undo(folder, note):
            print(f"A versão {note['to'][:7]} não abriu em {MAX_TRIES} tentativas. Voltando para {note['from'][:7]}.", file=sys.stderr, flush=True)
            os.execv(sys.executable, [sys.executable, "-m", "panel"])
        return Guard()
    note["tries"] += 1
    _write(path, note)
    guard = Guard(path, note)
    guard.watch()
    return guard
