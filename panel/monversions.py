"""Versões do Prometheus, do Grafana e dos outros programas de monitoramento.

A atualização do painel traz o arquivo com as versões novas, mas os containers continuam nas antigas até alguém recriá-los. Aqui o painel
compara as duas, avisa na tela e recria quando o administrador pede. Só mexe nos containers criados por esta pasta; os dados ficam nos volumes."""
import re
import threading
from typing import Any

from .area import Area

COMPOSE = "docker-compose.yml"
SERVICE = re.compile(r"^  ([a-z][\w-]*):\n(?:    .*\n|\n)*?    image: (\S+)", re.M)
NAMES = {"prometheus": "Prometheus", "alertmanager": "Alertmanager", "grafana": "Grafana", "cadvisor": "cAdvisor", "node-exporter": "Node exporter"}


def wanted_images(text) -> dict[str, Any]:
    return dict(SERVICE.findall(text))


def tag(image):
    return image.rpartition(":")[2].lstrip("v")


class MonVersionsMixin(Area):
    _mon_update: Any = None

    def _mon_running(self) -> dict[Any, Any]:
        """{serviço: {"name", "image", "want"}} do que está no ar e veio desta pasta."""
        try:
            wanted = wanted_images((self.mon_dir / COMPOSE).read_text())
        except OSError:
            return {}
        return {s: {**c, "want": wanted[s]} for s, c in self.engine.compose_here(self.mon_dir).items() if s in wanted}

    def monitoring_versions(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        job = self._mon_update or {"running": False, "error": ""}
        old = [{"name": NAMES.get(s, s), "from": tag(c["image"]), "to": tag(c["want"])} for s, c in sorted(self._mon_running().items()) if c["image"] != c["want"]]
        return {"old": old, **job}

    def monitoring_update(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        with self.p._mu:
            if (self._mon_update or {}).get("running"):
                raise self.Error("a atualização do monitoramento já está em andamento", 409)
            self._mon_update = {"running": True, "error": ""}
        threading.Thread(target=self._mon_update_job, args=(actor["username"],), daemon=True, name="monitoramento-versoes").start()
        return {"ok": True}

    def _mon_update_job(self, who) -> None:
        error = "nenhum container de monitoramento foi criado por esta pasta"
        try:
            running = self._mon_running()
            if running:
                # o Compose exige a senha do Grafana; reaproveitar a do container evita recriar com outra
                password = self.engine.container_env(running["grafana"]["name"], "GF_SECURITY_ADMIN_PASSWORD") if "grafana" in running else ""
                ok, out = self.engine.compose_refresh(self.mon_dir, COMPOSE, sorted(running), {"GRAFANA_ADMIN_PASSWORD": password or "sem-uso"})
                error = "" if ok else out[-400:]
        except Exception as e:
            error = str(e)[:400]
        finally:
            self._mon_update = {"running": False, "error": error}
            self.__dict__.pop("_mon_stack", None)
            self.db.audit(who, "monitoramento.versoes", "falhou" if error else "ok", error)
