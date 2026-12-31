"""Fila de publicação: a versão que chega fora do horário, ou com outra publicação em andamento, espera a vez.

Há uma posição por aplicação: a versão mais nova toma o lugar da anterior. Vale para a produção que já tem uma versão no ar; a primeira
publicação, o ambiente de teste, as prévias, o rollback, a escala e o reinício não esperam horário.
"""
import time
from datetime import datetime
from typing import Any

from . import publishwindow
from .area import Area
from .appfacts import AppFacts
from .errors import PanelError

QUEUE_SECONDS = 20
NAMES = {"poll": "commit novo", "webhook": "commit novo", "promote": "promoção da versão do teste"}


class DeployQueueMixin(Area):
    # ------------------------------------------------------------------ horário
    def busy_apps(self):
        """Pipelines que estão mesmo trabalhando: os pausados à espera de aprovação podem ficar assim por horas e não contam."""
        paused = {r["app_id"] for r in self.db.q("SELECT app_id FROM deployments WHERE approval='pending'")}
        return self.p._running - paused

    def window_state(self, app) -> dict[str, Any] | None:
        """Situação do horário desta aplicação agora, ou None quando ele não se aplica."""
        if app["preview_of"] or not app["current_deployment_id"] or not app["deploy_window"]:
            return None
        return {"text": app["deploy_window"], **publishwindow.state(app["deploy_window"], datetime.now(self.p.testing._tz()))}

    def _clock(self, ts) -> str:
        at = datetime.fromtimestamp(ts, self.p.testing._tz())
        return f"{publishwindow.DAYS[at.weekday()]} {at:%d/%m às %H:%M}"

    def window_view(self, app, user, row) -> dict[str, Any] | None:
        """O que a página da aplicação mostra: horário, fila (`row`, o que espera) e se esta pessoa pode publicar fora de hora."""
        state = self.window_state(app)
        if not row and not state:
            return None
        return {**(state or {"text": "", "open": True, "opens_at": None, "closes_at": None}), "can_skip": self._can_skip_window(app, user), "waiting": row,
                "now": self._clock(time.time()), "opens": self._clock(state["opens_at"]) if state and state["opens_at"] else ""}

    def _can_skip_window(self, app, user) -> bool:
        """Com o horário como regra obrigatória, só um administrador publica fora dele."""
        return user["role"] == "admin" or user["role"] == "dev" and "deploy_window" not in self.locks_for(app)

    def _hold(self, actor, app, now, queue, **what):
        """Fora do horário: guarda na fila (`queue`), deixa passar (`now`) ou explica. Devolve a hora de abrir, ou None quando pode publicar já."""
        state = self.window_state(app)
        if not state or state["open"]:
            return None
        if now:
            if not self._can_skip_window(app, actor):
                raise PanelError("o horário para publicar é regra obrigatória: fora dele, só um administrador publica", 403)
            self.db.audit(actor["username"], "deploy.fora_do_horario", app["name"], app["deploy_window"])
            return None
        if queue:
            self._enqueue(app, actor=actor["username"], **what)
            return state["opens_at"]
        raise PanelError(f"fora do horário de publicar ({app['deploy_window']}): abre {self._clock(state['opens_at'])}. Deixe na fila (queue, ou tb deploy --fila) ou publique agora mesmo (now, ou tb deploy --agora)", 409, {"window": self.window_view(app, actor, AppFacts(self.db, [app]).queued(app))})

    # ------------------------------------------------------------------ pedir uma publicação
    def request_deploy(self, actor, app_id, *, sha=None, direct=False, now=False, queue=False) -> dict[str, Any]:
        """Publicação pedida por uma pessoa: sai agora ou entra na fila. Devolve {deployment} ou {queued, opens_at}."""
        self.require(actor, "admin" if direct else "dev")         # pular o ambiente de teste é decisão de administrador
        a = self.p.apps.get_app(app_id)
        if not direct and self.p.apps.test_gate(a):
            return {"deployment": self.start_deploy(actor["username"], app_id)}            # explica que se publica pelo teste
        opens = self._hold(actor, a, now, queue, trigger="direct" if direct else "manual", sha=sha or "")
        return {"queued": True, "opens_at": opens} if opens else {"deployment": self.start_deploy(actor["username"], app_id, sha=sha, direct=direct)}

    def base_update(self, actor, app_id) -> dict[str, Any]:
        """Publica de novo baixando a imagem base mais nova. Fora do horário, espera na fila; com ambiente de teste, vai primeiro para ele."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        target = self.p.apps.test_env(app_id)["id"] if self.p.apps.test_gate(a) else app_id
        self.db.x("UPDATE apps SET fresh_base=1 WHERE id=?", (target,))
        return self.request_deploy(actor, target, queue=True)

    def request_promotion(self, actor, app_id, *, backup_first=False, now=False, queue=False) -> dict[str, Any]:
        self.require(actor, "dev")
        a, plan = self.p.apps.get_app(app_id), self.p.apps.promote_plan(app_id)
        opens = self._hold(actor, a, now, queue, trigger="promote", source=plan["deployment"], backup_first=backup_first) if plan["safe"] else None
        return {"queued": True, "opens_at": opens} if opens else {"deployment": self.p.apps.start_promotion(actor, app_id, backup_first)}

    def auto_deploy(self, source, app_id, trigger, sha="", msg=""):
        """Commit novo: publica, ou deixa na fila se for fora do horário ou se já houver uma publicação em andamento.
        Devolve False quando o commit já tinha chegado (webhook reenviado, ou webhook e leitura da branch ao mesmo tempo)."""
        a = self.p.apps.get_app(app_id)
        if a["stopped_at"]:
            return None                 # parada de propósito: o commit é visto pela leitura da branch depois que alguém ligar
        # marcar e conferir num comando só: de dois avisos no mesmo instante, um passa
        if sha and not self.db.count_x("UPDATE apps SET last_seen_sha=? WHERE id=? AND COALESCE(last_seen_sha,'')<>?", (sha, app_id, sha)):
            return False
        state = self.window_state(a)
        if not (app_id in self.p._running or app_id in self.p._restarting or state and not state["open"]):
            try:
                return self.start_deploy(source, app_id, trigger)
            except PanelError as e:
                if not e.extra.get("busy"):         # outra começou neste instante: o commit espera a vez, sem se perder
                    if trigger == "webhook":        # não saiu: reenviar o aviso no GitHub tenta de novo
                        self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=? AND last_seen_sha=?", (a["last_seen_sha"], app_id, sha))
                    raise
        self._enqueue(a, trigger=trigger, actor=source, sha="", seen=sha, msg=msg)
        return None

    # ------------------------------------------------------------------ a fila
    def _enqueue(self, app, *, trigger, actor, sha="", source=None, backup_first=False, seen="", msg="") -> None:
        """`sha`: commit escolhido (vazio = o mais novo da branch quando chegar a vez). `seen`: o commit que apareceu, só para mostrar."""
        if source:
            dep = self.db.one("SELECT commit_sha, commit_msg FROM deployments WHERE id=?", (source,))
            seen, msg = dep["commit_sha"], dep["commit_msg"]
        self.db.x("INSERT OR REPLACE INTO deploy_queue(app_id,trigger,actor,target_sha,source_id,backup_first,sha,msg,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                  (app["id"], trigger, actor, sha, source, int(bool(backup_first)), sha or seen or "", str(msg or "")[:200], time.time()))
        self.db.audit(actor, "deploy.na_fila", app["name"], (sha or seen or "")[:7] or NAMES.get(trigger, "versão mais nova"))

    def queue_cancel(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        if not self._dequeue(app_id):
            raise PanelError("não há versão na fila", 404)
        self.db.audit(actor["username"], "deploy.fora_da_fila", a["name"])
        return {"ok": True}

    def queue_now(self, actor, app_id) -> dict[str, Any]:
        """Publica já o que está na fila."""
        self.require(actor, "dev")
        a, row = self.p.apps.get_app(app_id), self.db.one("SELECT * FROM deploy_queue WHERE app_id=?", (app_id,))
        if not row:
            raise PanelError("não há versão na fila", 404)
        self._hold(actor, a, True, False)
        did = self._start_queued(row)
        self._dequeue(app_id, row["created_at"])         # só o que foi publicado: um commit que chegou no meio continua esperando
        return {"deployment": did}

    def queued_at(self, app_id):
        row = self.db.one("SELECT created_at FROM deploy_queue WHERE app_id=?", (app_id,))
        return row["created_at"] if row else None

    def _dequeue(self, app_id, created_at=None) -> bool:
        """Com `created_at`, só tira aquele pedido: outro que tenha tomado o lugar dele continua."""
        only, args = (" AND created_at=?", (app_id, created_at)) if created_at else ("", (app_id,))
        return bool(self.db.count_x("DELETE FROM deploy_queue WHERE app_id=?" + only, args))

    def _start_queued(self, row) -> int:
        who = {"username": row["actor"], "role": "admin", "client_id": None}
        if row["trigger"] == "promote":
            if self.p.apps.promote_plan(row["app_id"])["deployment"] != row["source_id"]:
                raise PanelError("a versão do ambiente de teste mudou depois do pedido; promova de novo", 410)
            return self.p.apps.start_promotion(who, row["app_id"], bool(row["backup_first"]))
        kind = {"direct": "manual"}.get(row["trigger"], row["trigger"])
        return self.start_deploy(row["actor"], row["app_id"], kind, sha=row["target_sha"] or None, direct=row["trigger"] == "direct")

    def _already_live(self, app, sha) -> bool:
        dep = sha and self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (app["current_deployment_id"],))
        return bool(dep) and dep["commit_sha"] == sha

    def queue_tick(self) -> None:
        for row in self.db.q("SELECT * FROM deploy_queue ORDER BY created_at"):
            app = self.p.apps.get_app(row["app_id"])
            state = self.window_state(app)
            if row["app_id"] in self.p._running or row["app_id"] in self.p._restarting or state and not state["open"]:
                continue
            if row["trigger"] in ("poll", "webhook") and self._already_live(app, row["sha"]):
                self._dequeue(row["app_id"], row["created_at"])       # a publicação anterior já baixou este commit
                continue
            try:
                self._start_queued(row)
            except PanelError as e:
                if e.extra.get("busy"):         # outra publicação ou reinício começou neste instante: continua na fila
                    continue
                self.db.audit("fila", "deploy.fila_falhou", app["name"], str(e)[:200])
                self.p.notifier.send("deploy.failed", f"{app['name']}: a versão que esperava na fila não saiu", str(e), link=f"#/apps/{app['id']}/pipelines", app_id=app["id"], about=f"deploy:{app['id']}")
            self.db.x("DELETE FROM deploy_queue WHERE app_id=? AND created_at=?", (row["app_id"], row["created_at"]))      # se outra entrou no meio, ela fica
