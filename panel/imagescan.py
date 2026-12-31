"""Vulnerabilidades conhecidas (CVE) da imagem pronta, com o Trivy: o programa instalado na máquina ou, sem ele, a imagem oficial.

A lista de vulnerabilidades fica num volume próprio e é renovada uma vez por dia, sem segurar quem publica. Sem internet vale a última lista;
se nem ela existir, a varredura é dada como não executada (nunca como "imagem limpa" nem como "imagem vulnerável").
"""
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from . import halt, progress
from .imagepull import BarProgress
from .part import Part

TRIVY_IMAGE = os.environ.get("PANEL_TRIVY_IMAGE") or "aquasec/trivy:0.77.0"
CACHE_VOLUME = "tb-trivy-cache"
FOUND = 10          # código de saída pedido ao Trivy quando há achado: qualquer outro diferente de zero é falha dele
ARGS = ["image", "--quiet", "--scanners", "vuln", "--severity", "CRITICAL", "--ignore-unfixed", "--exit-code", str(FOUND), "--format", "json", "--skip-version-check", "--timeout", "14m"]
OFFLINE = ["--skip-db-update", "--skip-java-db-update"]
FETCH_DB = ["image", "--download-db-only", "--skip-version-check", "--timeout", "3h"]     # o normal do Trivy é desistir em 5 minutos: em internet lenta, os 160 MB nunca chegavam
SOURCES = ("mirror.gcr.io/aquasec/trivy-db:2", "ghcr.io/aquasecurity/trivy-db:2")         # as duas são do próprio Trivy, que não troca de uma para a outra quando o tempo acaba
SWAP = 'test -s "$1/nova/db/trivy.db" && test -s "$1/nova/db/metadata.json" && rm -rf "$1/db" && mv "$1/nova/db" "$1/db" && rm -rf "$1/nova"'
LIST = "a lista de vulnerabilidades"
STALL_SECONDS = 120                 # sem receber nada há tanto tempo: tenta a outra origem
OLD_DAYS = 7                        # até aqui, a lista anterior serve enquanto a nova baixa
LIST_WAIT = 300                     # quanto uma publicação espera pela primeira lista; depois ela segue, e a imagem é conferida mais tarde
SCAN_NAME = "tb-varredura-"         # o nome do container diz quem está usando o processador (busy.py)
WAIT_SECONDS = 900                  # quanto uma publicação espera pelo scanner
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
        self.origins = set(origins)      # type: ignore[attr-defined]
        return self


def origins(out) -> set[Any]:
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


def local_cache():
    """A pasta do Trivy instalado na máquina, pela mesma regra dele."""
    base = Path.home() / "Library/Caches" if sys.platform == "darwin" else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return os.environ.get("TRIVY_CACHE_DIR") or str(base / "trivy")


class ImageScanMixin(Part):
    _scan_lock = threading.Lock()       # o Trivy não aceita duas varreduras usando a mesma pasta de cache

    @contextmanager
    def _scan_turn(self) -> Iterator[None]:
        while not self._scan_lock.acquire(timeout=0.5):
            progress.say("Esperando outra varredura terminar")
            halt.check()
        try:
            yield
        finally:
            self._scan_lock.release()

    def _trivy_command(self, args) -> tuple[list[Any], Any]:
        """(argumentos do Docker, nome do container)."""
        proxy = [x for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "TRIVY_DB_REPOSITORY") if os.environ.get(k) for x in ("-e", k)]
        if any(re.search(r"//(localhost|127\.)", os.environ.get(k, "")) for k in ("HTTP_PROXY", "HTTPS_PROXY")):
            proxy += ["--network", "host"]        # proxy que só escuta nesta máquina: da rede do Docker não se chega nele
        name = SCAN_NAME + uuid.uuid4().hex[:12]
        return ["run", "--rm", "--name", name, *proxy, "-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", f"{CACHE_VOLUME}:/root/.cache/trivy", TRIVY_IMAGE, *args], name

    def _trivy(self, args):
        if shutil.which("trivy"):
            return self._run_raw(["trivy", *args])
        return self._run(self._trivy_command(args)[0], timeout=900)

    def _in_cache(self, script):
        """(comando completo, nome do container): roda `script` onde o Trivy e a pasta dele estão. A pasta chega em $1."""
        if shutil.which("trivy"):
            return ["sh", "-c", script, "sh", local_cache()], ""
        args, name = self._trivy_command([])
        return ["docker", *args[:-1], "--entrypoint", "sh", args[-1], "-c", script, "sh", "/root/.cache/trivy"], name

    def _cache_run(self, script):
        cmd = self._in_cache(script)[0]
        return self._run(cmd[1:], timeout=300) if cmd[0] == "docker" else self._run_raw(cmd)

    def _list_times(self):
        """Quando a lista desta máquina foi feita e até quando ela vale. Sem lista: (0, 0)."""
        rc, out = self._cache_run('test -s "$1/db/trivy.db" && cat "$1/db/metadata.json"')
        try:
            meta = json.loads(out[out.index("{"):]) if rc == 0 else {}
            made, until, got = (datetime.fromisoformat(meta[k][:19] + "+00:00").timestamp() for k in ("UpdatedAt", "NextUpdate", "DownloadedAt"))
        except (ValueError, KeyError, TypeError):
            return 0, 0
        return made, max(until, got + 3600)

    def _scanner(self):
        if shutil.which("trivy") or self.image_exists(TRIVY_IMAGE):
            return True, ""
        return self.bring(TRIVY_IMAGE, "o scanner de vulnerabilidades", lambda: self.pull_said(TRIVY_IMAGE, "o scanner de vulnerabilidades", attempts=2), WAIT_SECONDS)

    def scan_ready(self, wait=None):
        """Deixa o scanner e a lista do dia prontos nesta máquina, com o andamento à vista. → (ok, texto)."""
        ok, out = self._scanner()
        if not ok or self._list_times()[1] > time.time():
            return ok, out
        return self.bring("trivy-db", LIST, self._fetch_db, wait)

    def _list_for_scan(self):
        """A lista para uma publicação que está esperando: a desta máquina, se for recente, enquanto a nova vem por trás. → (há lista, texto)."""
        ok, out = self._scanner()
        if not ok:
            return False, out
        made, until = self._list_times()
        if until > time.time():
            return True, ""
        if time.time() - made < OLD_DAYS * 86400:
            self.errand("trivy-db", self._fetch_db)
            return True, ""
        ok, out = self.bring("trivy-db", LIST, self._fetch_db, LIST_WAIT)
        return ok or bool(made), out

    def _fetch_db(self) -> tuple[bool, Any]:
        """Baixa a lista em uma pasta à parte e só então troca: quem estiver varrendo continua com a antiga."""
        out = ""
        for order in (SOURCES, SOURCES[::-1]):
            ok, out = self._fetch_from(order)
            if ok:
                with self._scan_turn():
                    rc, out = self._cache_run(SWAP)
                return rc == 0, out
        return False, out

    def _fetch_from(self, order) -> tuple[Any, Any]:
        progress.say("Conferindo " + LIST)
        repos = "" if os.environ.get("TRIVY_DB_REPOSITORY") else "--db-repository " + ",".join(order)
        cmd, name = self._in_cache(f'rm -rf "$1/nova"; trivy --cache-dir "$1/nova" {" ".join(FETCH_DB)} {repos}')
        bar, seen = BarProgress(), [-1.0, time.time()]

        def stuck() -> bool:
            if bar.done != seen[0]:
                seen[:] = bar.done, time.time()
            unpacking = bar.total and bar.done >= bar.total
            return not unpacking and time.time() - seen[1] > STALL_SECONDS
        ok, out = self._watched(cmd, bar, lambda snap: progress.say(progress.download(LIST, snap)), stuck, 900)
        if not ok and name:
            self._run(["rm", "-f", name], timeout=60)       # parar de esperar pelo comando não para o container
        return ok, "timeout: o download da lista de vulnerabilidades parou de andar" if out == "cancelado" else out

    def scan_image(self, image) -> tuple[bool, Any, bool]:
        """→ (sem CVE crítica corrigível, resumo, a varredura rodou)."""
        ready, why = self._list_for_scan()
        if not ready:
            return True, last_words(why), False
        with self._scan_turn():
            progress.say("Procurando vulnerabilidades na imagem")
            rc, out = self._trivy([*ARGS, *OFFLINE[:1], image])
            if rc not in (0, FOUND):          # projeto em Java: a lista própria dele pode não ter baixado
                rc, again = self._trivy([*ARGS, *OFFLINE, image])
                out = again if rc in (0, FOUND) else out
        if rc not in (0, FOUND):
            return True, last_words(out), False
        return rc == 0, Found(summary(out), origins(out)), True
