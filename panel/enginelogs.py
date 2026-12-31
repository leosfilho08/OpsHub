"""Logs dos containers: leitura linha a linha para a busca, e o limite de tamanho no disco."""
import contextlib
import os
import subprocess
import threading
from collections.abc import Iterator
from typing import Any

from .part import Part


class LogPipeMixin(Part):
    """Lê a saída de um comando linha a linha, sem guardar o log inteiro na memória."""

    @contextlib.contextmanager
    def _pipe_lines(self, command, seconds, env=None) -> Iterator[tuple[Any, dict[str, Any]]]:
        """Linhas da mais antiga à mais nova. Passou do tempo: a leitura para onde está.

        Entrega `(linhas, estado)`; no fim, `estado["cut"]` diz se faltou ler e `estado["error"]` traz o motivo quando nada pôde ser lido."""
        state = {"cut": False, "error": ""}
        try:
            p: Any = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        except OSError as e:
            state["error"] = str(e)
            yield iter(()), state
            return

        def expire() -> None:
            state["cut"] = True
            p.kill()
        timer = threading.Timer(seconds, expire)
        timer.daemon = True
        timer.start()

        def lines() -> Iterator[str]:
            last = b""
            for raw in p.stdout:
                last = raw
                yield raw.decode(errors="replace").rstrip("\r\n")
            if p.wait() not in (0, -9):
                state["error"] = last.decode(errors="replace").strip()[-200:]
        try:
            yield lines(), state
        finally:
            timer.cancel()
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.wait()


class DockerLogsMixin(LogPipeMixin):
    # 3 arquivos deste tamanho por container. Vazio = vale o que estiver no daemon.json do Docker
    log_max = os.environ.get("PANEL_LOG_MAX", "20m")

    def _log_options(self) -> dict[Any, Any]:
        """Sem isto, o Docker guarda o log inteiro para sempre e um container falante enche o disco. Vazio = o log vai para outro lugar (journald, syslog…)."""
        if not self.log_max:
            return {}
        if not hasattr(self, "_log_driver"):
            rc, out = self._run(["info", "--format", "{{.LoggingDriver}}"], timeout=15)
            if rc != 0:
                return {}
            self._log_driver = out.strip()
        return {"max-size": self.log_max, "max-file": "3"} if self._log_driver in ("json-file", "local") else {}

    def _log_args(self) -> list[Any]:
        return [x for k, v in self._log_options().items() for x in ("--log-opt", f"{k}={v}")]

    def _with_log_limit(self, services):
        """O mesmo limite nos serviços de um Docker Compose."""
        opts = self._log_options()
        return {n: {**s, "logging": {"driver": self._log_driver, "options": opts}} for n, s in services.items()} if opts else services

    def log_lines(self, name, since=None, until=None, tail=None, seconds=15):
        when = [*(["--tail", str(tail)] if tail else []), *(["--since", str(int(since))] if since else []), *(["--until", str(int(until))] if until else [])]
        return self._pipe_lines(["docker", "logs", "--timestamps", *when, name], seconds, self._env())
