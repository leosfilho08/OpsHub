"""Etapa demorando muito mais que o normal: quanto é o normal, o provável motivo e um aviso só.

O normal é a mediana das últimas vezes em que esta etapa deu certo nesta aplicação. Sem histórico, vale um tempo folgado para cada etapa.
Ficam de fora as etapas que esperam de propósito: a aprovação, o CI de fora e a troca gradual de tráfego."""
import statistics
import time
from typing import Any

from .area import Area
from .pipelinebase import STAGE_LABELS

WAITS = ("approval", "ci", "canary", "bluegreen")
FIRST = {"source": 120, "promote": 120, "candidate": 180, "smoke": 180, "scan": 240, "preflight": 300, "security": 300, "deploy": 300}       # sem histórico
OTHERS = 900
ENOUGH, LOOK = 3, 10                # quantas publicações formam um histórico, e quantas entram na conta
TIMES, EXTRA = 3, 60                # passa do normal quem levou o triplo e pelo menos um minuto a mais
FRESH = 90                          # segundos: a leitura do servidor ainda fala de agora
BUSY_CPU, BUSY_MEM = 85, 92
WHY = {
    "source": "a internet do servidor ou o serviço do Git está respondendo devagar",
    "preflight": "a imagem base está sendo baixada, ou o registry responde devagar",
    "scan": "o repositório tem muitos arquivos, ou a consulta de dependências na internet responde devagar",
    "test": "um teste ficou esperando algo que não chega, ou as dependências estão sendo baixadas",
    "build": "as dependências estão sendo baixadas de novo, sem aproveitar o build anterior",
    "security": "a imagem é grande, ou é um projeto em Java, que usa uma lista própria e maior",
    "publish": "o envio da imagem para o registry depende da internet do servidor",
    "backup": "o banco ou os arquivos cresceram desde a última cópia",
    "release": "a migração do banco está demorando ou espera outra que não terminou",
    "candidate": "a aplicação demora para ligar ou não responde na verificação de saúde",
    "deploy": "a aplicação demora para ligar ou não responde na verificação de saúde",
    "smoke": "a aplicação não responde na verificação de saúde",
    "verify": "um dos testes depois de publicar não termina",
}


def label(name):
    return STAGE_LABELS.get(name, name)


class SlowStageMixin(Area):
    def stage_normal(self, app_id, name):
        """(quanto costuma levar ou None, a partir de quando é demais), em segundos."""
        rows = self.db.q("""SELECT s.finished_at-s.started_at took FROM stages s JOIN deployments d ON d.id=s.deployment_id
                            WHERE d.app_id=? AND s.name=? AND s.status IN ('success','warning') AND s.finished_at IS NOT NULL ORDER BY s.id DESC LIMIT ?""", (app_id, name, LOOK))
        if len(rows) < ENOUGH:
            return None, FIRST.get(name, OTHERS)
        usual = statistics.median(r["took"] for r in rows)
        return usual, max(TIMES * usual, usual + EXTRA)

    def slow_stage(self, dep_id) -> dict[str, Any] | None:
        """A etapa que está passando do tempo agora, ou None: {name, label, seconds, normal, why}."""
        s = self.db.one("""SELECT s.name, s.started_at, s.doing, d.app_id FROM stages s JOIN deployments d ON d.id=s.deployment_id
                           WHERE s.deployment_id=? AND s.status='running' AND d.status='running' ORDER BY s.ord LIMIT 1""", (dep_id,))
        if not s or s["name"] in WAITS or not s["started_at"]:
            return None
        took, (usual, limit) = time.time() - s["started_at"], self.stage_normal(s["app_id"], s["name"])
        if took <= limit:
            return None
        return {"name": s["name"], "label": label(s["name"]), "seconds": round(took), "normal": round(usual, 1) if usual is not None else None, "why": self._slow_why(s)}

    def _slow_why(self, s) -> str:
        """Uma frase. Quem é de uma organização também a lê: nada de nomes de outras aplicações."""
        if s["doing"].startswith(("Baixando", "Descompactando")):
            return f"{s['doing']}. É um download que fica guardado: as próximas publicações não esperam por ele. Se o número não anda, confira a internet do servidor."
        why = WHY.get(s["name"], "o comando desta etapa ainda não terminou")
        h = self.db.one("SELECT * FROM host_samples WHERE ts>? ORDER BY ts DESC LIMIT 1", (time.time() - FRESH,))
        if h and h["cpu"] >= BUSY_CPU:
            return f"O processador do servidor está em {h['cpu']:.0f}%, e tudo nele fica mais lento. Também pode ser que {why}."
        if h and 100 * h["mem_used_mb"] / max(h["mem_total_mb"], 1) >= BUSY_MEM:
            return f"O servidor está quase sem memória livre, e tudo nele fica mais lento. Também pode ser que {why}."
        return f"Provável motivo: {why}."

    def slow_tick(self) -> None:
        """Avisa uma vez por etapa, para quem não está com a tela aberta."""
        for d in self.db.q("SELECT d.id, d.app_id, a.name FROM deployments d JOIN apps a ON a.id=d.app_id WHERE d.status='running'"):
            slow = self.slow_stage(d["id"])
            if not slow or not self.db.count_x("UPDATE stages SET slow_at=? WHERE deployment_id=? AND name=? AND slow_at IS NULL", (time.time(), d["id"], slow["name"])):
                continue
            usual = f" (o normal é {spell(slow['normal'])})" if slow["normal"] is not None else ""
            self.p.notifier.send("deploy.slow", f"{d['name']}: a etapa {slow['label']} está demorando", f"Já são {spell(slow['seconds'])}{usual}. {slow['why']}",
                               link=f"#/apps/{d['app_id']}/pipelines/{d['id']}", app_id=d["app_id"], about=f"deploy:{d['app_id']}")


def spell(seconds) -> str:
    s = round(seconds)
    if s < 1:
        return "menos de 1 s"
    return f"{s} s" if s < 60 else f"{s // 60} min" + (f" {s % 60} s" if s % 60 and s < 600 else "")
