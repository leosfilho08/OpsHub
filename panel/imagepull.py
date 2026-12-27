"""Download de imagem com andamento: o `docker pull` roda num terminal de mentira (pty), porque só assim a CLI conta quantos MB já baixou.

Usar a CLI, e não a API do Docker, mantém o que já vale no resto do painel: login do registry, contexto e servidores por SSH."""
import contextlib
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import termios
import time

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LAYER = re.compile(r"^([0-9a-f]{12}): (.+)$")
SIZE = re.compile(r"([\d.]+)\s*([kKMGT]?B)(?:/([\d.]+)\s*([kKMGT]?B))?\s*$")
UNIT = {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
SMALL, GUESS = 1e6, 2e7                     # peso de uma camada que terminou sem dizer o tamanho e de uma que ainda não começou
IDLE_SECONDS, MAX_SECONDS = 600, 3 * 3600   # o limite é de silêncio: internet lenta não derruba um download que está andando
TRANSIENT = re.compile(r"timeout|timed out|connection reset|unexpected EOF|EOF$|temporary failure|no route to host|connection refused|50[0234] ", re.I)
FRIENDLY = (
    (r"no space left on device", "o disco do Docker está cheio. Libere espaço (Containers, Limpeza) e tente de novo"),
    (r"toomanyrequests|rate limit", "o Docker Hub limitou os downloads deste endereço. Espere algumas horas ou cadastre a conta do Docker Hub em Integrações, Docker Hub e registries"),
    (r"no matching manifest|does not match the specified platform", "esta imagem não existe para o processador deste servidor"),
    (r"manifest unknown|not found|repository does not exist", "a loja aponta para uma imagem que não existe mais"),
    (r"unauthorized|denied", "o registry recusou o acesso a esta imagem (ela pode ser privada)"),
    (r"no such host|temporary failure in name resolution|network is unreachable|dial tcp|timeout|timed out|connection reset|EOF", "falha de internet ao baixar a imagem. Confira a conexão e tente de novo"),
    (r"cannot connect to the docker daemon|failed to connect to the docker api", "o Docker não está respondendo neste servidor"),
)


def friendly(out):
    """Motivo em português; a mensagem original fica no registro da instalação."""
    return next((msg for rx, msg in FRIENDLY if re.search(rx, out, re.I)), out.strip()[-300:] or "o Docker não disse o motivo")


def _bytes(n, unit):
    return float(n) * UNIT.get(unit, 1)


class PullProgress:
    """Lê as linhas do `docker pull` e diz quanto falta. A fração nunca anda para trás."""

    def __init__(self):
        self.layers, self.best = {}, 0.0

    def feed(self, line):
        m = LAYER.match(ANSI.sub("", line).strip())
        if not m:
            return False
        lay = self.layers.setdefault(m.group(1), {"done": 0.0, "total": 0.0, "state": "wait"})
        text = m.group(2)
        if text.startswith("Downloading"):
            lay["state"] = "down"
            s = SIZE.search(text)
            if s:
                lay["done"] = _bytes(s.group(1), s.group(2))
                lay["total"] = _bytes(s.group(3), s.group(4)) if s.group(3) else lay["total"]
        elif text.startswith(("Download complete", "Verifying")):
            lay.update(state="saved", done=lay["total"])
        elif text.startswith("Extracting"):
            lay.update(state="extract", done=lay["total"])
        elif text.startswith("Pull complete"):
            lay.update(state="ok", done=lay["total"])
        elif text.startswith("Already exists"):
            lay["state"] = "had"
        return True

    def snapshot(self):
        new = [x for x in self.layers.values() if x["state"] != "had"]
        weight = part = 0.0
        for x in new:
            w = x["total"] or (GUESS if x["state"] in ("wait", "down") else SMALL)
            down = 1.0 if x["state"] in ("saved", "extract", "ok") else x["done"] / x["total"] if x["total"] else 0.0
            weight += w
            part += w * (0.85 * min(down, 1.0) + (0.15 if x["state"] == "ok" else 0.0))      # baixar é quase tudo; o resto é descompactar
        if weight:
            self.best = max(self.best, part / weight)
        elif self.layers:
            self.best = 1.0
        phase = "extract" if new and not any(x["state"] in ("wait", "down") for x in new) else "download"
        return {"fraction": round(self.best, 4), "phase": phase, "bytes": int(sum(x["done"] for x in new)), "total": int(sum(x["total"] for x in new)),
                "total_known": bool(new) and all(x["total"] or x["state"] not in ("wait", "down") for x in new),
                "layers": len(new), "layers_done": sum(x["state"] == "ok" for x in new)}


class ImagePullMixin:
    def pull_progress(self, ref, on_update=lambda snap: None, stop=lambda: False, attempts=3):
        """Baixa a imagem avisando o andamento. → (ok, texto). `stop()` verdadeiro encerra o download na hora."""
        out = ""
        for n in range(attempts):
            ok, out = self._pull_once(ref, on_update, stop)
            if ok or stop() or not TRANSIENT.search(out):
                return ok, out
            if n + 1 < attempts:
                time.sleep(2 * (n + 1))          # as camadas já baixadas ficam guardadas: a nova tentativa continua dali
        return False, out

    def _pull_once(self, ref, on_update, stop):
        master, slave = pty.openpty()
        proc = None
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 200, 0, 0))
            try:
                proc = subprocess.Popen(["docker", "pull", ref], stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, env={**self._env(), "TERM": "xterm"}, start_new_session=True)
            except FileNotFoundError:
                return False, "docker não encontrado no PATH"
            finally:
                os.close(slave)
            return self._follow(proc, master, on_update, stop)
        finally:
            os.close(master)
            if proc and proc.poll() is None:
                proc.kill()
            if proc:
                proc.wait()

    @staticmethod
    def _follow(proc, master, on_update, stop):
        prog, rest, tail = PullProgress(), "", []
        begin = heard = time.time()
        shown = 0.0
        while True:
            if stop():
                return False, "cancelado"
            now = time.time()
            if now - heard > IDLE_SECONDS or now - begin > MAX_SECONDS:
                return False, "timeout: o download parou de andar"
            if select.select([master], [], [], 0.5)[0]:
                data = b""
                with contextlib.suppress(OSError):       # no Linux, o fim do processo aparece como erro de leitura
                    data = os.read(master, 65536)
                if not data:
                    break
                heard = now
                *lines, rest = re.split(r"[\r\n]+", rest + data.decode("utf-8", "replace"))
                for ln in lines:
                    if not prog.feed(ln) and ANSI.sub("", ln).strip():
                        tail = [*tail, ANSI.sub("", ln).strip()][-12:]
            if prog.layers and now - shown > 0.4:
                shown = now
                on_update(prog.snapshot())
        rc = proc.wait(30)
        if prog.layers:
            on_update(prog.snapshot())
        return rc == 0, "\n".join([*tail, ANSI.sub("", rest).strip()]).strip()[-1500:]
