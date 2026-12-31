"""Webhook do Git, coleta de saúde, busca de commits e modo econômico."""
import json
import shutil
import threading
import time
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from . import gitops, pipeline, security
from .area import Area
from .db import ident
from .deployqueue import QUEUE_SECONDS
from .errors import PanelError
from .logs import get_logger


HOUSEKEEPING_SECONDS = 3600
PROBES = 16                 # aplicações perguntadas ao mesmo tempo
# Dias de cada amostra. As dos containers só servem para o estado de agora e para os avisos dos últimos minutos: o gráfico usa `samples`
KEEP_DAYS = {"samples": 1, "ctr_samples": 1, "host_samples": 7}
DELETE_ROWS = 20_000        # por vez: apagar milhões de linhas de uma vez deixaria as telas esperando
# Quem publica sozinho a cada push. O ambiente de teste obedece ao ajuste da produção e, enquanto recebe os pushes dela, ela fica de fora.
AUTO_DEPLOYED = """SELECT a.* FROM apps a LEFT JOIN apps p ON p.id=a.preview_of AND a.environment='test'
    WHERE COALESCE(p.auto_deploy, a.auto_deploy)=1 AND a.stopped_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM apps t WHERE t.preview_of=a.id AND t.environment='test' AND (a.test_gate=1 OR t.branch=a.branch))"""


class BackgroundMixin(Area):
    # ------------------------------------------------------------------ webhook GitHub
    def webhook(self, app_id, headers, body, provider="github") -> dict[str, Any]:
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if provider == "gitlab":
            ok = bool(a) and security.verify_gitlab_token(a["webhook_secret"], headers.get("X-Gitlab-Token", ""))
            ev = {"Push Hook": "push", "Merge Request Hook": "pull_request", "Pipeline Hook": "pipeline", "Tag Push Hook": "tag"}.get(headers.get("X-Gitlab-Event", ""), headers.get("X-Gitlab-Event", ""))
        else:
            ok = bool(a) and security.verify_github_signature(a["webhook_secret"], body, headers.get("X-Hub-Signature-256", ""))
            ev = headers.get("X-GitHub-Event", "")
        if not ok:
            # um registro por minuto e por aplicação: o endereço é público, e quem insiste não pode encher a auditoria
            if a and not self.db.one("SELECT 1 FROM audit WHERE action='webhook.rejeitado' AND target=? AND ts>?", (str(app_id), time.time() - 60)):
                self.db.audit(provider, "webhook.rejeitado", str(app_id))
            raise PanelError("assinatura inválida" if provider == "github" else "token do webhook inválido", 401)
        if ev == "ping":
            return {"ok": True, "msg": "pong"}
        try:
            payload = json.loads(body)
        except ValueError:
            raise PanelError("payload inválido")
        if not isinstance(payload, dict):
            raise PanelError("payload inválido")
        if ev == "pipeline":      # GitLab: Pipeline Hook concluído = CI mudou
            st = (payload.get("object_attributes") or {}).get("status")
            ev, payload = "workflow_run", {"action": "completed" if st in ("success", "failed", "canceled", "skipped") else "in_progress"}
        if ev != "push":
            return self.p.git.github_webhook_event(a, ev, payload) or {"ok": True, "msg": f"evento {ev} ignorado"}
        target = self.p.apps.push_target(a, str(payload.get("ref", "")).removeprefix("refs/heads/"))
        if not target:
            return {"ok": True, "msg": "branch diferente; ignorado"}
        if not a["auto_deploy"]:
            return {"ok": True, "msg": "publicação automática desligada"}
        commit = payload.get("head_commit") or (payload.get("commits") or [{}])[-1]
        did = self.p.deploys.auto_deploy(provider, target["id"], "webhook", str(payload.get("after") or "")[:40], str((commit or {}).get("message") or "").split("\n")[0])
        if did is False:
            return {"ok": True, "msg": "este commit já tinha chegado; nada a fazer"}
        return {"ok": True, "deployment": did} if did else {"ok": True, "msg": "na fila: publica quando chegar a vez"}

    # ------------------------------------------------------------------ rotinas em segundo plano
    def _probe(self, a, pl) -> tuple[Any, Any]:
        """(status HTTP, ms) do health check: direto na porta do container ou pelo proxy do API server quando é cluster."""
        if pl.get("k8s"):
            st, _, ms = self.engine.for_server(pl["server"]).probe(pl["name"], a["container_port"], a["health_path"], 3)
            return st, ms
        st, _, ms = pipeline.http_get(pl["port"], a["health_path"], timeout=2, host=pl["host"])
        return st, ms

    def _ask_all(self, apps) -> tuple[dict[Any, Any], dict[Any, Any]]:
        """({servidor: consumo de cada container}, {(aplicação, container): (status, ms)}), perguntando a várias ao mesmo tempo: uma aplicação
        travada leva 2 s para desistir, e em fila poucas delas tomavam o ciclo inteiro das outras."""
        def stats(server):
            try:
                return self.engine.for_server(server).stats()
            except Exception:  # noqa: BLE001
                return {}

        def ask(a, pl):
            if a["kind"] == "worker":
                return (200 if self.engine.for_server(pl["server"]).status(pl["name"]) == "running" else 0), 0.0
            return self._probe(a, pl)
        places = [(a, pl) for a, act in apps for pl in act]
        servers = {pl["where"]: pl["server"] for _, pl in places}
        if not places:
            return {}, {}
        with ThreadPoolExecutor(min(PROBES, len(places) + len(servers)), thread_name_prefix="saude") as pool:
            reading = {where: pool.submit(stats, server) for where, server in servers.items()}
            answers = {(a["id"], pl["name"]): pool.submit(ask, a, pl) for a, pl in places}
        return {k: f.result() for k, f in reading.items()}, {k: f.result() for k, f in answers.items()}

    @staticmethod
    def _compose_sides(a) -> list[Any]:
        return [s["container"] for s in json.loads(a["compose_services"] or "[]") if not s["main"] and not s["once"]] if a["kind"] == "compose" else []

    def sample_once(self) -> None:
        now = time.time()
        samples, containers, local_placements, on_air = [], [], [], []
        apps = [(a, self.p.machines.placements(a, persist=False)[0]) for a in self.db.q("SELECT * FROM apps WHERE current_deployment_id IS NOT NULL AND kind!='cron' AND stopped_at IS NULL")]
        stats_by, answers = self._ask_all(apps)
        for a, act in apps:
            up, cpu, mem, lat = 0, 0.0, 0.0, 0.0
            codes = []
            local_placements += [pl for pl in act if not pl["server"]]
            for pl in act:
                key = pl["where"]
                st, ms = answers[a["id"], pl["name"]]
                codes.append(st)
                if self.p.apps.code_ok(a, st):
                    up += 1
                    lat = max(lat, ms)
                c, m = stats_by[key].get(pl["name"], (0.0, 0.0))
                cpu, mem = cpu + c, mem + m
            total = len(act)
            for c in self._compose_sides(a):     # os outros serviços do compose contam no consumo e na saúde, com a mesma leitura do `docker stats`
                seen = stats_by[act[0]["where"]].get(c)
                cc, cm = seen or (0.0, 0.0)
                cpu, mem, total = cpu + cc, mem + cm, total + 1
                up += 1 if up and seen else 0
                containers.append((now, "app", a["id"], c, act[0]["where"], cc, cm, 1 if seen else 0))
            for pl, code in zip(act, codes):
                c, m = stats_by[pl["where"]].get(pl["name"], (0.0, 0.0))
                containers.append((now, "app", a["id"], pl["name"], pl["where"], c, m, 1 if self.p.apps.code_ok(a, code) else 0))
            samples.append((now, a["id"], cpu, mem, 1 if up else 0, lat, up, total))
            self.p._health.setdefault(a["id"], {"fails": 0})["codes"] = codes
            self._health_alert(a, up, total)
            self.p.orgs._usage_add(a, now, cpu, mem, up, total, lat)
            on_air.append((a, act))
        self.db.many("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,?,?,?,?,?)", samples)
        self.db.many("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,?,?,?,?,?,?,?)", containers)
        for a, act in on_air:
            self.p.monitoring.usage_alerts(a, act, now)
        self.p.monitoring.sample_host(now)
        try:
            if self.db.one("SELECT 1 FROM databases UNION ALL SELECT 1 FROM services LIMIT 1"):
                local = next((stats_by[pl["where"]] for pl in local_placements if pl["where"] in stats_by), None)
                local = self.engine.stats() if local is None else local     # `docker stats` ocupa o Docker por 1 a 2 s: uma leitura por ciclo
                self.p.monitoring.sample_databases(now, local)
                self.p.monitoring.sample_services(now, local)
        except Exception:  # noqa: BLE001
            pass
        if now - self._housekept >= HOUSEKEEPING_SECONDS:
            self._housekept = now
            self._housekeeping(now)
        self.p.monitoring.evaluate_alerts()

    _housekept = 0.0

    def _housekeeping(self, now) -> None:
        """Limpeza que varre tabelas inteiras: de hora em hora basta."""
        for t, days in KEEP_DAYS.items():
            while self.db.count_x(f"DELETE FROM {ident(t)} WHERE rowid IN (SELECT rowid FROM {ident(t)} WHERE ts<? LIMIT {DELETE_ROWS})", (now - days * 86400,)) == DELETE_ROWS:
                time.sleep(0.01)
        self.db.x("DELETE FROM usage_hourly WHERE hour<?", (int((now - 400 * 86400) // 3600),))
        self.db.x("DELETE FROM tokens WHERE expires_at<?", (now,))
        for clean in (self.db.shrink if not self.p._running else bool, self.p.machines.terminal_cleanup, self.p.access.audit_cleanup, self.p.machines.kept_logs_cleanup, self.p.network.visits_cleanup, self._leftovers, lambda: self.engine.old_packages(now)):
            try:
                clean()
            except Exception:  # noqa: BLE001
                pass
        self.db.seal_existing()   # rede de segurança: cifra qualquer segredo que tenha entrado em texto puro

    def _leftovers(self) -> None:
        """Arquivos enviados ou preparados para baixar que sobraram de um painel desligado no meio."""
        for f in [x for name in ("envio-*", "importar-*", "baixar-*") for x in self.cfg.data_dir.glob(name)]:
            if time.time() - f.stat().st_mtime > 86400:
                f.unlink() if f.is_file() else shutil.rmtree(f)

    def _health_alert(self, a, up, total) -> None:
        """Aplicação fora do ar (2 amostras seguidas sem resposta, evita alarme falso) ou degradada (parte das réplicas)."""
        st = self.p._health.setdefault(a["id"], {"fails": 0})
        st["fails"] = st["fails"] + 1 if up == 0 else 0
        self.p.monitoring.set_alert(f"app.down:{a['id']}", st["fails"] >= 2 and not a["maintenance_at"], "critical", f"{a['name']} está fora do ar",
                       self.p.monitoring.app_situation(a, {"up": up, "total": total})[1], "health.down", "health.up")
        self.p.monitoring.set_alert(f"app.degraded:{a['id']}", 0 < up < total, "warning", f"{a['name']} com réplicas fora do ar", f"{up}/{total} réplicas saudáveis")

    def poll_once(self) -> None:
        for a in self.db.q(AUTO_DEPLOYED):
            try:
                head = gitops.remote_head(self.p.git.repo_of(a), self.p.git.clone_token(a), a["branch"])
            except gitops.GitError:
                continue
            if not head:
                continue
            if not a["last_seen_sha"]:
                self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (head, a["id"]))
            elif head != a["last_seen_sha"]:
                try:
                    self.p.deploys.auto_deploy("github-poll", a["id"], "poll", head)
                except PanelError:
                    pass

    def start_background(self) -> None:
        log = get_logger(self.cfg.logs_dir, "panel")
        self._ticking = set()
        threading.Thread(target=self.p.deploys.recover_deploys, args=(self.p.deploys.finish_interrupted(),), daemon=True).start()

        def loop(fn, every, stretch=1) -> None:
            # modo econômico: sem ninguém usando o painel, as rotinas que não precisam de pressa rodam menos vezes
            # (a espera é reavaliada a cada volta: assim que alguém abre o painel, a coleta retoma o ritmo normal)
            skipped = 0
            while not self.p.stop_flag.wait(every):
                skipped += 1
                if stretch and skipped < self.eco_factor():
                    continue
                skipped = 0
                self._ticking.add(fn.__name__)
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    log.exception("rotina %s falhou", fn.__name__)
                finally:
                    self._ticking.discard(fn.__name__)
        for fn, every in ((self.sample_once, self.cfg.sample_seconds), (self.poll_once, self.cfg.poll_seconds), (self.p.copies.backup_tick, 60), (self.p.network.visits_tick, 60), (self.p.catalog.catalog_tick, 600), (self.p.network.tunnel_tick, 60), (self.p.copies.offsite_tick, 60), (self.p.copies.restore_test_tick, 300), (self.p.data.pitr_tick, 300), (self.p.monitoring.check_servers_tick, 300), (self.p.network.certs_tick, 900), (self.p.monitoring.heartbeat_tick, 15), (self.prepare_tick, 10), (self.tools_tick, 10), (self.p.deploys.slow_tick, 20), (self.p.git.github_tick, 300), (self.p.monitoring.checks_tick, 300), (self.p.monitoring.monitoring_tick, 60), (self.p.testing.cron_tick, 20), (self.p.apps.previews_tick, 120), (self.p.vaults.vaults_tick, 3600), (self.p.ansible.ansible_drift_tick, 3600), (self.p.ansible.ansible_schedule_tick, 20), (self.p.testing.tests_tick, 20), (self.p.assistant.deps_tick, 3600), (self.p.catalog.service_updates_tick, 900), (self.p.deploys.queue_tick, QUEUE_SECONDS)):
            threading.Thread(target=loop, args=(fn, every, 0 if fn in (self.prepare_tick, self.tools_tick, self.p.deploys.slow_tick, self.p.copies.backup_tick, self.p.copies.offsite_tick, self.p.data.pitr_tick, self.p.monitoring.heartbeat_tick, self.p.testing.cron_tick, self.p.ansible.ansible_schedule_tick, self.p.testing.tests_tick, self.p.deploys.queue_tick, self.p.assistant.deps_tick) else 1), daemon=True).start()

    # ------------------------------------------------------------------ modo econômico
    _last_activity = 0.0

    def touch(self) -> None:
        """Chamado a cada requisição autenticada: marca que há alguém usando o painel agora."""
        self._last_activity = time.time()

    def eco_factor(self) -> int:
        """1 com o painel em uso (ou com alerta aberto); N vezes mais espaçado quando está ocioso. PANEL_ECO_IDLE_FACTOR=1 desliga."""
        n = int(getattr(self.cfg, "eco_idle_factor", 1) or 1)
        if n <= 1 or time.time() - self._last_activity < 300:
            return 1
        try:
            if self.db.one("SELECT 1 FROM alerts WHERE resolved_at IS NULL AND severity='critical' LIMIT 1"):
                return 1
        except Exception:  # noqa: BLE001
            pass
        return n

    _ticking: Any = frozenset()        # rotinas trabalhando agora

    def idle(self) -> bool:
        """Nada em andamento que uma parada interromperia, nem mesmo uma publicação à espera de aprovação."""
        return not (self.p._running or self.p._restarting or any(t.is_alive() for t in self.p.threads) or self.p.testing._test_stops or self._ticking or self.p.ansible._ans_lock.locked() or (self.p.monitoring._mon_update or {}).get("running"))

    def wait_idle(self, timeout=60, paused_ok=False) -> bool:
        """Espera os pipelines terminarem; com `paused_ok`, os pausados à espera de aprovação não seguram a espera."""
        end = time.time() + timeout
        while time.time() < end:
            if not (self.p.deploys.busy_apps() if paused_ok else self.p._running):
                return True
            time.sleep(0.05)
        return False
