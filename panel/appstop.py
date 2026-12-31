"""Parar uma aplicação e ligar de novo, sem que isso pareça uma queda."""
import time
from typing import Any

from . import compose
from .area import Area
from .errors import PanelError


class AppStopMixin(Area):
    def stop_app(self, actor, app_id) -> None:
        """Para os containers sem apagar nada: versão, variáveis e pastas guardadas ficam como estão."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if not a["current_deployment_id"]:
            raise PanelError("a aplicação ainda não foi publicada", 409)
        if a["stopped_at"]:
            raise PanelError("a aplicação já está parada", 409)
        with self.p.deploys._restart_slot(app_id):
            self.db.x("UPDATE apps SET stopped_at=? WHERE id=?", (time.time(), app_id))      # antes de parar: uma medição no meio do caminho não vira alarme
            fails = self._halt_all(a)
            if fails:
                self.db.x("UPDATE apps SET stopped_at=NULL WHERE id=?", (app_id,))
        self.db.audit(actor["username"], "app.parada", a["name"], "; ".join(fails) or "ok")
        if fails:
            raise PanelError("não consegui parar: " + "; ".join(fails), 502)
        self.p.monitoring.drop_app_alerts(app_id, tests=False)
        self.p._health.pop(app_id, None)

    def _halt_all(self, a) -> list[Any]:
        if a["kind"] == "cron":
            return []                       # não tem container fixo: basta não ligar nos horários
        if a["kind"] == "compose":
            targets = [(self.engine, c["name"]) for c in self.engine.compose_ps(compose.project(a["slug"])) if c.get("state") == "running"]
        else:
            targets = [(self.engine.for_server(pl["server"]), pl["name"]) for pl in self.p.machines.placements(a, persist=False)[0]]
        fails = []
        for eng, name in targets:
            eng.halt(name)
            if eng.status(name) == "running":
                fails.append(f"{name} continua ligado")
        return fails

    def start_app(self, actor, app_id) -> None:
        """Liga a versão que estava no ar, já com as variáveis de agora."""
        a = self.get_app(app_id)
        if not a["stopped_at"]:
            raise PanelError("a aplicação não está parada", 409)
        if a["kind"] == "cron":
            self.require(actor, "dev")
            self.app_running_again(app_id)
        else:
            self.p.deploys.restart_app(actor, app_id)
        self.db.audit(actor["username"], "app.ligada", a["name"])

    def app_running_again(self, app_id) -> None:
        self.db.x("UPDATE apps SET stopped_at=NULL WHERE id=? AND stopped_at IS NOT NULL", (app_id,))
