"""O painel parou no meio de alguma coisa (queda de energia, falta de memória, atualização): ao abrir de novo, ele termina o que ficou pela metade.

Uma publicação interrompida fica registrada como falha, com o motivo, e a versão anterior volta nas réplicas que já tinham sido trocadas. A que
ainda esperava a vez de construir não tinha mexido em nada: recomeça do início. Só o
processo que serve o painel faz isto: um comando no terminal também abre o banco, e não pode encerrar o que o painel está fazendo."""
import time
from typing import Any

from .area import Area
from .logs import get_logger

DOCKER_RETRY = 10            # depois de ligar a máquina, o Docker pode demorar mais que o painel
WHY = "o painel parou no meio desta operação"


class AfterCrashMixin(Area):
    def finish_interrupted(self) -> list[Any]:
        """Registros que ficaram "em andamento" sem ninguém trabalhando neles. Devolve as publicações interrompidas, já reservadas."""
        before, now = (self.p.started_at,), time.time()
        self.db.x("UPDATE cron_runs SET status='failed', finished_at=?, log=log||? WHERE status='running' AND started_at<?", (now, f"\n{WHY}", *before))
        self.db.x("UPDATE infra_runs SET status='failed', finished_at=? WHERE status='running' AND started_at<?", (now, *before))
        self.db.x("UPDATE backups SET status='failed', note='interrompido: o painel parou no meio' WHERE status='running' AND created_at<?", before)
        rows = self.db.q("SELECT id, app_id, status, image, trigger FROM deployments WHERE status IN ('queued','running','waiting') AND started_at<? ORDER BY id", before)
        with self.p._mu:
            self.p._running.update(r["app_id"] for r in rows)          # ninguém publica por cima antes de a versão anterior voltar
        return rows

    def recover_deploys(self, rows) -> None:
        log = get_logger(self.cfg.logs_dir, "panel")
        while rows and not self.engine.available()[0]:
            if self.p.stop_flag.wait(DOCKER_RETRY):
                return
        self.p.tools.clean()
        for app_id in dict.fromkeys(r["app_id"] for r in rows):
            try:
                mine = [r for r in rows if r["app_id"] == app_id]
                again = mine.pop() if self._only_waited(mine[-1]) else None
                for r in mine:
                    self._recover_deploy(r["id"])
                if again:
                    self._start_over(again["id"])
                    continue                    # a publicação que recomeçou solta a aplicação quando terminar
            except Exception:  # noqa: BLE001
                log.exception("recuperar as publicações interrompidas da aplicação %s falhou", app_id)
                self.db.x("UPDATE deployments SET status='failed', finished_at=?, note=? WHERE app_id=? AND status IN ('queued','running','waiting') AND started_at<?",
                          (time.time(), f"{WHY}; confira se a aplicação está no ar", app_id, self.p.started_at))
            self.release(app_id)

    @staticmethod
    def _only_waited(row) -> bool:
        """Estava na fila de workqueue.py. Rollback e escala já nascem com a imagem e não passam por ela."""
        return row["status"] == "queued" and not row["image"] and row["trigger"] != "promote"

    def _start_over(self, did) -> None:
        self.db.x("UPDATE stages SET status='pending', started_at=NULL, finished_at=NULL, log='', doing='', slow_at=NULL WHERE deployment_id=?", (did,))
        self.db.x("UPDATE deployments SET note='' WHERE id=?", (did,))
        self._spawn(did)

    def _recover_deploy(self, did) -> None:
        run = self._pipeline(did)
        slug, web = run.slug, run.app["kind"] in ("web", "worker")
        self.db.x("UPDATE deployments SET approval='expired' WHERE id=? AND approval='pending'", (did,))
        self.db.x("UPDATE stages SET status='failed', doing='', finished_at=?, log=log||? WHERE deployment_id=? AND status='running'", (time.time(), f"\n{WHY}", did))
        if web:
            for name in (f"tb-{slug}-cand", f"tb-{slug}-canary", *(f"tb-{slug}-green{i}" for i in range(run.app["replicas"]))):
                if self.engine.status(name) != "absent":
                    self.engine.stop(name)
        if run.app["kind"] != "cron":
            run.touched = [pl for pl in run._placements() if self._was_touched(run, pl)]
        run._on_failure(WHY)
        self.p.machines.sync_proxy()

    def _was_touched(self, run, pl) -> bool:
        """A réplica que continua no ar com a versão anterior fica como está: recriar todas derrubaria a aplicação à toa."""
        if pl.get("k8s") or run.app["kind"] == "compose":
            return True
        seen = self.engine.for_server(pl["server"]).inspect_runtime(pl["name"])
        return not (seen and seen["running"] and run.prev and seen["image"] == run.prev["image"])
