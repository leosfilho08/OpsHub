"""Estágios que mudam a produção: backup, release, aprovação, candidata, troca das réplicas, conferência e volta em caso de falha."""
import json
import time

from . import halt
from .part import Part
from .pipelinebase import http_get, STAGE_LABELS, StageFailed, wait_healthy
from .proxy import SETTLE_SECONDS
from .stackbase import KEEP, KEEP_NAME


class ReleaseStages(Part):
    rollout_names: list[str]

    def _backup(self) -> None:
        def backup(log) -> str | None:
            made = self.p.copies.backup_app_data(self.app, "pre-deploy", self.dep["created_by"] or "pipeline", log, why=f"antes de publicar #{self.dep['id']}")
            if not made:
                log("a aplicação não tem bancos vinculados nem volumes: nada para salvar")
                return "skipped"
            log(f"✔ {made} backup(s) criado(s); para voltar os dados use a tela Backups")
            return None
        self._stage("backup", backup)

    def _send(self, image, eng):
        """Leva a imagem até o destino. Num cluster com registry privado, usa o login cadastrado e o repassa ao cluster."""
        host = (getattr(eng, "registry", "") or "").split("/")[0]
        with self.p.security.registry_scope(hosts={host}) as (cfg, errs):
            if errs:
                return False, "; ".join(errs)
            ok, out = self.engine.push_image_to(image, eng, config=cfg)
        login = ok and host and self.db.one("SELECT * FROM registries WHERE host=?", (host,))
        return eng.set_pull_login(host, login["username"], login["secret"]) if login else (ok, out)

    def _release(self, image) -> None:
        def release(log) -> None:
            cmd = self.app["release_command"]
            self._gate(image, self.engine, log, "antes do release")
            log(f"$ {cmd}")
            kp = self._k8s_pl()
            if kp:
                keng = self.engine.for_server(kp["server"])
                ok, out = self._send(image, keng)
                ok, out = keng.run_release(image, cmd, self.env(), memory=self.p.testing.once_memory(self.app)) if ok else (ok, out)
            else:
                ok, out = self.engine.run_release(image, cmd, self.env(), self.p.apps.volume_mounts(self.app["id"]), runtime=self.p.security.runtime_for(self.app, self.engine, log), memory=self.p.testing.once_memory(self.app))
            log(out)
            if not ok:
                raise StageFailed("comando de release falhou (a produção não foi alterada; restaure o backup do banco se a migração foi parcial)")
        self._stage("release", release)

    def _after_restart(self, log) -> None:
        """Um reinício começado enquanto a aprovação esperava termina antes: os dois trocariam os mesmos containers."""
        said, since = False, time.time()
        while True:
            with self.p._mu:
                if self.app["id"] not in self.p._restarting:
                    return
            if not said and time.time() - since > 0.5:          # o log só é regravado de tempos em tempos: falar antes disso não aparece
                log("⏳ esperando o reinício da aplicação terminar")
                said = True
            halt.sleep(0.2)

    def _approval(self) -> None:
        about = f"approval:{self.id}"

        def wait(log) -> None:
            self.db.x("UPDATE deployments SET status='waiting', approval='pending' WHERE id=?", (self.id,))
            self.p.notifier.send("approval", f"Aprovação necessária: {self.app['name']} #{self.id}", f"commit {self.sha7}{': ' + self.dep['commit_msg'] if self.dep['commit_msg'] else ''}\nAprove ou rejeite no painel (aba Publicações).", actions=self.p.deploys.notify_actions(self.app["id"], self.id, "approval"), link=f"#/apps/{self.app['id']}/pipelines/{self.id}", app_id=self.app["id"], about=about)
            log("⏸ testes e segurança passaram; aguardando um administrador aprovar a publicação em produção")
            end = time.time() + self.p.approval_timeout
            while True:
                r = self.db.one("SELECT approval, approved_by FROM deployments WHERE id=?", (self.id,))
                if r["approval"] == "approved":
                    self.db.x("UPDATE deployments SET status='running' WHERE id=?", (self.id,))
                    log(f"✔ aprovado por {r['approved_by']}")
                    self._after_restart(log)
                    return
                if r["approval"] == "rejected":
                    raise StageFailed(f"rejeitado por {r['approved_by']}")
                if r["approval"] != "pending":
                    raise StageFailed("tempo de aprovação esgotado")
                # uma resposta dada no último instante vale: só expira se ainda estiver pendente
                if (time.time() >= end or self.p.stop_flag.is_set()) and self.db.count_x("UPDATE deployments SET approval='expired' WHERE id=? AND approval='pending'", (self.id,)):
                    raise StageFailed("tempo de aprovação esgotado")
                halt.sleep(0.1)

        def approval(log) -> None:
            try:
                wait(log)
            finally:
                self.p.notifier.settled(about)

        self._stage("approval", approval)

    def _candidate(self, image) -> None:
        a = self.app
        if a["kind"] == "cron":
            return self._stage("candidate", lambda log: (log("cron job: não há container permanente para testar; o comando roda nos horários agendados"), "skipped")[1])
        if a["kind"] == "worker":
            return self._worker_candidate(image)

        def cand(log) -> str | None:
            self._gate(image, self.engine, log, "candidato")
            name = f"tb-{self.slug}-cand"
            # O banco em arquivo que o guia guardou: sem ele a candidata subiria sem as tabelas que o Release acabou de criar. O SQLite aceita dois processos
            file_db = [m for m in self.p.apps.volume_mounts(a["id"]) if m == (f"tb-vol-{self.slug}-{KEEP_NAME}", KEEP)]
            with self.p.apps.temp_port() as port:
                self._start(name, image, port, log, volumes=file_db)
            log(f"candidato iniciado em 127.0.0.1:{port}; aguardando health check {a['health_path']}")
            try:
                if not wait_healthy(port, a["health_path"], self.p.health_timeout, log):
                    log(self.engine.logs(name, 30))
                    raise StageFailed("candidato não ficou saudável; produção NÃO foi alterada")
                log("✔ candidato saudável")
                return self._test_candidate(name, port, log)
            finally:
                self.engine.stop(name)
        self._stage("candidate", cand)

    def _traffic_cleanup(self) -> None:
        """Remove containers temporários do canário/blue-green e devolve 100% do tráfego às réplicas normais."""
        if not self.rollout_names:
            return
        names, self.rollout_names = self.rollout_names, []
        try:
            self.p.network.set_traffic(self.app["id"], None)
        except Exception:  # noqa: BLE001
            pass
        for n in names:
            try:
                self.engine.stop(n)
            except Exception:  # noqa: BLE001
                pass

    def _worker_candidate(self, image) -> None:
        def cand(log) -> None:
            self._gate(image, self.engine, log, "candidato")
            name = f"tb-{self.slug}-cand"
            self._start(name, image, 0, log, noport=True)
            halt.sleep(self.p.worker_grace)
            st = self.engine.status(name)
            log(f"worker iniciado; estado após {self.p.worker_grace:g}s: {st}")
            try:
                if st != "running":
                    log(self.engine.logs(name, 30))
                    raise StageFailed("o worker encerrou logo ao iniciar; produção NÃO foi alterada")
            finally:
                self.engine.stop(name)
        self._stage("candidate", cand)

    def _placements(self):
        act, self.stale = self.p.machines.placements(self.app)
        return act

    def _deploy_and_smoke(self, image) -> None:
        a = self.app
        plc = self._placements()

        if a["kind"] == "cron":
            return self._cron_deploy(image)
        worker = a["kind"] == "worker"

        def deploy(log) -> None:
            n = len(plc)
            touched_gate = []
            log(f"{n} réplica(s); atualização uma a uma (rolling): " + ("cada réplica só é considerada pronta depois de ficar rodando" if worker else "cada réplica só é considerada pronta depois do health check"))
            settle = a["domain"] and not worker and self.db.setting("proxy_enabled") == "1"
            for i, pl in enumerate(plc):
                eng = self.engine.for_server(pl["server"])
                if settle and i:
                    log(f"aguardando {SETTLE_SECONDS}s para o domínio voltar a usar a réplica anterior antes de trocar a próxima")
                    halt.sleep(SETTLE_SECONDS)
                self.touched.append(pl)
                if pl.get("k8s"):
                    self._deploy_k8s(pl, eng, image, log, worker)
                    continue
                if pl["server"]:
                    ok, msg = self._send(image, eng)
                    log(f"imagem enviada para {pl['server']['name']}" if ok else f"falha ao enviar a imagem para {pl['server']['name']}: {msg}")
                    if not ok:
                        raise StageFailed(f"não foi possível enviar a imagem para {pl['server']['name']}")
                    self._gate(image, eng, log, f"depois do envio para {pl['server']['name']}")
                elif not touched_gate:
                    self._gate(image, self.engine, log, "deploy")
                    touched_gate.append(1)
                self.p.machines.keep_logs(a, pl["name"], eng)
                self._start(pl["name"], image, pl["port"], log, eng=eng, bind=pl["bind"], volumes=self.p.apps.volume_mounts(a["id"]))
                if worker:
                    halt.sleep(self.p.worker_grace)
                    if eng.status(pl["name"]) != "running":
                        log(eng.logs(pl["name"], 30))
                        raise StageFailed(f"worker {pl['name']} encerrou logo ao iniciar")
                elif not wait_healthy(pl["port"], a["health_path"], self.p.health_timeout, log, host=pl["host"]):
                    log(eng.logs(pl["name"], 30))
                    raise StageFailed(f"réplica {pl['name']} não ficou saudável")
                log(f"✔ {pl['name']} em {pl['where']}")
            self.p.machines.remove_replicas(a["id"], self.stale)
        self._stage("deploy", deploy)

        def smoke(log) -> None:
            for pl in plc:
                if pl.get("k8s"):
                    self._smoke_k8s(pl, self.engine.for_server(pl["server"]), worker, log)
                    continue
                if worker:
                    eng = self.engine.for_server(pl["server"])
                    if eng.status(pl["name"]) != "running":
                        raise StageFailed(f"conferência falhou: worker {pl['name']} não está rodando")
                    log(f"✔ {pl['name']} rodando")
                    continue
                if not wait_healthy(pl["port"], a["health_path"], self.p.health_timeout, log, host=pl["host"]):
                    raise StageFailed(f"conferência falhou em {pl['name']}")
                st, body, ms = http_get(pl["port"], "/version", host=pl["host"])
                if st == 200:
                    try:
                        v = json.loads(body).get("version")
                    except Exception:  # noqa: BLE001
                        v = None
                    if v is not None and self.sha7 and v != self.sha7:
                        raise StageFailed(f"/version de {pl['name']} devolveu {v}, esperado {self.sha7}")
                log(f"✔ {pl['name']} saudável ({ms:.0f} ms)")
        self._stage("smoke", smoke)
        self._after_tests(plc[0])
        self._now_live()
        self._finish("success")
        self.p.deploys.prune_images(a["id"])
        self.p.machines.sync_proxy(settle=SETTLE_SECONDS if a["domain"] and not worker else 0)      # recarregar cancela quem ainda espera a réplica voltar

    def _deploy_k8s(self, pl, eng, image, log, worker) -> None:
        a = self.app
        log(f"destino: cluster Kubernetes {pl['server']['name']} (namespace {eng.ns}); {pl['replicas']} réplica(s) dentro de um Deployment, com atualização progressiva nativa")
        ok, msg = self._send(image, eng)
        log(f"imagem disponível para o cluster ({eng.load_mode})" if ok else f"falha ao enviar a imagem ao cluster: {msg}")
        if not ok:
            raise StageFailed("não foi possível enviar a imagem para o cluster")
        if self.db.one("SELECT 1 FROM app_databases WHERE app_id=?", (a["id"],)):
            log("aviso: os bancos vinculados são containers deste servidor e não são alcançáveis de dentro do cluster; aponte as variáveis de conexão para um banco acessível pelo cluster")
        k8s = {"replicas": pl["replicas"], "health_path": a["health_path"], "domain": a["domain"], "deadline": max(120, int(self.p.health_timeout) * 10)}
        self._start(pl["name"], image, pl["port"], log, eng=eng, volumes=self.p.apps.volume_mounts(a["id"]), k8s=k8s)
        ok, out = eng.wait_ready(pl["name"], timeout=max(60, int(self.p.health_timeout) * 10))
        log(out)
        if not ok:
            log(eng.logs(pl["name"], 30))
            raise StageFailed(f"o Deployment {pl['name']} não ficou pronto: o Kubernetes mantém as réplicas da versão anterior atendendo")
        log(f"✔ {pl['name']} no cluster {pl['server']['name']} ({pl['replicas']} réplica(s))")

    def _smoke_k8s(self, pl, eng, worker, log) -> None:
        a = self.app
        if worker:
            if eng.status(pl["name"]) != "running":
                raise StageFailed(f"conferência falhou: worker {pl['name']} não está rodando")
            log(f"✔ {pl['name']} rodando")
            return
        st, _, ms = eng.probe(pl["name"], a["container_port"], a["health_path"])
        if not 200 <= st < 400:
            raise StageFailed(f"conferência falhou em {pl['name']} (health check pelo API server)")
        st, body, ms2 = eng.probe(pl["name"], a["container_port"], "/version")
        if st == 200:
            try:
                v = json.loads(body).get("version")
            except Exception:  # noqa: BLE001
                v = None
            if v is not None and self.sha7 and v != self.sha7:
                raise StageFailed(f"/version de {pl['name']} devolveu {v}, esperado {self.sha7}")
        log(f"✔ {pl['name']} saudável ({ms:.0f} ms)")

    def _cron_deploy(self, image) -> None:
        a = self.app

        def deploy(log) -> None:
            self._gate(image, self.engine, log, "deploy")
            log(f"agendamento «{a['schedule']}» passa a usar a imagem {image}")
            log(f"comando: {a['run_command']}")
        self._stage("deploy", deploy)
        self._stage("smoke", lambda log: (log("verificação: a imagem existe e o comando está definido"), None)[1] if self.engine.image_exists(image) and a["run_command"] else (_ for _ in ()).throw(StageFailed("imagem ausente ou comando vazio")))
        self._now_live()
        self._finish("success")
        self.p.deploys.prune_images(a["id"])

    def _restore(self) -> tuple[int, int, str]:
        """Volta cada réplica já alterada para a versão anterior. → (restauradas, total, observações)"""
        a, note = self.app, ""
        restored = 0
        for pl in self.touched:
            eng = self.engine.for_server(pl["server"])
            if self.prev and self.prev.get("image") and self.engine.image_exists(self.prev["image"]):
                if pl["server"]:
                    self._send(self.prev["image"], eng)
                try:
                    self.p.security.gate_artifact(a, self.prev["image"], eng, self.policy, lambda m: None, "restauração")
                except self.p.Error as e:
                    note += f" · {e}; réplica {pl['name']} parada em vez de restaurada"
                    eng.stop(pl["name"])
                    continue
                self.p.machines.keep_logs(a, pl["name"], eng)
                ok, _ = eng.start(pl["name"], self.prev["image"], {**self.env(), **self.p.apps.version_env(self.prev)}, pl["port"], 0 if a["kind"] == "worker" else a["container_port"],
                                  memory=a["memory"], cpus=a["cpus"], bind=pl["bind"], volumes=self.p.apps.volume_mounts(a["id"]), command=(a["run_command"] or None) if a["kind"] == "worker" else None,
                                  runtime=self.p.security.runtime_for(a, eng, local=not pl["server"]))
                restored += 1 if ok else 0
            else:
                eng.stop(pl["name"])
        if restored:
            self._containers_changed()
        return restored, len(self.touched), note

    def _undo(self) -> str:
        """Marca o que faltava como pulado e, se a produção foi tocada, volta a versão anterior em cada réplica. Devolve o que dizer sobre isso."""
        self.db.x("UPDATE stages SET status='skipped' WHERE deployment_id=? AND status IN ('pending','running')", (self.id,))
        row = self.db.one("SELECT status FROM stages WHERE deployment_id=? AND name='deploy'", (self.id,))
        if not row or row["status"] not in ("success", "failed", "cancelled"):
            return " · a produção não foi alterada"
        restored, total, extra = self._restore()
        if self.prev and self.prev.get("image"):
            return extra + f" · volta automática para a publicação #{self.prev['id']} ({restored}/{total} réplicas {'ok' if restored == total else 'FALHOU'})"
        return extra + " · sem versão anterior; containers removidos"

    def _on_cancel(self, who) -> None:
        """Alguém cancelou: nada a diagnosticar nem a avisar, só deixar no ar o que já estava."""
        note = f"Cancelada por {who}" + self._undo()
        if self.db.one("SELECT 1 FROM stages WHERE deployment_id=? AND name='release' AND status='success'", (self.id,)):
            note += " · o comando de release já tinha terminado, e o que ele mudou no banco continua"
        self.db.x("UPDATE deployments SET approval='expired' WHERE id=? AND approval='pending'", (self.id,))
        self._finish("cancelled", note)

    def _on_failure(self, why) -> None:
        """Falha: explica a causa e, se a produção foi tocada, volta a versão anterior."""
        names = {r["name"] for r in self.db.q("SELECT name FROM stages WHERE deployment_id=?", (self.id,))}
        note = (f"Falhou em: {STAGE_LABELS.get(why, why)}" if why in names else f"Falhou: {why}") + self._undo()
        a = self.app
        try:
            dep = self.db.one("SELECT * FROM deployments WHERE id=?", (self.id,))
            dep["note"] = note
            diag = self.p.assistant._compute_diagnosis(dep)
            self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(diag), self.id))
        except Exception:  # noqa: BLE001
            diag = None
        self._diag = diag
        self._finish("failed", note)
        self.db.audit("sistema", "deploy.falhou", f"{a['name']}#{self.id}", note)
        self.p.assistant.ai_auto_explain(self.id)
