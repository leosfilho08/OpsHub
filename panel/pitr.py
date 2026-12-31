"""Voltar um PostgreSQL a um minuto exato.

O backup agendado guarda uma foto de tempos em tempos; o histórico guarda o que muda entre uma foto e outra. Para voltar, o painel monta o
momento escolhido em um banco de ensaio, faz dele um backup comum e só então, se for o caso, restaura esse backup. Assim o banco do ar
continua atendendo até a troca, e dá para voltar de novo, até para o momento anterior à volta. Os comandos estão em enginepitr.py."""
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from typing import Any

from . import dbengines, legacy
from .area import Area
from .backups import KEEP_AUTO, MOMENT
from .enginepitr import DEAD, HISTORY, READY, RECOVERING, SHORT
from .words import count

DAY = 86400
CHOICES = (0, 3, 7, 14, 30)
STUCK = 600                       # segundos sem conseguir guardar mudanças até virar alerta
RETRY = 3600                      # uma cópia completa que falhou espera isto para tentar de novo


def location(d) -> str:
    """Onde fica o histórico: no mesmo disco escolhido para os dados ou em um volume do Docker ao lado do deles."""
    return f"{os.path.dirname(d['data_base'])}/minuto-{d['name']}" if d["data_base"] else f"tb-minuto-{d['name']}"


def gap(days):
    """De quantos em quantos segundos fazer uma cópia completa: mais cópias ocupam disco, menos cópias deixam a volta demorada."""
    return max(1, days // 3) * DAY


class PitrMixin(Area):
    """`_pitr_jobs` guarda, por banco, o trabalho em andamento ou o resultado do último."""
    pitr_poll = 1.0
    pitr_timeout = 6 * 3600

    def _pitr_db(self, db_id):
        d = self._db(db_id)
        if d["engine"] != "postgres" or d["origin"]:
            raise self.Error("só o PostgreSQL criado pelo painel consegue voltar a um minuto exato")
        return d

    def _db_image(self, d):
        return d["image"] or dbengines.DB_ENGINES[d["engine"]]["image"]

    def _pitr_history(self, d):
        return self.engine.history_list(d["container"], self._db_image(d), location(d)) or ([], 0)

    def pitr_view(self, actor, db_id) -> dict[str, Any]:
        self.require(actor, "dev")
        d = self._pitr_db(db_id)
        bases, size = self._pitr_history(d) if d["pitr_days"] else ([], 0)
        local = lambda ts: datetime.fromtimestamp(ts, self.p.testing._tz()).strftime("%Y-%m-%dT%H:%M:%S")  # noqa: E731
        return {"days": d["pitr_days"], "choices": CHOICES[1:], "running": d["status"] == "running", "bytes": size, "since": bases[0] if bases else None, "since_local": local(bases[0]) if bases else "",
                "now_local": local(time.time()), "job": self.p._pitr_jobs.get(d["id"])}

    # ------------------------------------------------------------------ ligar e desligar
    def pitr_set(self, actor, db_id, body) -> dict[str, Any]:
        self.require(actor, "admin")
        d, days = self._pitr_db(db_id), body.get("days")
        if days not in CHOICES:
            raise self.Error("escolha 3, 7, 14 ou 30 dias")
        if self._pitr_busy(d["id"]):
            raise self.Error("espere terminar o que está em andamento neste banco", 409)
        if bool(days) != bool(d["pitr_days"]):
            self._pitr_switch(d, days)
        self.db.x("UPDATE databases SET pitr_days=? WHERE id=?", (days, d["id"]))
        self.db.audit(actor["username"], "banco.volta_ao_minuto", d["name"], f"guarda {count(days, 'dia', 'dias')}" if days else "desligada, histórico apagado")
        if days and not d["pitr_days"]:
            self._pitr_run(self._db(db_id), "base", self._pitr_base)
        elif 0 < days < d["pitr_days"]:
            self.engine.history_prune(d["container"], time.time() - days * DAY)
        return self.pitr_view(actor, db_id)

    def _pitr_switch(self, d, days) -> None:
        """Guardar as mudanças é uma opção de partida do PostgreSQL: o container é recriado com ela, com os mesmos dados."""
        if self.engine.status(d["container"]) != "running":
            raise self.Error("inicie o banco antes", 409)
        self.p.copies._wait_db(d)                    # um banco recém-criado ainda está montando as pastas: parar no meio estragaria os dados
        if days:
            self._pitr_prepare(d, fresh=True)
        ok, out = self._pitr_restart({**d, "pitr_days": days})
        if not ok:
            self._pitr_restart(d)
            if days:
                self.pitr_forget(d)
            raise self.Error(f"o banco não aceitou a mudança e voltou como estava: {out}", 500)
        if not days:
            self.pitr_forget(d)

    def _pitr_restart(self, d) -> tuple[Any, Any]:
        """Recria o container sem perder os limites que alguém ajustou."""
        kept = self.engine.container_limits(d["container"])
        self.engine.container_action(d["container"], "stop")
        ok, out = self._recreate_database(d)
        if ok:
            self.p.network.settle_database(d)
            self.engine.container_update(d["container"], f"{kept['memory_mb']}m" if kept["memory_mb"] else None, kept["cpus"] or None, kept["restart"] or None)
            try:
                self.p.copies._wait_db(d)
            except self.Error as e:
                ok, out = False, f"{e}. {self.engine.logs(d['container'], 5)[-300:]}"
        return ok, out

    def _pitr_prepare(self, d, fresh=False) -> None:
        folder = location(d)
        if folder.startswith("/"):
            base, leaf = os.path.split(folder)
            ok, out = self.engine.ensure_dirs(os.path.dirname(base), [f"{os.path.basename(base)}/{leaf}"], self._db_image(d))
            if not ok:
                raise self.Error(f"não consegui criar a pasta do histórico: {out}", 500)
        ok, out = self.engine.history_prepare(self._db_image(d), folder, fresh)
        if not ok:
            raise self.Error(f"não consegui preparar a pasta do histórico: {out}", 500)

    def pitr_options(self, d):
        """O que muda na partida do container: (comando, pastas a mais)."""
        if not d["pitr_days"]:
            return None, ()
        self._pitr_prepare(d)
        return self.engine.history_command(self._db_image(d)), ((location(d), HISTORY),)

    def pitr_new_cluster(self, d) -> None:
        """O banco vai nascer vazio em outra máquina: o histórico que houver aqui é de outro banco."""
        if d["pitr_days"]:
            self._pitr_prepare(d, fresh=True)

    def pitr_forget(self, d):
        """Apaga o histórico. O container já não pode estar usando a pasta."""
        folder = location(d)
        self.pitr_drop_state(d)
        if not folder.startswith("/"):
            return self.engine.remove_volume(folder)
        base, leaf = os.path.split(folder)
        rel = f"{os.path.basename(base)}/{leaf}"
        if legacy.is_data_folder(rel, "minuto-"):
            self.engine.remove_dirs(os.path.dirname(base), rel, self._db_image(d))

    def pitr_drop_state(self, d) -> None:
        for key in ("wal", "base"):
            self.p.monitoring.set_alert(f"pitr.{key}:{d['id']}", False)
        self.p._pitr_jobs.pop(d["id"], None)

    # ------------------------------------------------------------------ um trabalho por banco
    def _pitr_busy(self, db_id):
        return (self.p._pitr_jobs.get(db_id) or {}).get("running", False)

    def _pitr_run(self, d, kind, work, *args) -> None:
        with self.p._mu:
            if self._pitr_busy(d["id"]):
                raise self.Error("já há um trabalho em andamento neste banco; espere terminar", 409)
            job = self.p._pitr_jobs[d["id"]] = {"kind": kind, "running": True, "step": "", "error": "", "done": "", "at": time.time()}

        def run() -> None:
            try:
                job["done"] = work(d, job, *args) or ""
            except Exception as e:  # noqa: BLE001 - o motivo aparece na tela e nas notificações
                job["error"] = str(e)[:400]
            finally:
                job.update(running=False, step="", at=time.time())
        t = threading.Thread(target=run, daemon=True, name=f"pitr-{d['id']}")
        t.start()
        self.p.threads.append(t)

    # ------------------------------------------------------------------ cópias completas e limpeza
    def _pitr_base(self, d, job) -> None:
        job["step"] = "Fazendo a cópia completa de partida"
        ok, out = self.engine.history_base(d["container"], d["db_user"])
        if ok:
            ok, out = self.engine.history_prune(d["container"], time.time() - d["pitr_days"] * DAY)
        self.p.monitoring.set_alert(f"pitr.base:{d['id']}", not ok, "critical", f"A cópia completa de {d['name']} para a volta ao minuto falhou", out[:400])
        if not ok:
            raise self.Error(f"a cópia completa falhou: {out}")

    def pitr_tick(self) -> None:
        now = time.time()
        for d in self.db.q("SELECT * FROM databases WHERE pitr_days>0 AND status='running'"):
            job = self.p._pitr_jobs.get(d["id"]) or {}
            if job.get("running") or self.engine.status(d["container"]) != "running" or not self._pitr_health(d, now):
                continue
            bases, _ = self._pitr_history(d)
            waiting = job.get("error") and job["kind"] == "base" and now - job["at"] < RETRY
            if not waiting and (not bases or now - bases[-1] >= gap(d["pitr_days"])):
                self._pitr_run(d, "base", self._pitr_base)

    def _pitr_health(self, d, now) -> bool:
        """As mudanças estão sendo guardadas? O que não é guardado se acumula na pasta de dados do banco, que não para de crescer."""
        seen = self.engine.history_health(d["container"], d["db_user"])
        if not seen:
            return False
        saved, failed = seen
        if failed <= saved or now - max(saved, d["created_at"]) > STUCK:
            self.p.monitoring.set_alert(f"pitr.wal:{d['id']}", failed > saved, "critical", f"O histórico de {d['name']} parou de ser guardado",
                           "O banco não consegue gravar na pasta do histórico. Confira o espaço em disco: até isso voltar, as mudanças se acumulam junto com os dados.")
        return failed <= saved

    # ------------------------------------------------------------------ voltar
    def _pitr_moment(self, text):
        """A data e hora digitadas valem no fuso do painel."""
        try:
            at = datetime.fromisoformat(str(text or ""))
        except ValueError:
            raise self.Error("escolha a data e a hora") from None
        return (at if at.tzinfo else at.replace(tzinfo=self.p.testing._tz())).timestamp()

    def _moment_text(self, ts) -> str:
        return datetime.fromtimestamp(ts, self.p.testing._tz()).strftime("%d/%m/%Y às %H:%M:%S")

    def pitr_back(self, actor, db_id, body) -> dict[str, Any]:
        self.require(actor, "admin")
        d, at, replace = self._pitr_db(db_id), self._pitr_moment(body.get("at")), bool(body.get("restore"))
        if not d["pitr_days"]:
            raise self.Error("a volta ao minuto está desligada neste banco", 409)
        if at > time.time():
            raise self.Error("esse momento ainda não chegou")
        bases, _ = self._pitr_history(d)
        base = max((b for b in bases if b <= at), default=None)
        if base is None:
            raise self.Error(f"o histórico começa em {self._moment_text(bases[0])}" if bases else "o histórico ainda não tem a primeira cópia completa; espere alguns minutos", 409)
        if replace and body.get("confirm") != d["name"]:
            raise self.Error(f"para confirmar, informe o nome do banco: {d['name']}")
        size, free = self.engine.cluster_bytes(d["container"], d["db_user"]), shutil.disk_usage(self.cfg.data_dir).free
        need = size * (3 if replace else 2) + 2 ** 30
        if need > free:
            raise self.Error(f"falta espaço: montar esse momento pode ocupar {need / 2 ** 30:.1f} GB e há {free / 2 ** 30:.1f} GB livres", 409)
        self._pitr_run(d, "back", self._pitr_build, actor, at, base, replace)
        self.db.audit(actor["username"], "banco.voltar_no_tempo", d["name"], f"{self._moment_text(at)}, {'troca os dados' if replace else 'só o backup'}")
        return self.pitr_view(actor, db_id)

    def _pitr_build(self, d, job, actor, at, base, replace) -> str:
        trial = f"tb-ensaio-minuto-{d['name']}"
        job["step"] = "Guardando as últimas mudanças"
        self.engine.history_flush(d["container"], d["db_user"])
        try:
            job["step"] = "Refazendo as mudanças até o momento escolhido"
            last = self._pitr_replay(d, trial, base, at)
            job["step"] = "Criando o backup desse momento"
            row = self.p.copies._backup_db({**d, "container": trial}, MOMENT, actor["username"])
        finally:
            self.engine.drop_trial(trial)
        if row["status"] != "ok":
            raise self.Error(f"o backup desse momento falhou: {row['note']}")
        note = f"como estava em {self._moment_text(at)}" + (f"; última mudança às {self._moment_text(last)[-8:]}" if last else "")
        self.db.x("UPDATE backups SET note=? WHERE id=?", (note, row["id"]))
        self.p.copies.prune_backups("database", d["id"], KEEP_AUTO, triggers=(MOMENT,))
        if not replace:
            return f"O backup de {self._moment_text(at)} está pronto, na tela Backups."
        job["step"] = "Trocando os dados do banco"
        safety = self.p.copies.restore_backup(actor, row["id"], d["name"])["safety_backup"]
        return f"O banco voltou para {self._moment_text(at)}. O estado de antes está no backup #{safety}."

    def _pitr_replay(self, d, trial, base, at):
        """Devolve o horário da última mudança refeita. Se o histórico acaba antes do momento pedido, não houve mudança depois: vale até o fim dele."""
        env, _ = dbengines.start_config(d)
        for until in (datetime.fromtimestamp(at, timezone.utc).isoformat(sep=" "), None):
            ok, out = self.engine.history_replay(trial, self._db_image(d), env, location(d), base, until)
            if not ok:
                raise self.Error(f"o banco de ensaio não ligou: {out}")
            state, detail = self._pitr_wait(trial, d["db_user"])
            if state == READY:
                return detail
            if state != SHORT:
                break
        raise self.Error("refazer as mudanças demorou demais" if state == RECOVERING else f"o banco de ensaio parou: {detail}")

    def _pitr_wait(self, trial, user) -> tuple[Any, Any]:
        end = time.monotonic() + self.pitr_timeout
        while True:
            state, detail = self.engine.history_state(trial, user)
            if state in (READY, SHORT, DEAD) or time.monotonic() > end:
                return state, detail
            time.sleep(self.pitr_poll)
