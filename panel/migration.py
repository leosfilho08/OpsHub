"""Ambiente de migração para a AWS (SIMULADO): inventaria os serviços da plataforma, gera um plano por etapas, executa contra o simulador
embutido (ou outro emulador local, como o Floci), verifica item a item, ensaia a virada (cutover.py) e permite reverter.
Nunca altera os dados do painel nem fala com a AWS real."""
import hashlib
import json
import os
import re
import secrets as _secrets
import shutil
import socket
import threading
import time
import urllib.parse
from typing import Any

from . import aws as awsmod, legacy
from .db import ident
from .aws import Aws, AwsError, Unsupported
from .cutover import CutoverMixin
from .errors import whole
from .secretvault import is_ref
from .simulated_aws import SimulatedAws
from .words import count

BUILTIN = "embutido"          # o simulador que vem dentro do painel
PREFIX_RX = re.compile(r"^[a-z][a-z0-9-]{1,20}$")
REGION_RX = re.compile(r"^[a-z]{2}-[a-z]+-\d$")
SECRET_KEY_RX = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|PRIVATE|API_?KEY|CREDENTIAL|_KEY$|DATABASE_URL|REDIS_URL|_URL$|DSN)", re.I)
FARGATE = [(256, 512, 2048), (512, 1024, 4096), (1024, 2048, 8192), (2048, 4096, 16384), (4096, 8192, 30720)]
AREAS = ["logs", "backups", "segredos", "config", "imagens", "bancos", "computacao", "dns"]
AREA_LABEL = {"logs": "Logs → CloudWatch Logs", "backups": "Backups → S3", "segredos": "Segredos → Secrets Manager", "config": "Configuração → Parameter Store",
              "imagens": "Imagens → ECR", "bancos": "Bancos → RDS", "computacao": "Aplicações → ECS Fargate", "dns": "Domínios → Route 53", "manual": "Itens manuais"}
MAPPING = [
    ("Aplicações (web e worker)", "ECS Fargate (cluster, task definition, service)", "auto"), ("Cron jobs", "EventBridge Scheduler + ECS RunTask", "manual"),
    ("Imagens dos containers", "ECR (repositório por aplicação, tags imutáveis, scan ao enviar)", "auto"), ("Bancos PostgreSQL e MySQL", "RDS (cifrado, backup de 7 dias)", "auto"),
    ("Banco Redis", "ElastiCache for Redis", "manual"), ("Variáveis secretas e credenciais", "Secrets Manager", "auto"), ("Variáveis não secretas", "SSM Parameter Store", "auto"),
    ("Backups (bancos, volumes, painel)", "S3 com verificação SHA-256", "auto"), ("Logs das aplicações", "CloudWatch Logs (retenção de 30 dias)", "auto"),
    ("Domínios e DNS", "Route 53 (zona e registro CNAME para o balanceador)", "auto"), ("Rede, balanceador e HTTPS", "VPC + ALB + ACM (já descritos em infra/tofu)", "manual"),
    ("Monitoramento e alertas", "CloudWatch Alarms + SNS", "manual"), ("Pipelines (CI/CD)", "GitHub Actions ou CodeBuild publicando no ECR", "manual"), ("O próprio painel", "ECS Fargate com EFS (SQLite) ou EC2 pequeno", "manual")]


def _safe(s) -> str:
    return re.sub(r"[^a-z0-9-]", "-", s.lower()).strip("-")[:40]


def _sha_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def _apex(domain) -> str:
    parts = domain.lower().strip(".").split(".")
    n = 3 if len(parts) >= 3 and parts[-1] == "br" and parts[-2] in ("com", "org", "net", "edu", "gov") else 2
    return ".".join(parts[-n:])


def _fargate(cpus, mem_mb) -> tuple[Any, Any]:
    want = max(256, int(float(cpus) * 1024))
    for units, lo, hi in FARGATE:
        if units >= want:
            m = max(lo, min(int(mem_mb), hi))
            return units, m
    u, lo, hi = FARGATE[-1]
    return u, min(max(lo, int(mem_mb)), hi)


class MigrationMixin(CutoverMixin):
    def _migration_init(self) -> None:
        self._mig_threads = {}
        self._mig_lock = threading.Lock()
        self._aws_sim = None
        shutil.rmtree(self.cfg.data_dir / "aws-sim", ignore_errors=True)
        # o simulador vive junto com o painel: depois de reiniciar ele está vazio, e o registro não pode dizer o contrário
        stale = self.db.q("SELECT id FROM migration_runs WHERE endpoint=? AND status NOT IN ('planejado','revertido')", (BUILTIN,))
        for r in stale:
            self.db.x("UPDATE migration_steps SET status='pendente', detail='', undo='{}', verify='', verify_detail='' WHERE run_id=? AND status<>'manual'", (r["id"],))
            self.db.x("UPDATE migration_runs SET status='planejado', cutover='', summary='o painel foi reiniciado e a simulação recomeça do plano: execute de novo' WHERE id=?", (r["id"],))

    def _aws_builtin(self):
        """Liga o simulador na primeira vez que alguém usa; parado, ele não consome nada."""
        with self._mig_lock:
            if not self._aws_sim:
                store = self.cfg.data_dir / "aws-sim"
                store.mkdir(mode=0o700, exist_ok=True)
                self._aws_sim = SimulatedAws(secret=_secrets.token_urlsafe(24), store=store).start()      # chave sorteada: outro programa da máquina não lê o que está lá
            return self._aws_sim

    # ------------------------------------------------------------------ configuração
    def migration_settings(self) -> dict[str, Any]:
        g = self.db.setting
        end = g("migration_endpoint") or os.environ.get("PANEL_AWS_ENDPOINT") or BUILTIN
        return {"endpoint": end, "builtin": end == BUILTIN, "region": g("migration_region") or "sa-east-1", "prefix": g("migration_prefix") or legacy.NAME}

    def migration_settings_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        if "endpoint" in d:
            end = str(d["endpoint"] or "").strip().rstrip("/") or BUILTIN
            if end != BUILTIN:
                try:
                    awsmod.check_endpoint(end)      # recusa a AWS real e hosts públicos
                except AwsError as e:
                    raise self.Error(str(e)) from None
            self.db.set_setting("migration_endpoint", end)
        if "region" in d:
            if not REGION_RX.match(str(d["region"])):
                raise self.Error("região inválida (ex.: sa-east-1)")
            self.db.set_setting("migration_region", str(d["region"]))
        if "prefix" in d:
            if not PREFIX_RX.match(str(d["prefix"])):
                raise self.Error("prefixo: 2 a 21 caracteres, minúsculas, números e hífen, começando por letra")
            self.db.set_setting("migration_prefix", str(d["prefix"]))
        self.db.audit(actor["username"], "migracao.config", ",".join(sorted(d)))
        return self.migration_settings()

    def _aws_forget_old_default(self) -> None:
        """Até a versão anterior era preciso ligar um emulador na porta 4566. Quem ficou com esse endereço salvo e não tem nada nele passa para o simulador do painel."""
        s = self.migration_settings()
        u = urllib.parse.urlparse(s["endpoint"])
        if s["builtin"] or u.port != 4566 or u.hostname not in ("localhost", "127.0.0.1"):
            return
        try:
            socket.create_connection((u.hostname, u.port), 2).close()
        except OSError:
            self.db.set_setting("migration_endpoint", BUILTIN)
            self.db.audit("sistema", "migracao.config", "endpoint", f"nada responde em {s['endpoint']}: passou a usar o simulador do painel")

    def _aws(self):
        s = self.migration_settings()
        if s["builtin"]:
            sim = self._aws_builtin()
            return Aws(sim.endpoint, s["region"], sim.access, sim.secret)
        try:
            return Aws(s["endpoint"], s["region"])
        except AwsError as e:
            raise self.Error(str(e)) from None

    def migration_probe(self, actor=None) -> dict[str, Any]:
        """Conecta ao emulador e descobre quais serviços ele realmente implementa (a lista varia entre Floci, LocalStack etc.)."""
        self._aws_forget_old_default()
        s = self.migration_settings()
        out = {"endpoint": s["endpoint"], "region": s["region"], "connected": False, "services": {}, "error": ""}
        try:
            a = self._aws()
            a.ping()
        except (AwsError, self.Error) as e:
            out["error"] = str(e)
            return out
        out["connected"] = True
        tests = {
            "s3": lambda: a.s3_list("opsteira-probe-inexistente"),
            "secretsmanager": lambda: a.secret_get("opsteira-probe/inexistente"),
            "ssm": lambda: a.param_get("/opsteira-probe/inexistente"),
            "logs": lambda: a.log_groups("/opsteira-probe"),
            "ecr": lambda: a.ecr_exists("opsteira-probe-inexistente"),
            "ecs": lambda: a.ecs("DescribeServices", {"cluster": "opsteira-probe", "services": ["x"]}),
            "rds": lambda: a.rds_describe("opsteira-probe-inexistente"),
            "route53": lambda: a.r53_records("ZPROBEINEXISTENTE"),
        }
        for svc, fn in tests.items():
            try:
                fn()
                out["services"][svc] = "ok"
            except Unsupported:
                out["services"][svc] = "nao_suportado"
            except AwsError as e:       # erro de negócio (não encontrado) = o serviço respondeu
                out["services"][svc] = "ok" if e.code or e.status in (400, 404) else "erro"
        return out

    # ------------------------------------------------------------------ inventário
    def _is_secret(self, key, src) -> bool:
        s = src.get(key)
        return bool(s["secret"]) if s else bool(SECRET_KEY_RX.search(key))

    def _app_env_split(self, app_id) -> tuple[dict[Any, Any], dict[Any, Any]]:
        env, src = self.p.apps.effective_env(app_id), self.p.apps.env_sources(app_id)
        sec = {k: v for k, v in env.items() if is_ref(v) or self._is_secret(k, src)}
        return sec, {k: v for k, v in env.items() if k not in sec}

    def migration_inventory(self, actor=None) -> dict[str, Any]:
        apps = [a for a in self.db.q("SELECT * FROM apps WHERE preview_of IS NULL ORDER BY name")]
        dbs = self.db.q("SELECT * FROM databases ORDER BY name")
        bks = [b for b in self.db.q("SELECT * FROM backups WHERE status='ok' ORDER BY id DESC")]
        items = []
        for a in apps:
            sec, plain = self._app_env_split(a["id"])
            items.append({"type": "app", "name": a["name"], "slug": a["slug"], "kind": a["kind"], "replicas": a["replicas"], "domain": a["domain"], "secrets": len(sec), "variables": len(plain), "schedule": a["schedule"] or ""})
        return {"apps": items, "databases": [{"name": d["name"], "engine": d["engine"]} for d in dbs], "backups": len(bks), "domains": len({a["domain"] for a in apps if a["domain"]}),
                "mapping": [{"service": s, "aws": t, "mode": m} for s, t, m in MAPPING]}

    # ------------------------------------------------------------------ plano
    def migration_plan(self, actor, d=None) -> dict[str, Any]:
        self.require(actor, "admin")
        d = d or {}
        cfg = self.migration_settings()
        areas = [x for x in (d.get("areas") or AREAS) if x in AREAS]
        keep = max(1, min(whole(d.get("backups_keep", 3), "backups guardados", "backups_keep"), 20))
        max_mb = max(1, min(whole(d.get("max_backup_mb", 200), "tamanho máximo do backup", "max_backup_mb"), 2000))
        name = str(d.get("name") or f"Migração {time.strftime('%d/%m/%Y %H:%M')}")[:80]
        steps = self._build_steps(cfg["prefix"], cfg["region"], areas, keep, max_mb)
        rid = self.db.x("INSERT INTO migration_runs(name,status,created_by,created_at,endpoint,region,prefix,options) VALUES(?,?,?,?,?,?,?,?)",
                        (name, "planejado", actor["username"], time.time(), cfg["endpoint"], cfg["region"], cfg["prefix"], json.dumps({"areas": areas, "backups_keep": keep, "max_backup_mb": max_mb})))
        for i, s in enumerate(steps):
            self.db.x("INSERT INTO migration_steps(run_id,ord,area,service,title,ref,status,detail,params) VALUES(?,?,?,?,?,?,?,?,?)",
                      (rid, i, s["area"], s["service"], s["title"], s["ref"], s.get("status", "pendente"), s.get("detail", ""), json.dumps(s["params"])))
        self.db.audit(actor["username"], "migracao.plano", name, f"{len(steps)} etapas")
        return self.migration_view(rid)

    def _build_steps(self, prefix, region, areas, keep, max_mb) -> list[Any]:
        apps = self.db.q("SELECT * FROM apps WHERE preview_of IS NULL ORDER BY name")
        dbs = self.db.q("SELECT * FROM databases ORDER BY name")
        S = []

        def add(area, service, title, ref, **params) -> None:
            S.append({"area": area, "service": service, "title": title, "ref": ref, "params": params})
        if "logs" in areas:
            for a in apps:
                add("logs", "logs", f"Grupo de logs de {a['name']}", f"logs:{a['slug']}", kind="log", group=f"/{prefix}/{a['slug']}")
            for x in dbs:
                add("logs", "logs", f"Grupo de logs do banco {x['name']}", f"logs:db:{x['name']}", kind="log", group=f"/{prefix}/db/{_safe(x['name'])}")
        if "backups" in areas:
            bucket = f"{prefix}-backups"
            add("backups", "s3", f"Bucket {bucket}", "s3:bucket", kind="bucket", bucket=bucket)
            seen = {}
            for b in self.db.q("SELECT * FROM backups WHERE status='ok' ORDER BY id DESC"):
                k = (b["kind"], b["ref_id"])
                seen[k] = seen.get(k, 0) + 1
                if seen[k] <= keep:
                    add("backups", "s3", f"Backup {b['ref_name']} ({b['kind']}) — {b['file']}", f"s3:backup:{b['id']}", kind="backup", bucket=bucket, backup_id=b["id"], max_mb=max_mb)
        if "segredos" in areas:
            for a in apps:
                sec, _ = self._app_env_split(a["id"])
                if sec:
                    add("segredos", "secretsmanager", f"Segredos de {a['name']} ({len(sec)} variáveis)", f"secret:app:{a['slug']}", kind="secret_app", app_id=a["id"], name=f"{prefix}/apps/{a['slug']}/env")
            for x in dbs:
                add("segredos", "secretsmanager", f"Credenciais do banco {x['name']}", f"secret:db:{x['name']}", kind="secret_db", db_id=x["id"], name=f"{prefix}/databases/{_safe(x['name'])}/credentials")
        if "config" in areas:
            for a in apps:
                _, plain = self._app_env_split(a["id"])
                if plain:
                    add("config", "ssm", f"Configuração de {a['name']} ({len(plain)} parâmetros)", f"ssm:app:{a['slug']}", kind="ssm_app", app_id=a["id"], base=f"/{prefix}/apps/{a['slug']}")
        if "imagens" in areas:
            for a in apps:
                add("imagens", "ecr", f"Repositório de imagens de {a['name']}", f"ecr:{a['slug']}", kind="ecr", repo=f"{prefix}/{a['slug']}", app_id=a["id"])
        if "bancos" in areas:
            for x in dbs:
                if x["engine"] in ("postgres", "mysql", "mariadb"):
                    add("bancos", "rds", f"Instância RDS para {x['name']} ({x['engine']})", f"rds:{x['name']}", kind="rds", db_id=x["id"], ident=f"{prefix}-{_safe(x['name'])}", engine=x["engine"], secret=f"{prefix}/databases/{_safe(x['name'])}/rds-master")
                elif x["engine"] == "mongo":
                    S.append({"area": "bancos", "service": "manual", "title": f"MongoDB {x['name']} → DocumentDB", "ref": f"manual:mongo:{x['name']}", "status": "manual",
                              "detail": "Crie um cluster DocumentDB (ou MongoDB Atlas) na mesma VPC e carregue o último backup com mongorestore. O custo não entra na estimativa.", "params": {"kind": "manual"}})
                else:
                    S.append({"area": "bancos", "service": "manual", "title": f"Redis {x['name']} → ElastiCache", "ref": f"manual:redis:{x['name']}", "status": "manual",
                              "detail": "Crie um cluster ElastiCache for Redis na mesma VPC, exporte o RDB (BGSAVE) e restaure. O emulador não cobre ElastiCache.", "params": {"kind": "manual"}})
        if "computacao" in areas:
            add("computacao", "ecs", f"Cluster ECS {prefix}", "ecs:cluster", kind="ecs_cluster", cluster=prefix)
            for a in apps:
                if a["kind"] == "cron":
                    S.append({"area": "computacao", "service": "manual", "title": f"Cron {a['name']} → EventBridge Scheduler", "ref": f"manual:cron:{a['slug']}", "status": "manual",
                              "detail": f"Agenda '{a['schedule']}': crie uma regra do EventBridge Scheduler que dispare ecs:RunTask com a mesma task definition.", "params": {"kind": "manual"}})
                else:
                    add("computacao", "ecs", f"Serviço {a['name']} ({count(a['replicas'], 'réplica', 'réplicas')}, {a['kind']})", f"ecs:app:{a['slug']}", kind="ecs_app", app_id=a["id"], cluster=prefix, family=f"{prefix}-{a['slug']}")
                    side = [s["name"] for s in json.loads(a["compose_services"] or "[]") if not s["main"]]
                    if side:
                        S.append({"area": "computacao", "service": "manual", "title": f"Outros serviços do Compose de {a['name']}: {', '.join(side)}", "ref": f"manual:compose:{a['slug']}", "status": "manual",
                                  "detail": "Bancos viram RDS ou ElastiCache; os demais viram containers da mesma task definition ou serviços ECS próprios, com Service Connect para se acharem pelo nome.", "params": {"kind": "manual"}})
        if "dns" in areas:
            zones = {}
            for a in apps:
                if a["domain"]:
                    zones.setdefault(_apex(a["domain"]), []).append(a["domain"])
            for apex, doms in sorted(zones.items()):
                add("dns", "route53", f"Zona {apex}", f"r53:zone:{apex}", kind="zone", apex=apex)
                for dom in sorted(set(doms)):
                    add("dns", "route53", f"Registro {dom} → balanceador", f"r53:rec:{dom}", kind="record", apex=apex, domain=dom, target=f"{prefix}-alb.{region}.elb.amazonaws.com")
        man = [("Rede, balanceador e HTTPS", "Use o workspace de infraestrutura (infra/tofu): VPC, sub-redes, ALB e certificado ACM. O DNS acima aponta para o balanceador dele."),
               ("Monitoramento e alertas", "Recrie os limites de CPU, memória, 5xx e saúde como CloudWatch Alarms com tópico SNS (e-mail/Slack/Teams)."),
               ("Pipelines (CI/CD)", "Publique as imagens no ECR por GitHub Actions/CodeBuild e atualize o serviço ECS (force-new-deployment)."),
               ("Imagens: envio ao ECR", "Para cada aplicação: docker tag tb/<slug>:<id>-<sha> <uri>:<tag> && docker push <uri>:<tag> (após aws ecr get-login-password)."),
               ("Dados dos bancos", "Restaure o dump enviado ao S3 em cada instância RDS (pg_restore / mysql < dump) e só então aponte as aplicações para ela."),
               ("Virada (cutover)", "Congele escritas, faça backup final, restaure, troque o DNS (TTL baixo) e mantenha o ambiente antigo por 7 dias para rollback.")]
        for t, det in man:
            S.append({"area": "manual", "service": "manual", "title": t, "ref": "manual:" + _safe(t), "status": "manual", "detail": det, "params": {"kind": "manual"}})
        return S

    # ------------------------------------------------------------------ consulta
    def migration_runs(self, actor=None) -> list[Any]:
        rows = self.db.q("SELECT id,name,status,created_by,created_at,started_at,finished_at,summary,cutover<>'' AS cutover FROM migration_runs ORDER BY id DESC LIMIT 30")
        return rows

    def migration_view(self, rid) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
        if not r:
            raise self.Error("migração não encontrada", 404)
        steps = self.db.q("SELECT id,ord,area,service,title,ref,status,detail,started,finished,verify,verify_detail FROM migration_steps WHERE run_id=? ORDER BY ord", (rid,))
        counts = {}
        for s in steps:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        r["options"] = json.loads(r["options"] or "{}")
        r["cutover"] = json.loads(r["cutover"] or "null")
        return {**r, "steps": steps, "counts": counts, "area_labels": AREA_LABEL, "busy": rid in self._mig_threads and self._mig_threads[rid].is_alive()}

    # ------------------------------------------------------------------ execução
    def _set_step(self, sid, **kw) -> None:
        cols = ",".join(f"{ident(k)}=?" for k in kw)
        self.db.x(f"UPDATE migration_steps SET {cols} WHERE id=?", (*kw.values(), sid))

    def migration_execute(self, actor, rid, dry_run=False) -> dict[str, Any]:
        self.require(actor, "admin")
        run = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
        if not run:
            raise self.Error("migração não encontrada", 404)
        if run["status"] in ("planejado", "falhou", "ensaio_ok"):
            self._aws_forget_old_default()
        a = self._aws()
        with self._mig_lock:
            if any(t.is_alive() for t in self._mig_threads.values()):
                raise self.Error("já existe uma migração em andamento", 409)
            if run["status"] not in ("planejado", "falhou", "ensaio_ok", "concluido_com_ressalvas") and not dry_run:
                raise self.Error(f"esta migração está '{run['status']}'; gere um novo plano")
            try:
                a.ping()
            except AwsError as e:
                raise self.Error(f"o simulador não respondeu: {e}", 502) from None
            self.db.x("UPDATE migration_runs SET status=?, started_at=?, finished_at=NULL, cutover='', endpoint=? WHERE id=?",
                      ("executando" if not dry_run else "ensaio", time.time(), self.migration_settings()["endpoint"], rid))
            self.db.audit(actor["username"], "migracao.ensaio" if dry_run else "migracao.executou", run["name"])
            t = threading.Thread(target=self._mig_worker, args=(rid, actor["username"], dry_run), daemon=True)
            self._mig_threads[rid] = t
            t.start()
        return self.migration_view(rid)

    def migration_wait(self, rid, timeout=60) -> bool:
        t = self._mig_threads.get(rid)
        if t:
            t.join(timeout)
        return not (t and t.is_alive())

    def _mig_worker(self, rid, user, dry) -> None:
        try:
            a = self._aws()
            run = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
            steps = self.db.q("SELECT * FROM migration_steps WHERE run_id=? ORDER BY ord", (rid,))
            failed_refs = set()
            for s in steps:
                if s["status"] == "manual":
                    continue
                p = json.loads(s["params"] or "{}")
                self._set_step(s["id"], status="executando", started=time.time(), detail="", verify="", verify_detail="")
                if dry:
                    self._set_step(s["id"], status="pendente", detail="ensaio: seria executado", finished=time.time())
                    continue
                if p.get("kind") in ("ecs_app",) and "ecs:cluster" in failed_refs:
                    self._set_step(s["id"], status="pulado", detail="o cluster ECS não foi criado", finished=time.time())
                    continue
                if p.get("kind") in ("backup",) and "s3:bucket" in failed_refs:
                    self._set_step(s["id"], status="pulado", detail="o bucket não foi criado", finished=time.time())
                    continue
                if p.get("kind") == "record" and f"r53:zone:{p['apex']}" in failed_refs:
                    self._set_step(s["id"], status="pulado", detail="a zona DNS não foi criada", finished=time.time())
                    continue
                try:
                    detail, undo, st = self._do_step(a, run, p)
                    self._set_step(s["id"], status=st, detail=detail, undo=json.dumps(undo), finished=time.time())
                except Unsupported as e:
                    failed_refs.add(s["ref"])
                    self._set_step(s["id"], status="nao_suportado", detail=str(e), finished=time.time())
                except (AwsError, OSError, KeyError, ValueError) as e:
                    failed_refs.add(s["ref"])
                    self._set_step(s["id"], status="erro", detail=str(e)[:300], finished=time.time())
            rows = self.db.q("SELECT status FROM migration_steps WHERE run_id=?", (rid,))
            c = {}
            for r in rows:
                c[r["status"]] = c.get(r["status"], 0) + 1
            if dry:
                status = "ensaio_ok"
            elif c.get("erro"):
                status = "falhou"
            elif c.get("nao_suportado") or c.get("pulado"):
                status = "concluido_com_ressalvas"
            else:
                status = "concluido"
            summary = ", ".join(f"{v} {k}" for k, v in sorted(c.items()))
            self.db.x("UPDATE migration_runs SET status=?, finished_at=?, summary=? WHERE id=?", (status, time.time(), summary, rid))
            self.db.audit(user, "migracao.terminou", run["name"], f"{status}: {summary}")
        except Exception as e:  # noqa: BLE001
            self.db.x("UPDATE migration_runs SET status='falhou', finished_at=?, summary=? WHERE id=?", (time.time(), f"erro inesperado: {e}"[:200], rid))

    def _do_step(self, a, run, p):
        k, prefix = p["kind"], run["prefix"]
        if k == "log":
            a.log_group(p["group"], 30)
            return "retenção de 30 dias", {"log": p["group"]}, "ok"
        if k == "bucket":
            a.s3_create_bucket(p["bucket"])
            return "criado (acesso público bloqueado no ambiente real: use o aws_s3_bucket_public_access_block do infra/tofu)", {"bucket": p["bucket"]}, "ok"
        if k == "backup":
            b = self.db.one("SELECT * FROM backups WHERE id=?", (p["backup_id"],))
            f = self.cfg.backups_dir / b["file"]
            if not f.is_file():
                return "o arquivo do backup não existe mais no painel", {}, "pulado"
            if f.stat().st_size > p["max_mb"] * 1024 * 1024:
                return f"maior que {p['max_mb']} MB: use 'aws s3 cp' (multipart) fora do painel", {}, "pulado"
            sha = _sha_file(f)
            key = f"{b['kind']}/{_safe(b['ref_name'])}/{b['file']}"
            a.s3_put(p["bucket"], key, f.read_bytes(), {"sha256": sha, "origem": "opsteira"})
            return f"{key} · {f.stat().st_size} bytes · sha256 {sha[:12]}…", {"bucket": p["bucket"], "key": key}, "ok"
        if k == "secret_app":
            sec, _ = self._app_env_split(p["app_id"])
            values = self.p.vaults.runtime_env(p["app_id"])         # o que está num cofre externo vai com o valor de verdade
            sec = {k: values[k] for k in sec}
            a.secret_put(p["name"], json.dumps(sec, sort_keys=True), {"origem": "opsteira"})
            return f"{len(sec)} variáveis ({', '.join(sorted(sec)[:6])}{'…' if len(sec) > 6 else ''})", {"secret": p["name"]}, "ok"
        if k == "secret_db":
            d = self.db.one("SELECT * FROM databases WHERE id=?", (p["db_id"],))
            a.secret_put(p["name"], json.dumps({"engine": d["engine"], "user": d["db_user"], "password": d["db_password"], "database": d["db_name"]}, sort_keys=True), {"origem": "opsteira"})
            return "usuário, senha e nome do banco", {"secret": p["name"]}, "ok"
        if k == "ssm_app":
            _, plain = self._app_env_split(p["app_id"])
            for key, v in plain.items():
                a.param_put(f"{p['base']}/{key}", str(v))
            return f"{len(plain)} parâmetros em {p['base']}/", {"params": [f"{p['base']}/{x}" for x in plain]}, "ok"
        if k == "ecr":
            uri = a.ecr_create(p["repo"])
            return uri, {"repo": p["repo"]}, "ok"
        if k == "rds":
            try:                                   # já existe (execução anterior)? adota, sem trocar a senha mestra nem entrar no rollback
                a.rds_describe(p["ident"])
                return f"instância {p['ident']} já existia: adotada sem alterações (a senha mestra continua a de {p['secret']})", {}, "ok"
            except AwsError as e:
                if e.code not in ("DBInstanceNotFound", "DBInstanceNotFoundFault"):
                    raise
            pw = _secrets.token_urlsafe(24)
            a.secret_put(p["secret"], json.dumps({"username": "tbadmin", "password": pw, "engine": p["engine"]}), {"origem": "opsteira"})
            a.rds_create(p["ident"], p["engine"], "tbadmin", pw)
            return f"instância {p['ident']} criada (cifrada, backup 7 dias); a senha mestra nova está em {p['secret']}. Falta restaurar os dados do dump", {"rds": p["ident"], "secret": p["secret"]}, "ok"
        if k == "ecs_cluster":
            a.ecs("CreateCluster", {"clusterName": p["cluster"]})
            return "cluster Fargate", {"cluster": p["cluster"]}, "ok"
        if k == "ecs_app":
            ap = self.db.one("SELECT * FROM apps WHERE id=?", (p["app_id"],))
            sec, plain = self._app_env_split(ap["id"])
            dep = self.db.one("SELECT image FROM deployments WHERE id=?", (ap["current_deployment_id"],)) if ap["current_deployment_id"] else None
            tag = (dep["image"].split(":", 1)[-1] if dep and dep["image"] else "sem-deploy")
            uri = f"000000000000.dkr.ecr.{run['region']}.amazonaws.com/{prefix}/{ap['slug']}"
            cpu, mem = _fargate(float(ap["cpus"] or 1), int(re.sub(r"\D", "", ap["memory"] or "512") or 512))
            arn = f"arn:aws:secretsmanager:{run['region']}:000000000000:secret:{prefix}/apps/{ap['slug']}/env"
            cd = {"name": ap["slug"], "image": f"{uri}:{tag}", "essential": True, "environment": [{"name": k2, "value": str(v)} for k2, v in sorted(plain.items())],
                  "secrets": [{"name": k2, "valueFrom": f"{arn}:{k2}::"} for k2 in sorted(sec)],
                  "logConfiguration": {"logDriver": "awslogs", "options": {"awslogs-group": f"/{prefix}/{ap['slug']}", "awslogs-region": run["region"], "awslogs-stream-prefix": "ecs"}}}
            if ap["kind"] in ("web", "compose"):
                cd["portMappings"] = [{"containerPort": ap["container_port"], "protocol": "tcp"}]
            td = a.ecs("RegisterTaskDefinition", {"family": p["family"], "networkMode": "awsvpc", "requiresCompatibilities": ["FARGATE"], "cpu": str(cpu), "memory": str(mem),
                                                  "executionRoleArn": f"arn:aws:iam::000000000000:role/{prefix}-task-exec", "containerDefinitions": [cd]})
            tdarn = td["taskDefinition"]["taskDefinitionArn"]
            a.ecs("CreateService", {"cluster": p["cluster"], "serviceName": ap["slug"], "taskDefinition": tdarn, "desiredCount": ap["replicas"], "launchType": "FARGATE",
                                    "networkConfiguration": {"awsvpcConfiguration": {"subnets": ["subnet-0a0a0a0a0a0a0a0a0"], "assignPublicIp": "DISABLED"}}})      # a sub-rede de verdade vem do infra/tofu
            note = "" if (cpu, mem) == (int(float(ap["cpus"] or 1) * 1024), int(re.sub(r"\D", "", ap["memory"] or "512") or 512)) else f" (ajustado ao Fargate: {cpu / 1024:g} vCPU / {mem} MB)"
            return f"{count(ap['replicas'], 'tarefa', 'tarefas')}, imagem {uri.split('/', 1)[1]}:{tag}{note}", {"cluster": p["cluster"], "service": ap["slug"], "taskdef": tdarn}, "ok"
        if k == "zone":
            z = a.r53_zone(p["apex"], f"tb-{rid_safe(run['id'])}-{p['apex']}")
            return f"zona {z}", {"zone": z}, "ok"
        if k == "record":
            zrow = self.db.one("SELECT undo FROM migration_steps WHERE run_id=? AND ref=?", (run["id"], f"r53:zone:{p['apex']}"))
            zone = json.loads(zrow["undo"] or "{}").get("zone")
            a.r53_record(zone, p["domain"], p["target"])
            return f"CNAME → {p['target']} (aponta para o balanceador; TTL 300 s)", {"zone": zone, "domain": p["domain"], "target": p["target"]}, "ok"
        raise ValueError(f"tipo de etapa desconhecido: {k}")

    # ------------------------------------------------------------------ verificação
    def migration_verify(self, actor, rid) -> dict[str, Any]:
        self.require(actor, "admin")
        run = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
        if not run:
            raise self.Error("migração não encontrada", 404)
        a = self._aws()
        res = {"ok": 0, "divergente": 0, "ausente": 0}
        for s in self.db.q("SELECT * FROM migration_steps WHERE run_id=? AND status='ok' ORDER BY ord", (rid,)):
            p = json.loads(s["params"] or "{}")
            try:
                st, det = self._verify_step(a, run, p, json.loads(s["undo"] or "{}"))
            except Unsupported as e:
                st, det = "ausente", str(e)
            except AwsError as e:
                st, det = ("ausente" if e.code or e.status in (400, 404) else "divergente"), f"não encontrado no destino: {e}"[:200]
            res[st] += 1
            self._set_step(s["id"], verify=st, verify_detail=det)
        summary = f"verificação: {res['ok']} ok, {count(res['divergente'], 'divergente', 'divergentes')}, {count(res['ausente'], 'ausente', 'ausentes')}"
        self.db.x("UPDATE migration_runs SET summary=? WHERE id=?", (((run["summary"] or "").split(" | ")[0]) + " | " + summary, rid))
        self.db.audit(actor["username"], "migracao.verificou", run["name"], summary)
        return self.migration_view(rid)

    def _verify_step(self, a, run, p, undo) -> tuple[str, str]:
        k = p["kind"]
        if k == "log":
            return ("ok", "grupo existe") if p["group"] in a.log_groups(p["group"]) else ("ausente", "grupo não encontrado")
        if k == "bucket":
            a.s3_list(p["bucket"])
            return "ok", "bucket existe"
        if k == "backup":
            data, h = a.s3_get(undo["bucket"], undo["key"])
            sha = hashlib.sha256(data).hexdigest()
            b = self.db.one("SELECT file FROM backups WHERE id=?", (p["backup_id"],))
            local = _sha_file(self.cfg.backups_dir / b["file"]) if b and (self.cfg.backups_dir / b["file"]).is_file() else None
            if sha != h.get("x-amz-meta-sha256"):
                return "divergente", "o conteúdo no S3 não bate com o hash registrado"
            return ("ok", f"sha256 {sha[:12]}… confere") if local in (None, sha) else ("divergente", "o arquivo mudou no painel desde o envio")
        if k == "secret_app":
            sec, _ = self._app_env_split(p["app_id"])
            values = self.p.vaults.runtime_env(p["app_id"])
            sec = {k: values[k] for k in sec}
            return ("ok", "valores idênticos aos do painel") if json.loads(a.secret_get(undo["secret"])) == sec else ("divergente", "os segredos diferem do painel (mudaram depois da migração?)")
        if k == "secret_db":
            d = self.db.one("SELECT * FROM databases WHERE id=?", (p["db_id"],))
            got = json.loads(a.secret_get(undo["secret"]))
            return ("ok", "credenciais idênticas") if got.get("password") == d["db_password"] and got.get("user") == d["db_user"] else ("divergente", "credenciais diferem do painel")
        if k == "ssm_app":
            _, plain = self._app_env_split(p["app_id"])
            bad = [x for x in plain if a.param_get(f"{p['base']}/{x}") != str(plain[x])]
            return ("ok", f"{len(plain)} parâmetros idênticos") if not bad else ("divergente", "diferem: " + ", ".join(bad[:5]))
        if k == "ecr":
            return ("ok", "repositório existe (tags imutáveis)") if a.ecr_exists(p["repo"]) else ("ausente", "repositório não encontrado")
        if k == "rds":
            d = a.rds_describe(p["ident"])
            return ("ok", f"{d['engine']} {d['status']}, cifrado={d['encrypted']}") if d["status"] == "available" and d["encrypted"] == "true" else ("divergente", f"estado {d['status']}, cifrado={d['encrypted']}")
        if k == "ecs_cluster":
            return "ok", "cluster criado"
        if k == "ecs_app":
            ap = self.db.one("SELECT replicas FROM apps WHERE id=?", (p["app_id"],))
            sv = a.ecs("DescribeServices", {"cluster": p["cluster"], "services": [undo["service"]]}).get("services", [])
            if not sv:
                return "ausente", "serviço não encontrado"
            return ("ok", count(sv[0]["desiredCount"], "tarefa desejada", "tarefas desejadas")) if sv[0]["desiredCount"] == ap["replicas"] else ("divergente", f"desejado {sv[0]['desiredCount']}, painel tem {ap['replicas']}")
        if k == "zone":
            a.r53_records(undo["zone"])
            return "ok", "zona existe"
        if k == "record":
            ok = any(n.rstrip(".") == p["domain"] and v == p["target"] for n, t, v in a.r53_records(undo["zone"]))
            return ("ok", "registro presente") if ok else ("ausente", "registro não encontrado")
        return "ok", ""

    # ------------------------------------------------------------------ reversão
    def migration_rollback(self, actor, rid) -> dict[str, Any]:
        self.require(actor, "admin")
        run = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
        if not run:
            raise self.Error("migração não encontrada", 404)
        if any(t.is_alive() for t in self._mig_threads.values()):
            raise self.Error("aguarde a execução terminar", 409)
        a = self._aws()
        errs = 0
        for s in self.db.q("SELECT * FROM migration_steps WHERE run_id=? AND status='ok' ORDER BY ord DESC", (rid,)):
            u = json.loads(s["undo"] or "{}")
            try:
                self._undo(a, u)
                self._set_step(s["id"], status="revertido", detail="removido do destino", verify="")
            except AwsError as e:
                if e.code or e.status in (400, 404):      # já não existe
                    self._set_step(s["id"], status="revertido", detail="já não existia")
                else:
                    errs += 1
                    self._set_step(s["id"], detail=f"falha ao reverter: {e}"[:250])
        self.db.x("UPDATE migration_runs SET status=?, finished_at=?, cutover='' WHERE id=?", ("falhou" if errs else "revertido", time.time(), rid))
        self.db.audit(actor["username"], "migracao.reverteu", run["name"], f"{errs} erro(s)")
        return self.migration_view(rid)

    @staticmethod
    def _undo(a, u) -> None:
        if "log" in u:
            a.log_group_delete(u["log"])
        elif "key" in u:
            a.s3_delete(u["bucket"], u["key"])
        elif "bucket" in u:
            a.s3_delete(u["bucket"])
        elif "service" in u:
            a.ecs("DeleteService", {"cluster": u["cluster"], "service": u["service"], "force": True})
            a.ecs("DeregisterTaskDefinition", {"taskDefinition": u["taskdef"]})
        elif "cluster" in u:
            a.ecs("DeleteCluster", {"cluster": u["cluster"]})
        elif "rds" in u:
            a.rds_delete(u["rds"])
            a.secret_delete(u["secret"])
        elif "secret" in u:
            a.secret_delete(u["secret"])
        elif "params" in u:
            for x in u["params"]:
                a.param_delete(x)
        elif "repo" in u:
            a.ecr_delete(u["repo"])
        elif "domain" in u:
            a.r53_record(u["zone"], u["domain"], u["target"], action="DELETE")
        elif "zone" in u:
            a.r53_zone_delete(u["zone"])

    # ------------------------------------------------------------------ relatório
    def migration_report(self, actor, rid) -> str:
        self.require(actor, "admin")
        v = self.migration_view(rid)
        L = [f"# Relatório de migração para a AWS (simulada): {v['name']}", "",
             f"- Estado: **{v['status']}** · Simulador: `{v['endpoint']}` · Região: `{v['region']}` · Prefixo: `{v['prefix']}`",
             f"- Resumo: {v['summary'] or '—'}", "", "> Ambiente de simulação: nada foi criado na AWS real e nenhum dado do painel foi alterado.", ""]
        for area in AREAS + ["manual"]:
            ss = [s for s in v["steps"] if s["area"] == area]
            if not ss:
                continue
            L += [f"## {AREA_LABEL[area]}", "", "| Etapa | Resultado | Verificação | Detalhe |", "|---|---|---|---|"]
            for s in ss:
                L.append(f"| {s['title']} | {s['status']} | {s['verify'] or '—'} | {(s['verify_detail'] or s['detail'] or '').replace('|', '/')} |")
            L.append("")
        L += self._cutover_report(v["cutover"])
        self.db.audit(actor["username"], "migracao.relatorio", v["name"])
        return "\n".join(L)

    def migration_delete(self, actor, rid) -> dict[str, Any]:
        self.require(actor, "admin")
        run = self.db.one("SELECT status FROM migration_runs WHERE id=?", (rid,))
        if not run:
            raise self.Error("migração não encontrada", 404)
        if run["status"] in ("executando", "ensaio"):
            raise self.Error("aguarde a execução terminar", 409)
        if run["status"] in ("concluido", "concluido_com_ressalvas", "falhou") and self.db.one("SELECT 1 FROM migration_steps WHERE run_id=? AND status='ok'", (rid,)):
            raise self.Error("há recursos criados no simulador: reverta antes de apagar o registro", 409)
        self.db.x("DELETE FROM migration_steps WHERE run_id=?", (rid,))
        self.db.x("DELETE FROM migration_runs WHERE id=?", (rid,))
        return {"ok": True}


def rid_safe(n) -> str:
    return f"{int(n):04d}"
