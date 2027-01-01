"""Pipeline de publicação em estágios (como o GitLab): fonte → teste → build → segurança → candidato → deploy → smoke."""
import contextlib
import json
import time
from datetime import datetime
from typing import Any

from . import devsecops as ds, diagnose, halt, inbox, problems, progress, repoconfig, rollout
from .db import ident
from .environments import PRODUCTION_ONLY
from .pipelinebase import CHECK_STAGES, http_get, promote_names, STAGE_LABELS, stage_names, StageFailed, wait_healthy
from .pipelinechecks import ChecksStages
from .pipelinepromote import PromoteStages
from .pipelinerelease import ReleaseStages
from .pipelinetests import TestStages
from .workqueue import Postponed

LOG_KEEP = 30000        # caracteres de log guardados por estágio (o final do log é o que importa)
FIRM = ("backup", "release", "deploy")     # cortar no meio deixaria um backup, uma migração do banco ou uma réplica pela metade
ENV_SECONDS = 600       # idade máxima dos segredos lidos do cofre dentro de uma publicação (uma aprovação pode demorar horas)
BASE_BEFORE, BASE_AFTER = ["source", "preflight", "scan", "test"], ["build", "security"]


class Run(ChecksStages, TestStages, PromoteStages, ReleaseStages):
    def __init__(self, panel, dep_id) -> None:
        self.p, self.id = panel, dep_id
        self.db = panel.db
        self.dep = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        self.app = self.db.one("SELECT * FROM apps WHERE id=?", (self.dep["app_id"],))
        self.cfg, self.engine = panel.cfg, panel.engine
        self.maker = self.engine            # quem testa e constrói: este servidor ou outra máquina (farm.py)
        self.slug = self.app["slug"]
        self.repo = self.cfg.repos_dir / self.slug
        self.prev = self.db.one("SELECT * FROM deployments WHERE id=?", (self.app["current_deployment_id"],)) if self.app["current_deployment_id"] else None
        self.sha7 = (self.dep["commit_sha"] or "")[:7]
        self.extra = json.loads(self.app["custom_stages"] or "[]")
        self.rollout_names: list[str] = []   # containers temporários do canário/blue-green
        self.touched = []       # réplicas alteradas por esta publicação (para restaurar em caso de falha)
        self.stale = []
        self.scan_result = {}
        self.image_id = None
        self._env: Any = None
        self._env_marks = {}
        self.stop = panel.deploys.deploy_stop(dep_id)
        self._noscan = ""               # por que a varredura da imagem não rodou
        self._cves = set()              # de onde vêm as falhas da imagem: "base", "pacote" ou "pronta"
        self.policy = panel.security.effective_policy(self.app)

    # ------------------------------------------------------------ infraestrutura de estágio
    def _stage(self, name, fn) -> None:
        row = self.db.one("SELECT id FROM stages WHERE deployment_id=? AND name=?", (self.id, name))
        sid, buf = row["id"], []

        last = [0.0]

        def flush() -> None:
            self.db.x("UPDATE stages SET log=? WHERE id=?", ("\n".join(buf)[-LOG_KEEP:], sid))
            last[0] = time.time()

        def log(msg) -> None:
            buf.append(str(msg))
            if time.time() - last[0] > 0.4:        # não regrava o log inteiro a cada linha (builds barulhentos)
                flush()

        told: list[Any] = ["", 0.0]

        def doing(text) -> None:
            """O que a etapa faz agora, fora do log: o texto muda o tempo todo e some quando ela termina."""
            if text != told[0] and time.time() - told[1] > 0.8:
                told[:] = [text, time.time()]
                self.db.x("UPDATE stages SET doing=? WHERE id=?", (text[:200], sid))

        self.db.x("UPDATE stages SET status='running', started_at=? WHERE id=?", (time.time(), sid))
        status = "success"
        try:
            with self.stop.firm() if name in FIRM else contextlib.nullcontext(), progress.heard(doing, log):
                res = fn(log)
            if self.stop.asked.is_set():
                raise halt.Cancelled
            if res in ("skipped", "warning"):
                status = res
        except Exception as e:  # noqa: BLE001
            if self.stop.asked.is_set():
                log(f"⊘ publicação cancelada por {self.stop.who}")
                status = "cancelled"
            else:
                log(f"✘ {e}" if isinstance(e, StageFailed) else f"✘ erro inesperado: {type(e).__name__}: {e}")
                status = "failed"
        flush()
        known = status == "warning" and not (self._cves or self._noscan) and self._seen_before(name, "\n".join(buf))
        self.db.x("UPDATE stages SET status=?, finished_at=?, doing='', known=? WHERE id=?", (status, time.time(), int(known), sid))
        if status == "cancelled":
            raise halt.Cancelled(self.stop.who)
        if status == "failed":
            raise StageFailed(name)

    def _seen_before(self, name, log):
        """O aviso é o mesmo da última publicação que passou por esta etapa? Então não é novidade desta versão."""
        old = self.db.one("""SELECT s.status, s.log FROM stages s JOIN deployments d ON d.id=s.deployment_id
                             WHERE d.app_id=? AND d.id<? AND d.status='success' AND s.name=? AND s.status IN ('success','warning') ORDER BY d.id DESC LIMIT 1""", (self.app["id"], self.id, name))
        return bool(old) and old["status"] == "warning" and problems.seen_before(name, log, old["log"])

    def _retry_net(self, log, what, fn):
        """Repete só quando a falha é de rede passageira (DNS, timeout, reset, 5xx do Git). Erros de verdade (senha, branch, código) falham de primeira."""
        delays = tuple(getattr(self.p, "retry_delays", (0, 3, 9)))
        for i, wait in enumerate(delays):
            if wait:
                time.sleep(wait)
            try:
                return fn()
            except Exception as e:  # noqa: BLE001
                if i == len(delays) - 1 or not diagnose.is_transient(str(e)):
                    raise
                log(f"⚠ {what}: falha passageira de rede — {diagnose.first_error(str(e), 160)}")
                log(f"  tentando de novo ({i + 2}/{len(delays)}) em {delays[i + 1]} s…")

    def _skip(self, name, why) -> None:
        self._stage(name, lambda log: (log(why), "skipped")[1])

    def _finish(self, status, note="") -> None:
        if status == "cancelled":
            self.db.x("UPDATE deployments SET status=?, finished_at=?, note=? WHERE id=?", (status, time.time(), note, self.id))
            self._no_longer_slow()
            if self.dep["trigger"] not in ("scale", "check"):
                self.p.git.github_report(self.app, self.id, "error", "publicação cancelada")
            return
        if self.dep["trigger"] == "check":      # validação sem publicar: status próprio, sem status no GitHub nem notificação
            self._no_longer_slow()
            status = "checked" if status in ("success", "checked") else "check_failed"
            self.db.x("UPDATE deployments SET status=?, finished_at=?, note=? WHERE id=?", (status, time.time(), note, self.id))
            return
        self.db.x("UPDATE deployments SET status=?, finished_at=?, note=? WHERE id=?", (status, time.time(), note, self.id))
        if self.dep["trigger"] not in ("scale",):
            self.p.git.github_report(self.app, self.id, "success" if status == "success" else "failure", note or (f"publicado {self._where()}" if status == "success" else "falhou"))
        trig = self.dep["trigger"]
        noted = self.db.q("SELECT name, known FROM stages WHERE deployment_id=? AND status='warning' ORDER BY ord", (self.id,))
        warn, old = ([STAGE_LABELS.get(r["name"], r["name"]) for r in noted if bool(r["known"]) == k] for k in (False, True))
        ev = "deploy.failed" if status == "failed" else ("rollback" if trig == "rollback" else ("deploy.attention" if warn else "deploy.success"))
        what = {"rollback": "Volta de versão", "scale": "Mudança de réplicas", "promote": "Promoção"}.get(trig, "Publicação")
        diag = getattr(self, "_diag", None)
        failed_stage = self.db.one("SELECT name FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (self.id,))
        extra = ""
        if diag and status == "failed":
            extra = f"\nCausa provável: {diag['cause']}\nSugestão: {diag['fix'][0]}"
        verb = "falhou" if status == "failed" else ("concluída com avisos" if warn else "concluída")
        body = f"commit {self.sha7 or '-'} · gatilho {trig}"
        if self.app["environment"] and status == "success":
            body += "\nPublicado no ambiente de teste: confira e promova para a produção, na aba Ambientes."
        if status == "failed" and failed_stage and "Falhou em" not in (note or ""):
            body += f"\nFalhou em: {STAGE_LABELS.get(failed_stage['name'], failed_stage['name'])}"
        if warn and status != "failed":
            body += "\nPrecisa de atenção: " + ", ".join(warn) + " (passou, mas com ressalvas; veja o log do estágio)"
        elif old and status != "failed":
            body += "\nOs avisos são os mesmos da versão anterior: " + ", ".join(old)
        about = f"deploy:{self.app['id']}"
        self.p.notifier.settled(about)          # vale o resultado mais novo: a falha de antes não pede mais nada
        found = self._problems() if noted and ev in ("deploy.attention", "deploy.success") else {}
        if ev in ("deploy.attention", "deploy.success") and "build" in {r["name"] for r in self.db.q("SELECT name FROM stages WHERE deployment_id=? AND status='success'", (self.id,))}:
            inbox.settle_problems(self.db, self.app["id"], keep=found)
        self.p.notifier.send(ev, f"{what} #{self.id} de {self.app['name']}: {verb}", body + (f"\n{note}" if note else "") + extra,
                             actions=self.p.deploys.notify_actions(self.app["id"], self.id, ev), link=f"#/apps/{self.app['id']}/pipelines/{self.id}", app_id=self.app["id"], about=about, problems=found if ev == "deploy.attention" else None,
                             problem=problems.FINE + datetime.now(self.p.testing._tz()).strftime("%Y-%m-%d") if ev == "deploy.success" and not old else "")

    def _no_longer_slow(self) -> None:
        """Terminou sem passar pelo aviso de resultado: o de demora não pede mais nada."""
        self.db.x("UPDATE inbox SET settled_at=? WHERE event='deploy.slow' AND app_id=? AND settled_at IS NULL", (time.time(), self.app["id"]))

    def _problems(self) -> dict[Any, Any]:
        """{código: (título, detalhes)} do que ficou com aviso nesta publicação."""
        out = {}
        for r in self.db.q("SELECT name, log FROM stages WHERE deployment_id=? AND status='warning' ORDER BY ord", (self.id,)):
            codes = [r["name"]]
            if r["name"] == "security" and (self._cves or self._noscan):
                codes = [problems.BASE] * ("base" in self._cves) + [problems.PACKAGE] * ("pacote" in self._cves) + [problems.READY] * ("pronta" in self._cves) + [problems.NOSCAN] * bool(self._noscan) + ["security"] * ("⚠ Dockerfile" in (r["log"] or ""))
            for code in codes:
                out[code] = (problems.title(code, STAGE_LABELS.get(r["name"], r["name"])), problems.no_scan(self._noscan) if code == problems.NOSCAN else problems.details(r["log"]))
        return out

    def _where(self) -> str:
        return "no ambiente de teste" if self.app["environment"] else "em produção"

    def _plan(self, desired) -> None:
        """Reorganiza os estágios ainda não executados (o repositório pode acrescentar estágios depois do 'source')."""
        rows = {r["name"]: r for r in self.db.q("SELECT id,name,status FROM stages WHERE deployment_id=?", (self.id,))}
        if self.dep["trigger"] == "check":      # validação: só código, testes, estágios extras, build e segurança
            desired = [n for n in desired if n in CHECK_STAGES or n not in STAGE_LABELS]
        elif self.dep["trigger"] == "promote":
            desired = promote_names(desired)
        for i, name in enumerate(desired):
            if name in rows:
                self.db.x("UPDATE stages SET ord=? WHERE id=?", (i, rows[name]["id"]))
            else:
                self.db.x("INSERT INTO stages(deployment_id,ord,name) VALUES(?,?,?)", (self.id, i, name))
        for name, r in rows.items():
            if name not in desired and r["status"] == "pending":
                self.db.x("DELETE FROM stages WHERE id=?", (r["id"],))

    def _apply_repo_config(self, cfg, log) -> None:
        """opsteira.toml sobrescreve a configuração cadastrada no painel e fica registrado no app. Regra obrigatória vale mais que ele."""
        name = repoconfig.file_in(self.repo) or repoconfig.FILENAME
        if name != repoconfig.FILENAME:
            log(f"o arquivo {name} continua valendo; quando puder, renomeie para {repoconfig.FILENAME}")
        cfg, refused = self.p.deploys.split_locked(self.app, cfg)
        if refused:
            log(f"⚠ {name}: ignorado o que é regra obrigatória da Pipeline padrão: " + ", ".join(refused))
        simple = {k: v for k, v in cfg.items() if k != "stages" and not k.startswith("_") and not (self.app["environment"] and k in PRODUCTION_ONLY)}
        sec_repo = {}
        if cfg.get("_security_policy"):
            sec_repo["preset"] = cfg["_security_policy"]
        if cfg.get("_runtime"):
            try:
                sec_repo["runtime"] = ds.normalize_runtime(cfg["_runtime"])
            except ds.PolicyError as e:
                raise StageFailed(f"{name} [runtime]: {e}")
        self.db.x("UPDATE apps SET sec_repo=? WHERE id=?", (json.dumps(sec_repo) if sec_repo else "", self.app["id"]))
        self.p.deploys.follow_refresh(self.app, log)
        if simple:
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in simple)} WHERE id=?", (*simple.values(), self.app["id"]))
            log(f"{name}: " + ", ".join(f"{k}={v}" for k, v in simple.items()))
        self.app = self.db.one("SELECT * FROM apps WHERE id=?", (self.app["id"],))
        steps = self.p.deploys.default_steps(self.app)
        if steps:                        # só neste deploy: não vira configuração da aplicação
            self.app.update(steps)
            log("da pipeline padrão, porque a aplicação não tem os próprios: " + ", ".join(f"{k}={v}" for k, v in steps.items()))
        self.policy = self.p.security.effective_policy(self.app)
        for n in self.policy.get("_notes", []):
            log("⚠ " + n)
        if sec_repo:
            log(f"{name}: política de segurança do repositório aplicada (só endurece): " + ", ".join(sorted(sec_repo)))
        self.extra = cfg.get("stages") or json.loads(self.app["custom_stages"] or "[]")   # opsteira.toml vence a tela
        self._plan(stage_names(bool(self.app["require_approval"]), [e["name"] for e in self.extra], bool(self.app["backup_before_deploy"]), bool(self.app["release_command"]), bool(self.app["require_ci"]), self._strategy(), bool(self.db.setting("image_publish_ref")), self.p.testing.tests_after(self.app, self.dep["trigger"])))
        if self.extra:
            log(f"{len(self.extra)} estágio(s) extra: " + ", ".join(e["name"] for e in self.extra))
        a = self.app
        snap = {"container_port": a["container_port"], "health_path": a["health_path"], "dockerfile": a["dockerfile"], "release_command": a["release_command"] or "", "memory": a["memory"], "cpus": a["cpus"],
                "test_command": a["test_command"] or "", "env_keys": sorted(self.p.apps.effective_env(a["id"]).keys()), "stages": [e["name"] for e in self.extra], "repo": cfg}
        self.db.x("UPDATE deployments SET snapshot=? WHERE id=?", (json.dumps(snap), self.id))

    def env(self):
        env = self._values()
        env["APP_VERSION"] = self.sha7 or env.get("APP_VERSION", "dev")
        env.setdefault("PORT", str(self.app["container_port"]))
        return env

    def _values(self, log=lambda m: None) -> dict[str, Any]:
        """Variáveis com os segredos do cofre externo já lidos. Ficam na memória deste deploy: assim a volta para a versão anterior não depende do cofre."""
        if not self._env or time.time() - self._env[0] > ENV_SECONDS:
            try:
                self._env_marks = self.p.apps.env_marks(self.app["id"])
                self._env = (time.time(), self.p.vaults.runtime_env(self.app["id"], log))
            except self.p.Error as e:
                if not self._env:
                    raise StageFailed(str(e)) from None
        return dict(self._env[1])

    def _now_live(self) -> None:
        """Esta publicação passa a ser a que está no ar."""
        self.db.x("UPDATE apps SET current_deployment_id=? WHERE id=?", (self.id, self.app["id"]))
        self._containers_changed()

    def _containers_changed(self) -> None:
        """Os containers acabaram de ser recriados com as variáveis desta publicação, então a aplicação está ligada."""
        self.p.apps.env_applied(self.app["id"], self._env_marks)
        self.p.apps.app_running_again(self.app["id"])

    def _k8s_pl(self):
        act, _ = self.p.machines.placements(self.app, persist=False)
        return act[0] if act and act[0].get("k8s") else None

    def _strategy(self):
        return "rolling" if (self.app["kind"] != "web" or self._k8s_pl()) else self.app["strategy"]

    def _start(self, name, image, port, log, eng=None, bind="127.0.0.1", volumes=None, noport=False, k8s=None) -> None:
        worker = noport or self.app["kind"] == "worker"
        env = self.env()
        if worker:
            env.pop("PORT", None)
        e = eng or self.engine
        try:
            rt = self.p.security.runtime_for(self.app, e, log, local=e is self.engine)
        except self.p.Error as err:
            raise StageFailed(str(err)) from None
        with self.stop.firm():          # cortado no meio, o container nasceria sem ninguém para remover
            ok, out = e.start(name, image, env, port, 0 if worker else self.app["container_port"],
                              labels={"opsteira.app": self.slug, "opsteira.deployment": str(self.id)},
                              memory=self.app["memory"], cpus=self.app["cpus"], bind=bind, volumes=volumes,
                              command=(self.app["run_command"] or None) if self.app["kind"] == "worker" else None, runtime=rt, **({"k8s": k8s} if k8s else {}))
        if not ok:
            log(out)
            raise StageFailed(f"não foi possível iniciar o container {name}")

    # ------------------------------------------------------------ execução
    def execute(self, image_override=None) -> None:
        self.db.x("UPDATE deployments SET status='running', started_at=? WHERE id=?", (time.time(), self.id))
        a = self.app
        image = image_override or self.dep["image"]
        try:
            if image_override:
                self._values()
                why = "escala" if self.dep["trigger"] == "scale" else "rollback"
                for s in ("source", "preflight", "scan", "test", "build", "security"):
                    self._skip(s, f"reaproveitando a imagem {image_override} ({why}, sem rebuild)")
                for opt, msg in (("publish", "a imagem já foi publicada"), ("canary", "a versão já foi validada em produção"), ("bluegreen", "a versão já foi validada em produção"), ("ci", "a versão já passou pelo CI"), ("approval", "versão já aprovada anteriormente"), ("backup", "dados não mudam nesta operação"), ("release", "a versão já passou pelo release")):
                    if self.db.one("SELECT 1 FROM stages WHERE deployment_id=? AND name=?", (self.id, opt)):
                        self._skip(opt, f"{why}: {msg}")
            else:
                image = self._before_release(self._promote() if self.dep["trigger"] == "promote" else self._source_to_security())
            if self.dep["trigger"] == "check":
                for st in self.db.q("SELECT name FROM stages WHERE deployment_id=? AND status='pending'", (self.id,)):
                    self._skip(st["name"], "validação sem publicar: a produção não é alterada")
                self._finish("checked", "validação concluída (testes e segurança); nada foi publicado")
                return
            self._candidate(image)
            if a["kind"] == "web" and a["strategy"] in ("canary", "bluegreen") and not image_override and not self._k8s_pl():
                rollout.run_stage(self, image, http_get, wait_healthy, StageFailed)
            self._deploy_and_smoke(image)
        except Postponed:
            pass                    # aftercrash.py recomeça quando o painel abrir
        except halt.Cancelled as e:
            self._traffic_cleanup()
            self._on_cancel(str(e))
        except StageFailed as e:
            self._traffic_cleanup()
            self._on_failure(str(e))
        except Exception as e:  # noqa: BLE001
            self._traffic_cleanup()
            self._on_failure(f"erro inesperado: {e}")
        finally:
            self._traffic_cleanup()
            self.p.deploys.release(a["id"])

    # ------------------------------------------------------------ integridade do artefato (build → deploy)
    def _gate(self, image, eng, log, label) -> None:
        try:
            self.p.security.gate_artifact(self.app, image, eng, self.policy, log, label)
        except self.p.Error as e:
            raise StageFailed(str(e))
