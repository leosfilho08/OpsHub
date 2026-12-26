"""O painel como processo separado, e quanto ele gasta (lido de /proc)."""
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TICK = os.sysconf("SC_CLK_TCK")
OPEN_LIMITS = {"PANEL_RATE_AUTH": "100000000", "PANEL_RATE_PUBLIC": "100000000"}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PanelProcess:
    def __init__(self, folder, **env):
        self.folder, self.port = Path(folder), free_port()
        self.log = open(self.folder.parent / f"{self.folder.name}.log", "ab")
        self.env = {**os.environ, "PANEL_DATA": str(folder), "PANEL_PORT": str(self.port), "PANEL_BIND": "127.0.0.1", "PANEL_CAPTCHA": "off", "PANEL_METRICS_PORT": "0", **OPEN_LIMITS, **env}
        self.start()

    def start(self, seconds=60):
        self.proc = subprocess.Popen([sys.executable, "-m", "panel"], cwd=ROOT, env=self.env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log)
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.proc.poll() is None:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=2).close()
                return self
            except OSError:
                time.sleep(0.05)
        self.kill()
        raise RuntimeError(f"o painel não abriu; veja {self.log.name}")

    def cpu_seconds(self):
        stat = Path(f"/proc/{self.proc.pid}/stat").read_text().rpartition(")")[2].split()
        return (int(stat[11]) + int(stat[12])) / TICK

    def memory_mb(self):
        line = next(x for x in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines() if x.startswith("VmRSS"))
        return int(line.split()[1]) / 1024

    def kill(self):
        """Como uma queda de energia: sem aviso e sem tempo de fechar nada."""
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait()

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.kill()
        self.log.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.proc.poll() is None:
            self.stop()
