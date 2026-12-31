"""Ensaio da versão nova do painel: ela abre em outra porta, com uma cópia do banco, enquanto a atual continua no ar.

No ensaio não há Docker, tarefas de fundo nem canais de aviso: nada do que está rodando é tocado e ninguém recebe mensagem."""
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SECONDS = 60
MUTED = ("notify_webhook", "smtp_host", "wa_token", "tg_token")
PAGES = ("/healthz", "/", "/app/main.js")


def can_rehearse(root) -> bool:
    """Versões antigas não conhecem o ensaio e ligariam as tarefas de fundo."""
    return (Path(root) / "panel" / "bootguard.py").exists()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def copy_data(source, folder) -> None:
    folder.mkdir(mode=0o700)
    src, dst = sqlite3.connect(f"file:{source / 'panel.db'}?mode=ro", uri=True), sqlite3.connect(folder / "panel.db")
    try:
        src.backup(dst)
        dst.execute(f"UPDATE settings SET value='' WHERE key IN ({','.join('?' * len(MUTED))})", MUTED)
        dst.commit()
    finally:
        src.close()
        dst.close()
    if (source / "master.key").exists():
        shutil.copy2(source / "master.key", folder / "master.key")


def _get(url):
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=5) as r:
        return r.status


def _answers(proc, base, deadline) -> bool:
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            return all(_get(base + page) == 200 for page in PAGES)
        except urllib.error.HTTPError:
            return False
        except OSError:
            time.sleep(0.2)
    return False


def rehearse(root, data_dir, seconds=SECONDS):
    """(abriu, motivo). O motivo é a última linha do erro da versão nova."""
    data_dir = Path(data_dir)
    folder, port = data_dir / "ensaio", free_port()
    shutil.rmtree(folder, ignore_errors=True)
    try:
        copy_data(data_dir, folder)
        env = {**os.environ, "PANEL_DATA": str(folder), "PANEL_LOG_DIR": "", "PANEL_BIND": "127.0.0.1", "PANEL_PORT": str(port), "PANEL_BACKGROUND": "0",
               "PANEL_METRICS_PORT": "0", "PANEL_TLS_CERT": "", "PANEL_TLS_KEY": "", "DOCKER_HOST": "unix:///nao-usar-no-ensaio"}
        with open(folder / "saida.log", "wb") as out:
            proc = subprocess.Popen([sys.executable, "-m", "panel"], cwd=str(root), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
            try:
                ok = _answers(proc, f"http://127.0.0.1:{port}", time.monotonic() + seconds)
                gone = proc.poll() is not None
            finally:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if ok:
            return True, ""
        lines = [x.strip() for x in (folder / "saida.log").read_text(errors="replace").splitlines() if x.strip()]
        return False, lines[-1][:300] if gone and lines else f"não respondeu em {seconds} segundos"
    except (OSError, sqlite3.Error) as e:
        return False, f"o ensaio não pôde ser feito: {e}"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
