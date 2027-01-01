"""Ligar e desligar o Prometheus, o Alertmanager e o Grafana pela tela, sem terminal.

Ligar faz o mesmo que o `opsteira.sh up`: abre a porta de métricas do painel para os containers, grava o token que o Prometheus usa, cria a
senha do Grafana, sobe os containers da pasta monitoring/ e cadastra os endereços. Desligar remove só esses containers; o histórico fica."""
import os
import re
import secrets
import threading
import time
from typing import Any

from .area import Area
from .monversions import COMPOSE, wanted_images

URLS = {"grafana_url": "http://127.0.0.1:3001", "prometheus_url": "http://127.0.0.1:9090", "alertmanager_url": "http://127.0.0.1:9093"}
METRICS_PORT = 9101             # o mesmo do prometheus.yml
TOKEN = "panel.token"           # nosec B105: nome do arquivo
READY_SECONDS = 120


def explain(out):
    """O motivo em uma frase, a partir do que o Docker respondeu."""
    low = out.lower()
    port = re.search(r"(?:127\.0\.0\.1|0\.0\.0\.0|\[::\]):(\d+)[^\n]*(?:already (?:allocated|in use)|bind)", low)
    if "already allocated" in low or "address already in use" in low:
        return f"a porta {port[1] if port else 'do monitoramento'} já está em uso por outro programa desta máquina"
    if "no space left" in low:
        return "não há espaço em disco para baixar os programas (cerca de 3 GB)"
    if "no such host" in low or "timeout" in low or "tls handshake" in low:
        return "não deu para baixar os programas: confira a internet do servidor"
    return out.strip()[-400:] or "o Docker não explicou o motivo"


class MonStackMixin(Area):
    _mon_update: Any            # de monversions.py: uma troca de versão por vez, por qualquer dos dois caminhos

    metrics_listener = None      # a porta de métricas aberta por este processo, quando não veio da configuração

    # ------------------------------------------------------------------ a porta que o Prometheus lê
    def metrics_address(self) -> tuple[Any, Any] | None:
        """(endereço, porta) das métricas: o da configuração do painel ou o que foi escolhido ao ligar pela tela."""
        if self.cfg.metrics_bind and self.cfg.metrics_port:
            return self.cfg.metrics_bind, self.cfg.metrics_port
        return (self.db.setting("metrics_bind"), METRICS_PORT) if self.db.setting("metrics_bind") else None

    def open_metrics(self) -> None:
        """Abre a porta agora, sem reiniciar o painel. Roda no processo das telas, que é quem atende."""
        if self.metrics_address():
            if self.metrics_listener or self.cfg.metrics_port:
                return
        else:
            bind = self.engine.bridge_address()
            if not bind:
                raise self.Error("não deu para descobrir o endereço da rede do Docker nesta máquina", 409)
            self.db.set_setting("metrics_bind", bind)
        from .api import serve_metrics
        try:
            server = serve_metrics(self.p)
        except OSError as e:
            self.db.set_setting("metrics_bind", "")
            raise self.Error(f"a porta {METRICS_PORT} já está em uso por outro programa desta máquina", 409) from e
        self.metrics_listener = server
        threading.Thread(target=server.serve_forever, daemon=True, name="metricas").start()

    # ------------------------------------------------------------------ situação
    def monitoring_state(self, actor) -> dict[str, Any]:
        self.require(actor, "dev")
        on = sorted(self._mon_running())
        return {"on": on, "total": len(self._mon_services()), "password": bool(on) and actor["role"] == "admin", **(self._mon_update or {"running": False, "error": ""})}

    def _mon_services(self) -> list[Any]:
        try:
            return sorted(wanted_images((self.mon_dir / COMPOSE).read_text()))
        except OSError:
            return []

    def grafana_password(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        grafana = self._mon_running().get("grafana")
        if not grafana:
            raise self.Error("o Grafana desta pasta não está ligado", 404)
        self.db.audit(actor["username"], "monitoramento.senha_vista", "grafana")
        return {"username": "admin", "password": self.engine.container_env(grafana["name"], "GF_SECURITY_ADMIN_PASSWORD")}

    # ------------------------------------------------------------------ ligar
    def monitoring_on(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        if not self._mon_services():
            raise self.Error("a pasta monitoring/ não está completa nesta instalação", 409)
        self.open_metrics()
        return self.monitoring_start(actor)

    def monitoring_start(self, actor) -> dict[str, Any]:
        return self._mon_job("start", actor, self._mon_start)

    def monitoring_off(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        out = self.monitoring_stop(actor)
        if self.metrics_listener and self.db.setting("metrics_bind"):        # a porta que só existia para o Prometheus fecha junto
            self.db.set_setting("metrics_bind", "")
            server, self.metrics_listener = self.metrics_listener, None
            server.shutdown()
            server.server_close()
        return out

    def monitoring_stop(self, actor) -> dict[str, Any]:
        return self._mon_job("stop", actor, self._mon_stop)

    def _mon_job(self, kind, actor, work) -> dict[str, Any]:
        self.require(actor, "admin")
        with self.p._mu:
            if (self._mon_update or {}).get("running"):
                raise self.Error("já há uma mudança no monitoramento em andamento", 409)
            self._mon_update = {"running": True, "error": "", "kind": kind}

        def run() -> None:
            error = ""
            try:
                error = work()
            except Exception as e:  # noqa: BLE001
                error = str(e)[:400]
            finally:
                self._mon_update = {"running": False, "error": error, "kind": kind}
                self.__dict__.pop("_mon_stack", None)
                self.db.audit(actor["username"], "monitoramento.ligado" if kind == "start" else "monitoramento.desligado", "falhou" if error else "ok", error)
        threading.Thread(target=run, daemon=True, name="monitoramento-" + kind).start()
        return {"ok": True}

    def _grafana_secret(self):
        """A senha do Grafana só vale na primeira partida dele: depois, é preciso repetir a mesma."""
        password = os.environ.get("GRAFANA_ADMIN_PASSWORD") or self.db.setting("grafana_password")
        if not password:
            password = secrets.token_urlsafe(18)
            self.db.set_setting("grafana_password", password)
        return password

    def _write_token(self) -> None:
        path = self.mon_dir / TOKEN
        if path.is_dir():            # o Docker cria uma pasta no lugar do arquivo quando ele falta na hora de subir
            path.rmdir()
        path.write_text(self.metrics_token())
        path.chmod(0o644)            # o Prometheus roda com outro usuário; o token só vale para as métricas

    def _mon_start(self):
        self._write_token()
        ok, out = self.engine.compose_refresh(self.mon_dir, COMPOSE, self._mon_services(), {"GRAFANA_ADMIN_PASSWORD": self._grafana_secret()})
        if not ok:
            return explain(out)
        for key, url in URLS.items():
            if not self.db.setting(key):
                self.db.set_setting(key, url)
        waiting, end = {"grafana_url": "/api/health", "prometheus_url": "/-/ready"}, time.time() + READY_SECONDS
        while waiting and time.time() < end and not self.p.stop_flag.is_set():
            waiting = {k: p for k, p in waiting.items() if self.mon_fetch(self.db.setting(k).rstrip("/") + p)[0] != 200}
            if waiting:
                self.p.stop_flag.wait(2)
        return "" if not waiting else "os programas subiram, mas ainda não responderam; veja a aba Prometheus daqui a pouco"

    def _mon_stop(self):
        ok, out = self.engine.compose_remove(self.mon_dir, COMPOSE, {"GRAFANA_ADMIN_PASSWORD": "sem-uso"})
        if not ok:
            return explain(out)
        for key, url in URLS.items():
            if self.db.setting(key) in (url, url.replace("127.0.0.1", "localhost")):
                self.db.set_setting(key, "")
        return ""
