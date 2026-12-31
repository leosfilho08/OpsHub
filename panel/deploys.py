"""Deploy, rollback, escala, reinício e aprovação."""
import contextlib
import json
import re
import threading
import time
from collections.abc import Iterator
from typing import Any

from . import composerun, gitops, halt, pipeline
from .area import Area
from .db import ident
from .errors import PanelError

CANCELLING = "Cancelando: espera o passo atual terminar com segurança."


class DeploysMixin(Area):
    def release(self, app_id) -> None:
        with self.p._mu:
            self.p._running.discard(app_id)

    def _claim(self, app_id, holding=False) -> None:
        """`holding`: quem pede já segura a vez do reinício desta aplicação (restauração de backup)."""
        with self.p._mu:
            if app_id in self.p._running:
                raise PanelError("já existe uma publicação em andamento para esta aplicação", 409, {"busy": True})
            if app_id in self.p._restarting and not holding:
                raise PanelError("a aplicação está reiniciando; tente de novo em alguns segundos", 409, {"busy": True})
            self.p._running.add(app_id)

    def _stages_for(self, a, trigger=""):
        names = pipeline.stage_names(a["require_approval"], [e["name"] for e in json.loads(a["custom_stages"] or "[]")], backup=a["backup_before_deploy"], release=bool(a["release_command"]), ci=bool(a.get("require_ci")), publish=bool(self.db.setting("image_publish_ref")), strategy=("rolling" if (self.p.machines.placements(a, persist=False)[0][0].get("k8s")) else a["strategy"]) if a.get("kind", "web") == "web" else "rolling", after=self.p.testing.tests_after(a, trigger))
        return pipeline.promote_names(names) if trigger == "promote" else names

    def _new_deployment(self, a, trigger, user, stages, **extra) -> int:
        did = self.db.x("INSERT INTO deployments(app_id,branch,trigger,status,started_at,created_by,commit_sha,commit_msg,commit_author,image,rollback_of) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (a["id"], a["branch"], trigger, "queued", time.time(), user, extra.get("sha", ""), extra.get("msg", ""), extra.get("author", ""), extra.get("image", ""), extra.get("rollback_of")))
        for i, s in enumerate(stages):
            self.db.x("INSERT INTO stages(deployment_id,ord,name) VALUES(?,?,?)", (did, i, s))
        return did

    def _pipeline(self, did):
        kind = self.db.one("SELECT a.kind FROM deployments d JOIN apps a ON a.id=d.app_id WHERE d.id=?", (did,))["kind"]
        return (composerun.ComposeRun if kind == "compose" else pipeline.Run)(self.p, did)

    def _spawn(self, did, image_override=None) -> None:
        def go() -> None:
            try:
                with halt.bound(self.deploy_stop(did)):
                    self._pipeline(did).execute(image_override)
            except Exception as e:  # noqa: BLE001
                self.db.x("UPDATE deployments SET status='failed', finished_at=?, note=? WHERE id=?", (time.time(), f"erro interno: {e}", did))
                self.release(self.db.one("SELECT app_id FROM deployments WHERE id=?", (did,))["app_id"])
            finally:
                self.p._deploy_stops.pop(did, None)
        self.deploy_stop(did)
        t = threading.Thread(target=go, daemon=True, name=f"pipeline-{did}")
        t.start()
        self.p.threads.append(t)

    def deploy_stop(self, did):
        with self.p._mu:
            return self.p._deploy_stops.setdefault(did, halt.Stop())

    def deploy_cancel(self, actor, app_id, dep_id) -> None:
        """Encerra uma publicação em andamento. A versão no ar continua; se a troca já tinha começado, a anterior volta."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        d = self.db.one("SELECT status FROM deployments WHERE id=? AND app_id=?", (dep_id, app_id))
        if not d:
            raise PanelError("publicação não encontrada", 404)
        stop = self.p._deploy_stops.get(dep_id)
        if not stop or d["status"] not in ("queued", "running", "waiting"):
            raise PanelError("esta publicação já terminou", 409)
        if stop.asked.is_set():
            return
        self.db.audit(actor["username"], "deploy.cancelado", a["name"], f"#{dep_id}")
        self.db.x("UPDATE deployments SET note=? WHERE id=?", (CANCELLING, dep_id))
        stop.ask(actor["username"])
        self.p.testing.tests_stop(dep_id)

    def start_deploy(self, actor_name, app_id, trigger="manual", sha=None, direct=False) -> int:
        """`direct`: publica na produção mesmo quando ela só recebe versões promovidas do teste (urgência ou máquina reconstruída)."""
        a = self.p.apps.get_app(app_id)
        if a["environment"]:
            self.p.apps.test_env_follow(a)
            a = self.p.apps.get_app(app_id)
        elif trigger != "check" and not direct and self.p.apps.test_gate(a):
            raise PanelError("esta aplicação publica primeiro no ambiente de teste; publique lá e depois promova para a produção, na aba Ambientes", 409)
        stages = self._stages_for(a)
        if trigger == "check":
            stages = [x for x in stages if x in pipeline.CHECK_STAGES or x not in pipeline.STAGE_LABELS][:20]
        if trigger != "check":
            self.p.copies.guard_missing_volumes(a)
        waiting = self.queued_at(app_id)          # o que já esperava antes de esta começar; o que chegar depois continua na fila
        self._claim(app_id)
        try:
            did = self._new_deployment(a, trigger, actor_name, stages)
            if sha:
                self.db.x("UPDATE deployments SET target_sha=? WHERE id=?", (sha, did))
        except Exception:
            self.release(app_id)
            raise
        self.db.audit(actor_name, "deploy.iniciado" if trigger != "check" else "pipeline.validacao", a["name"], f"#{did} ({trigger})" + (f" commit {sha[:7]}" if sha else ""))
        if trigger != "check" and not sha and waiting:
            self._dequeue(app_id, waiting)          # o que esperava na fila sai junto: esta publicação já leva a versão mais nova
        self._spawn(did)
        return did

    def resolve_commit(self, app_id, sha):
        a = self.p.apps.get_app(app_id)
        sha = str(sha or "").strip().lower()
        if not re.match(r"^[0-9a-f]{7,40}$", sha):
            raise PanelError("commit inválido")
        dest = self.cfg.repos_dir / a["slug"]
        gitops.refresh(self.p.git.repo_of(a), self.p.git.clone_token(a), dest)
        known = [c["sha"] for c in gitops.commits(dest, days=3650, limit=2000, ref=f"origin/{a['branch']}") if c["sha"].startswith(sha)]
        if len(known) != 1:
            raise PanelError("commit não encontrado no histórico da branch (faça um pipeline antes para sincronizar)", 404)
        return known[0]

    def start_commit(self, actor, app_id, sha, validate_only=False, now=False, queue=False) -> dict[str, Any]:
        """Roda a pipeline completa (testes, build, segurança, portões) para um commit específico, sem precisar de nada no servidor."""
        self.require(actor, "dev")
        full = self.resolve_commit(app_id, sha)
        return {"deployment": self.start_deploy(actor["username"], app_id, "check", sha=full)} if validate_only else self.request_deploy(actor, app_id, sha=full, now=now, queue=queue)

    def start_rollback(self, actor, app_id, target_id=None, backup_first=False) -> int:
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        if target_id:
            t = self.db.one("SELECT * FROM deployments WHERE id=? AND app_id=? AND status='success' AND image!=''", (target_id, app_id))
        else:
            t = self.db.one("SELECT * FROM deployments WHERE app_id=? AND status='success' AND image!='' AND id<? ORDER BY id DESC LIMIT 1",
                            (app_id, a["current_deployment_id"] or 10**12))
        if not t:
            raise PanelError("não há versão anterior com sucesso para voltar", 404)
        if t["id"] == a["current_deployment_id"]:
            raise PanelError("esta já é a versão em produção")
        if not self.image_restore(a, t) or not self.engine.image_exists(t["image"]):
            raise PanelError("a imagem dessa versão foi removida; publique de novo daquele commit", 410)
        plan = self.rollback_plan(app_id, t["id"])
        if not plan["safe"]:
            raise PanelError("rollback bloqueado: " + "; ".join(c["title"] for c in plan["checks"] if c["level"] == "fail"), 409)
        if backup_first:
            self.p.copies.backup_app_data(a, "pre-rollback", actor["username"], why=f"antes de voltar para a publicação #{t['id']}")
        self._claim(app_id)
        try:
            did = self._new_deployment(a, "rollback", actor["username"], self._stages_for(a, "rollback"), sha=t["commit_sha"], msg=t["commit_msg"],
                                       author=t["commit_author"], image=t["image"], rollback_of=t["id"])
        except Exception:
            self.release(app_id)
            raise
        self.db.audit(actor["username"], "rollback.iniciado", a["name"], f"para #{t['id']} ({(t['commit_sha'] or '')[:7]})")
        self._spawn(did, image_override=t["image"])
        return did

    @contextlib.contextmanager
    def _restart_slot(self, app_id) -> Iterator[None]:
        """Um reinício ao mesmo tempo que um pipeline (ou outro reinício) disputaria os mesmos containers e portas.
        Pipeline pausado à espera de aprovação não impede: ele não está mexendo em nada."""
        with self.p._mu:         # conferir e reservar juntos: ninguém começa no meio
            if app_id in self.busy_apps() or app_id in self.p._restarting:
                raise PanelError("já existe um pipeline ou reinício em andamento para esta aplicação", 409)
            self.p._restarting.add(app_id)
        try:
            yield
        finally:
            with self.p._mu:
                self.p._restarting.discard(app_id)

    def restart_app(self, actor, app_id) -> None:
        """Aplica novas variáveis/bancos reiniciando todas as réplicas com a mesma imagem."""
        self.require(actor, "dev")
        if not self.p.apps.get_app(app_id)["current_deployment_id"]:
            raise PanelError("a aplicação ainda não foi publicada", 409)
        fails = []
        with self._restart_slot(app_id):
            # lido já com a vez reservada: uma publicação que acabou agora há pouco não pode voltar para a versão anterior
            a = self.p.apps.get_app(app_id)
            cur = self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],))
            marks, env = self.p.apps.env_marks(app_id), {**self.p.vaults.runtime_env(app_id), **self.p.apps.version_env(cur)}
            env.setdefault("PORT", str(a["container_port"]))
            act, _ = self.p.machines.placements(a, persist=False)
            pol = self.p.security.effective_policy(a)
            if a["kind"] == "compose":
                try:
                    self.p.apps.compose_restart(a, cur, env)
                except PanelError as e:
                    fails.append(str(e))
                act = []
            for pl in act:
                kw = {"k8s": {"replicas": pl["replicas"], "health_path": a["health_path"], "domain": a["domain"]}} if pl.get("k8s") else {}
                eng = self.engine.for_server(pl["server"])
                if not pl.get("k8s"):
                    self.p.security.gate_artifact(a, cur["image"], eng, pol, lambda m: None, "reinício")
                    self.p.machines.keep_logs(a, pl["name"], eng)
                ok, out = eng.start(pl["name"], cur["image"], env, pl["port"], a["container_port"] if a["kind"] == "web" else 0, memory=a["memory"], cpus=a["cpus"], bind=pl["bind"], volumes=self.p.apps.volume_mounts(app_id),
                                    runtime=self.p.security.runtime_for(a, eng, local=not pl["server"]), **kw)
                if not ok:
                    fails.append(f"{pl['name']}: {out[:120]}")
        self.db.audit(actor["username"], "app.reiniciada", a["name"], "ok" if not fails else "; ".join(fails))
        if fails:
            raise PanelError("falha ao reiniciar: " + "; ".join(fails), 502)
        self.p.apps.env_applied(app_id, marks)
        self.p.apps.app_running_again(app_id)

    def start_scale(self, actor, app_id, replicas=None, server_ids=None) -> int | None:
        """Muda réplicas/servidores e reaplica a versão atual (sem rebuild), registrado como uma publicação."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        change = {}
        if replicas is not None:
            change["replicas"] = replicas
        if server_ids is not None:
            change["server_ids"] = server_ids
        if a["kind"] == "compose":
            raise PanelError("aplicação Docker Compose roda com uma cópia, neste computador")
        if change:
            if a["current_deployment_id"] and (app_id in self.p._running or app_id in self.p._restarting):
                raise PanelError("há uma publicação ou um reinício em andamento; tente de novo quando terminar", 409)      # nada muda pela metade
            v = self.p.apps._validate_app(change, partial=True)
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in v)} WHERE id=?", (*v.values(), app_id))
            a = self.p.apps.get_app(app_id)
        cur = self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        self.db.audit(actor["username"], "app.escala", a["name"], f"réplicas={a['replicas']} servidores={a['server_ids'] or 'local'}")
        if not cur:
            return None  # ainda sem versão publicada: vale a partir da primeira publicação
        if not self.image_restore(a, cur) or not self.engine.image_exists(cur["image"]):
            raise PanelError("a imagem atual foi removida; publique de novo", 410)
        self._claim(app_id)
        try:
            did = self._new_deployment(a, "scale", actor["username"], self._stages_for(a, "scale"), sha=cur["commit_sha"], msg=cur["commit_msg"],
                                       author=cur["commit_author"], image=cur["image"], rollback_of=cur["id"])
        except Exception:
            self.release(app_id)
            raise
        self._spawn(did, image_override=cur["image"])
        return did

    def approve_deployment(self, actor, dep_id, approve=True) -> None:
        self.require(actor, "admin")
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise PanelError("publicação não encontrada", 404)
        if d["approval"] != "pending":
            raise PanelError("esta publicação não está aguardando aprovação", 409)
        # só grava se ainda ninguém respondeu: duas respostas no mesmo instante passam pela leitura acima, mas só uma passa por aqui
        if not self.db.count_x("UPDATE deployments SET approval=?, approved_by=? WHERE id=? AND approval='pending'", ("approved" if approve else "rejected", actor["username"], dep_id)):
            raise PanelError("outra pessoa já respondeu a esta publicação; recarregue a página", 409)
        self.db.audit(actor["username"], "deploy.aprovado" if approve else "deploy.rejeitado", f"#{dep_id}")

    def prune_images(self, app_id, keep=10) -> None:
        a = self.p.apps.get_app(app_id)
        rows = self.db.q("SELECT image FROM deployments WHERE app_id=? AND image!='' ORDER BY id DESC", (app_id,))
        seen = []
        for r in rows:
            if r["image"] not in seen:
                seen.append(r["image"])
        for img in seen[keep:]:
            self.engine.remove_image(img)

    def deployment_view(self, dep_id):
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise PanelError("publicação não encontrada", 404)
        d["stages"] = self.db.q("SELECT id,ord,name,status,known,started_at,finished_at,doing,log FROM stages WHERE deployment_id=? ORDER BY ord", (dep_id,))
        d["cancelling"] = d["note"] == CANCELLING
        d["slow"] = None if d["cancelling"] else self.slow_stage(dep_id)
        d["rollout"] = self.p.network.rollout_view(dep_id)
        d["diagnosis"] = json.loads(d["diagnosis"]) if d.get("diagnosis") else (self.p.assistant.diagnosis_for(dep_id) if d["status"] in ("failed", "check_failed") else None)
        for s in d["stages"]:
            s["label"] = pipeline.STAGE_LABELS.get(s["name"], s["name"])
        d["idle_tests"] = self.p.testing.idle_view(self.p.apps.get_app(d["app_id"]), d["stages"], d["trigger"])
        return d

    def deployments(self, app_id, limit=30) -> list[Any]:
        a = self.p.apps.get_app(app_id)
        rows = self.db.q("""SELECT d.id,d.commit_sha,d.commit_msg,d.commit_author,d.trigger,d.status,d.image,d.started_at,d.finished_at,d.created_by,d.rollback_of,d.promoted_from,d.note,d.approval,d.approved_by
                            FROM deployments d WHERE app_id=? ORDER BY id DESC LIMIT ?""", (app_id, limit))
        for r in rows:
            r["current"] = r["id"] == a["current_deployment_id"]
            r["stages"] = [{**s, "label": pipeline.STAGE_LABELS.get(s["name"], s["name"])} for s in self.db.q("SELECT name,status,known FROM stages WHERE deployment_id=? ORDER BY ord", (r["id"],))]
            r["rollbackable"] = bool(r["status"] == "success" and r["image"] and not r["current"])
        counts = self.history_counts([r["id"] for r in rows])
        for r in rows:
            r["commit_count"] = counts.get(r["id"], 0)
        return rows
