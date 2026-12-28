"""Vulnerabilidades conhecidas (CVE) da imagem pronta, com o Trivy: o programa instalado na máquina ou, sem ele, a imagem oficial.

A lista de vulnerabilidades fica num volume próprio, então só a primeira varredura do dia baixa algo. Sem internet vale a última lista;
se nem ela existir, a varredura é dada como não executada (nunca como "imagem limpa" nem como "imagem vulnerável").
"""
import json
import os
import re
import shutil
import threading
import uuid
from contextlib import contextmanager

from . import halt, progress
from .imagepull import BarProgress

TRIVY_IMAGE = os.environ.get("PANEL_TRIVY_IMAGE") or "aquasec/trivy:0.77.0"
CACHE_VOLUME = "tb-trivy-cache"
FOUND = 10          # código de saída pedido ao Trivy quando há achado: qualquer outro diferente de zero é falha dele
ARGS = ["image", "--quiet", "--scanners", "vuln", "--severity", "CRITICAL", "--ignore-unfixed", "--exit-code", str(FOUND), "--format", "json", "--skip-version-check"]
OFFLINE = ["--skip-db-update", "--skip-java-db-update"]
FETCH_DB = ["image", "--download-db-only", "--skip-version-check"]      # o Trivy só baixa se a lista daqui venceu (ela vale um dia)
SCAN_NAME = "tb-varredura-"         # o nome do container diz quem está usando o processador (busy.py)
WAIT_SECONDS = 900                  # quanto uma publicação espera pelo scanner e pela lista
SHOWN = 15


def summary(out):
    """Texto curto a partir do JSON do Trivy: um achado por linha, com a versão que corrige."""
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return out.strip()[-1500:]
    seen = []
    for r in data.get("Results") or []:
        for v in r.get("Vulnerabilities") or []:
            line = f"  {v.get('VulnerabilityID', '?')}  {v.get('PkgName', '?')} {v.get('InstalledVersion', '')} → corrigida em {v.get('FixedVersion') or '?'}"
            if line not in seen:
                seen.append(line)
    more = [f"  … e mais {len(seen) - SHOWN}"] if len(seen) > SHOWN else []
    return "\n".join(["vulnerabilidades CRITICAL com correção disponível:", *seen[:SHOWN], *more]) if seen else "nenhuma vulnerabilidade CRITICAL com correção disponível"


FROM_BASE = re.compile(r"(?:^|/)usr/(?:local/)?lib/node_modules/(?:npm|corepack|yarn)/")      # os pacotes do próprio npm vêm com a imagem do Node


class Found(str):
    """O resumo da varredura, que também sabe de onde vêm os achados."""
    __slots__ = ("origins",)

    def __new__(cls, text, origins=()):
        self = super().__new__(cls, text)
        self.origins = set(origins)
        return self


def origins(out):
    """De onde vêm os achados: {"base"} para o sistema da imagem base, {"pacote"} para o que o projeto instala."""
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return set()
    return {"base" if r.get("Class") == "os-pkgs" or FROM_BASE.search(v.get("PkgPath") or "") else "pacote"
            for r in data.get("Results") or [] for v in r.get("Vulnerabilities") or []}


def last_words(out):
    """A linha que diz o que houve. O Docker fecha os erros dele com uma dica de ajuda, que não explica nada."""
    lines = [x for x in out.strip().splitlines() if x.strip() and "--help" not in x]
    return lines[-1].strip()[-400:] if lines else "sem detalhes"


class ImageScanMixin:
    _scan_lock = threading.Lock()       # o Trivy não aceita duas varreduras usando a mesma pasta de cache

    @contextmanager
    def _scan_turn(self):
        while not self._scan_lock.acquire(timeout=0.5):
            progress.say("Esperando outra varredura terminar")
            halt.check()
        try:
            yield
        finally:
            self._scan_lock.release()

    def _trivy_command(self, args):
        """(argumentos do Docker, nome do container)."""
        proxy = [x for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY") if os.environ.get(k) for x in ("-e", k)]
        if any(re.search(r"//(localhost|127\.)", os.environ.get(k, "")) for k in ("HTTP_PROXY", "HTTPS_PROXY")):
            proxy += ["--network", "host"]        # proxy que só escuta nesta máquina: da rede do Docker não se chega nele
        name = SCAN_NAME + uuid.uuid4().hex[:12]
        return ["run", "--rm", "--name", name, *proxy, "-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", f"{CACHE_VOLUME}:/root/.cache/trivy", TRIVY_IMAGE, *args], name

    def _trivy(self, args):
        if shutil.which("trivy"):
            return self._run_raw(["trivy", *args])
        return self._run(self._trivy_command(args)[0], timeout=900)

    def scan_ready(self):
        """Deixa o scanner e a lista de vulnerabilidades prontos nesta máquina, com o andamento à vista. → (ok, texto)."""
        if not shutil.which("trivy") and not self.image_exists(TRIVY_IMAGE):
            ok, out = self.bring(TRIVY_IMAGE, "o scanner de vulnerabilidades", lambda: self.pull_said(TRIVY_IMAGE, "o scanner de vulnerabilidades", attempts=2), WAIT_SECONDS)
            if not ok:
                return False, out
        return self.bring("trivy-db", "a lista de vulnerabilidades", self._fetch_db, WAIT_SECONDS)

    def _fetch_db(self):
        what = "a lista de vulnerabilidades"
        with self._scan_turn():
            progress.say("Conferindo " + what)
            args, name = self._trivy_command(FETCH_DB)
            local = shutil.which("trivy")
            ok, out = self._watched(["trivy", *FETCH_DB] if local else ["docker", *args], BarProgress(), lambda snap: progress.say(progress.download(what, snap)), lambda: False, 300)
            if not ok and not local:
                self._run(["rm", "-f", name], timeout=60)       # parar de esperar pelo comando não para o container
        return ok, out

    def scan_image(self, image):
        """→ (sem CVE crítica corrigível, resumo, a varredura rodou)."""
        ready, why = self.scan_ready()
        with self._scan_turn():
            progress.say("Procurando vulnerabilidades na imagem")
            rc, out = self._trivy([*ARGS, *(OFFLINE[:1] if ready else OFFLINE), image])
            if ready and rc not in (0, FOUND):          # projeto em Java: a lista própria dele pode não ter baixado
                rc, again = self._trivy([*ARGS, *OFFLINE, image])
                out = again if rc in (0, FOUND) else out
        if rc not in (0, FOUND):
            return True, last_words(out if ready else why), False
        return rc == 0, Found(summary(out), origins(out)), True
