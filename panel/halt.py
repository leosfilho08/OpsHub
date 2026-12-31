"""Parar no meio uma publicação em andamento: o pedido chega por outra linha de execução e precisa encerrar o build ou a espera que está rodando.

A linha da publicação fica ligada a um `Stop`. Quem demora (docker, git, esperas) passa por `run` e `sleep` daqui. O pedido encerra o que estiver
rodando e levanta `Cancelled` uma vez só; depois disso os comandos voltam a funcionar, porque a limpeza também usa o Docker. Dentro de `firm()`
nada é cortado: um backup, uma migração do banco ou a troca de uma réplica termina antes de a publicação parar."""
import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from typing import Any

TERM_SECONDS = 5            # o que não encerrar com o pedido educado é encerrado à força

_line = threading.local()


class Cancelled(Exception):
    """Alguém cancelou esta publicação."""


class Stop:
    def __init__(self) -> None:
        self.asked, self.who = threading.Event(), ""
        self._told, self._firm, self._proc, self._mu = False, 0, None, threading.Lock()

    def ask(self, who) -> None:
        with self._mu:
            self.who = self.who or who
            self.asked.set()
            if not self._firm:
                self._kill()

    def check(self) -> None:
        if self.asked.is_set() and not self._told:
            self._told = True
            raise Cancelled(self.who)

    def _kill(self) -> None:
        proc = self._proc
        if not proc:
            return
        _signal(proc, signal.SIGTERM)

        def force() -> None:
            if proc.poll() is None:
                _signal(proc, signal.SIGKILL)
        late = threading.Timer(TERM_SECONDS, force)
        late.daemon = True
        late.start()

    @contextlib.contextmanager
    def watching(self, proc) -> Iterator[None]:
        with self._mu:
            self._proc = proc
            if self.asked.is_set() and not self._told and not self._firm:
                self._kill()
        try:
            yield
        finally:
            with self._mu:
                self._proc = None

    @contextlib.contextmanager
    def firm(self) -> Iterator[None]:
        with self._mu:
            self._firm += 1
        try:
            yield
        finally:
            with self._mu:
                self._firm -= 1


def _signal(proc, sig) -> None:
    """Para o grupo inteiro: o `docker build` é um programa que chama outro, e o filho seguraria a saída aberta."""
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, sig)


def current():
    return getattr(_line, "stop", None)


@contextlib.contextmanager
def bound(stop) -> Iterator[Any]:
    _line.stop = stop
    try:
        yield stop
    finally:
        _line.stop = None


def sleep(seconds) -> None:
    check()
    stop = current()
    if not stop or stop.asked.is_set():         # já avisado: é a limpeza que espera
        time.sleep(seconds)
    elif stop.asked.wait(seconds):
        stop.check()


def check() -> None:
    stop = current()
    if stop:
        stop.check()


def run(args, *, input=None, timeout=None, capture_output=False, **kw):  # noqa: A002 - os mesmos nomes de subprocess.run
    """subprocess.run que o cancelamento da publicação encerra. Fora de uma publicação, é o próprio subprocess.run."""
    stop = current()
    if not stop:
        return subprocess.run(args, input=input, timeout=timeout, capture_output=capture_output, **kw)
    if not stop._firm:
        stop.check()
    if capture_output:
        kw.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if input is not None:
        kw["stdin"] = subprocess.PIPE
    with subprocess.Popen(args, start_new_session=True, **kw) as proc, stop.watching(proc):
        try:
            out, err = proc.communicate(input, timeout=timeout)
        except BaseException:
            _signal(proc, signal.SIGKILL)
            raise
    if not stop._firm:
        stop.check()
    return subprocess.CompletedProcess(args, proc.returncode, out, err)
