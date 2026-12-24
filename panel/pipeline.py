"""Pipeline de deploy em estágios (como o GitLab): fonte → teste → build → segurança → candidato → deploy → smoke."""
import json
import re
import time
import urllib.request

import shlex
import shutil

from . import devsecops as ds
from .db import ident
from . import diagnose, gitops, repoconfig, rollout, security, stackdetect

LOG_KEEP = 30000        # caracteres de log guardados por estágio (o final do log é o que importa)
ENV_SECONDS = 600       # idade máxima dos segredos lidos do cofre dentro de um deploy (uma aprovação pode demorar horas)
STAGES = ["source", "preflight", "scan", "test", "build", "security", "candidate", "deploy", "smoke"]
BASE_BEFORE, BASE_AFTER = ["source", "preflight", "scan", "test"], ["build", "security"]
CHECK_STAGES = ("source", "preflight", "scan", "test", "build", "security")     # o que roda numa validação sem deploy
STAGE_LABELS = {"source": "Código", "preflight": "Pré-verificação", "scan": "Análise do código", "test": "Testes", "build": "Build", "security": "Segurança",
                "ci": "CI (GitHub/GitLab)", "canary": "Canário", "bluegreen": "Blue-green", "approval": "Aprovação", "backup": "Backup", "release": "Release", "candidate": "Candidato", "deploy": "Deploy", "smoke": "Smoke test"}


def stage_names(require_approval, extra=(), backup=False, release=False, ci=False, strategy="rolling"):
    """Ordem: código, pré-verificação, análise do código, testes, estágios do repositório, build, segurança, [CI GitHub/GitLab], [aprovação], [backup], [release], candidato, deploy, smoke."""
    return ["source", "preflight", "scan", "test", *extra, "build", "security", *(["ci"] if ci else []), *(["approval"] if require_approval else []), *(["backup"] if backup else []),
            *(["release"] if release else []), "candidate", *([strategy] if strategy in ("canary", "bluegreen") else []), "deploy", "smoke"]


class StageFailed(Exception):
    pass


def http_get(port, path, timeout=3, host="127.0.0.1"):
    t0 = time.time()
    try:
        with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=timeout) as r:
            return r.status, r.read(4096).decode(errors="ignore"), (time.time() - t0) * 1000
    except urllib.error.HTTPError as e:
        return e.code, "", (time.time() - t0) * 1000
    except Exception:  # noqa: BLE001
        return 0, "", (time.time() - t0) * 1000


def wait_healthy(port, path, seconds, log, host="127.0.0.1"):
    end, last = time.time() + seconds, 0
    while time.time() < end:
        last, _, _ = http_get(port, path, host=host)
        if 200 <= last < 400:
            return True
        time.sleep(1)
    log(f"health check {path} não ficou saudável em {seconds}s (último status: {last or 'sem resposta'})")
    return False


class Run:
    def __init__(self, panel, dep_id):
        self.p, self.id = panel, dep_id
        self.db = panel.db
        self.dep = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        self.app = self.db.one("SELECT * FROM apps WHERE id=?", (self.dep["app_id"],))
        self.cfg, self.engine = panel.cfg, panel.engine
        self.slug = self.app["slug"]
        self.repo = self.cfg.repos_dir / self.slug
        self.prev = self.db.one("SELECT * FROM deployments WHERE id=?", (self.app["current_deployment_id"],)) if self.app["current_deployment_id"] else None
        self.sha7 = (self.dep["commit_sha"] or "")[:7]
        self.extra = json.loads(self.app["custom_stages"] or "[]")
        self.rollout_names = []   # containers temporários do canário/blue-green
        self.touched = []       # réplicas alteradas por este deploy (para restaurar em caso de falha)
        self.stale = []
        self.scan_result = {}
        self.image_id = None
        self._env = None
        self.policy = panel.effective_policy(self.app)

    # ------------------------------------------------------------ infraestrutura de estágio
    def _stage(self, name, fn):
        row = self.db.one("SELECT id FROM stages WHERE deployment_id=? AND name=?", (self.id, name))
        sid, buf = row["id"], []

        last = [0.0]

        def flush():
            self.db.x("UPDATE stages SET log=? WHERE id=?", ("\n".join(buf)[-LOG_KEEP:], sid))
            last[0] = time.time()

        def log(msg):
            buf.append(str(msg))
            if time.time() - last[0] > 0.4:        # não regrava o log inteiro a cada linha (builds barulhentos)
                flush()

        self.db.x("UPDATE stages SET status='running', started_at=? WHERE id=?", (time.time(), sid))
        status = "success"
        try:
            res = fn(log)
            if res in ("skipped", "warning"):
                status = res
        except StageFailed as e:
            log(f"✘ {e}")
            status = "failed"
        except Exception as e:  # noqa: BLE001
            log(f"✘ erro inesperado: {type(e).__name__}: {e}")
            status = "failed"
        flush()
        self.db.x("UPDATE stages SET status=?, finished_at=? WHERE id=?", (status, time.time(), sid))
        if status == "failed":
            raise StageFailed(name)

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

    def _skip(self, name, why):
        self._stage(name, lambda log: (log(why), "skipped")[1])

    def _finish(self, status, note=""):
        if self.dep["trigger"] == "check":      # validação sem deploy: status próprio, sem status no GitHub nem notificação
            status = "checked" if status in ("success", "checked") else "check_failed"
            self.db.x("UPDATE deployments SET status=?, finished_at=?, note=? WHERE id=?", (status, time.time(), note, self.id))
            return
        self.db.x("UPDATE deployments SET status=?, finished_at=?, note=? WHERE id=?", (status, time.time(), note, self.id))
        if self.dep["trigger"] not in ("scale",):
            self.p.github_report(self.app, self.id, "success" if status == "success" else "failure", note or ("publicado em produção" if status == "success" else "falhou"))
        trig = self.dep["trigger"]
        warn = [STAGE_LABELS.get(r["name"], r["name"]) for r in self.db.q("SELECT name FROM stages WHERE deployment_id=? AND status='warning' ORDER BY ord", (self.id,))]
        ev = "deploy.failed" if status == "failed" else ("rollback" if trig == "rollback" else ("deploy.attention" if warn else "deploy.success"))
        what = {"rollback": "Rollback", "scale": "Escala"}.get(trig, "Deploy")
        diag = getattr(self, "_diag", None)
        failed_stage = self.db.one("SELECT name FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (self.id,))
        extra = ""
        if diag and status == "failed":
            extra = f"\nCausa provável: {diag['cause']}\nSugestão: {diag['fix'][0]}"
        verb = "falhou" if status == "failed" else ("concluído com avisos" if warn else "concluído")
        body = f"commit {self.sha7 or '-'} · gatilho {trig}"
        if status == "failed" and failed_stage and "Falhou em" not in (note or ""):
            body += f"\nFalhou em: {STAGE_LABELS.get(failed_stage['name'], failed_stage['name'])}"
        if warn and status != "failed":
            body += "\nPrecisa de atenção: " + ", ".join(warn) + " (passou, mas com ressalvas; veja o log do estágio)"
        self.p.notifier.send(ev, f"{what} #{self.id} de {self.app['name']}: {verb}", body + (f"\n{note}" if note else "") + extra,
                             actions=self.p.notify_actions(self.app["id"], self.id, ev), link=f"#/apps/{self.app['id']}/pipelines/{self.id}", app_id=self.app["id"])

    def _plan(self, desired):
        """Reorganiza os estágios ainda não executados (o repositório pode acrescentar estágios depois do 'source')."""
        rows = {r["name"]: r for r in self.db.q("SELECT id,name,status FROM stages WHERE deployment_id=?", (self.id,))}
        if self.dep["trigger"] == "check":      # validação: só código, testes, estágios extras, build e segurança
            desired = [n for n in desired if n in CHECK_STAGES or n not in STAGE_LABELS]
        for i, name in enumerate(desired):
            if name in rows:
                self.db.x("UPDATE stages SET ord=? WHERE id=?", (i, rows[name]["id"]))
            else:
                self.db.x("INSERT INTO stages(deployment_id,ord,name) VALUES(?,?,?)", (self.id, i, name))
        for name, r in rows.items():
            if name not in desired and r["status"] == "pending":
                self.db.x("DELETE FROM stages WHERE id=?", (r["id"],))

    def _apply_repo_config(self, cfg, log):
        """terabits.toml sobrescreve a configuração cadastrada no painel e fica registrado no app."""
        simple = {k: v for k, v in cfg.items() if k != "stages" and not k.startswith("_")}
        sec_repo = {}
        if cfg.get("_security_policy"):
            sec_repo["preset"] = cfg["_security_policy"]
        if cfg.get("_runtime"):
            try:
                sec_repo["runtime"] = ds.normalize_runtime(cfg["_runtime"])
            except ds.PolicyError as e:
                raise StageFailed(f"{repoconfig.FILENAME} [runtime]: {e}")
        self.db.x("UPDATE apps SET sec_repo=? WHERE id=?", (json.dumps(sec_repo) if sec_repo else "", self.app["id"]))
        if simple:
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in simple)} WHERE id=?", (*simple.values(), self.app["id"]))
            log(f"{repoconfig.FILENAME}: " + ", ".join(f"{k}={v}" for k, v in simple.items()))
        self.app = self.db.one("SELECT * FROM apps WHERE id=?", (self.app["id"],))
        self.policy = self.p.effective_policy(self.app)
        for n in self.policy.get("_notes", []):
            log("⚠ " + n)
        if sec_repo:
            log(f"{repoconfig.FILENAME}: política de segurança do repositório aplicada (só endurece): " + ", ".join(sorted(sec_repo)))
        self.extra = cfg.get("stages") or json.loads(self.app["custom_stages"] or "[]")   # terabits.toml vence a tela
        self._plan(stage_names(bool(self.app["require_approval"]), [e["name"] for e in self.extra], bool(self.app["backup_before_deploy"]), bool(self.app["release_command"]), bool(self.app["require_ci"]), self._strategy()))
        if self.extra:
            log(f"{repoconfig.FILENAME}: {len(self.extra)} estágio(s) extra: " + ", ".join(e["name"] for e in self.extra))
        a = self.app
        snap = {"container_port": a["container_port"], "health_path": a["health_path"], "dockerfile": a["dockerfile"], "release_command": a["release_command"] or "", "memory": a["memory"], "cpus": a["cpus"],
                "test_command": a["test_command"] or "", "env_keys": sorted(self.p.effective_env(a["id"]).keys()), "stages": [e["name"] for e in self.extra]}
        self.db.x("UPDATE deployments SET snapshot=? WHERE id=?", (json.dumps(snap), self.id))

    def env(self):
        env = self._values()
        env["APP_VERSION"] = self.sha7 or env.get("APP_VERSION", "dev")
        env.setdefault("PORT", str(self.app["container_port"]))
        return env

    def _values(self, log=lambda m: None):
        """Variáveis com os segredos do cofre externo já lidos. Ficam na memória deste deploy: assim a volta para a versão anterior não depende do cofre."""
        if not self._env or time.time() - self._env[0] > ENV_SECONDS:
            try:
                self._env = (time.time(), self.p.runtime_env(self.app["id"], log))
            except self.p.Error as e:
                if not self._env:
                    raise StageFailed(str(e)) from None
        return dict(self._env[1])

    def _k8s_pl(self):
        act, _ = self.p.placements(self.app, persist=False)
        return act[0] if act and act[0].get("k8s") else None

    def _strategy(self):
        return "rolling" if (self.app["kind"] != "web" or self._k8s_pl()) else self.app["strategy"]

    def _start(self, name, image, port, log, eng=None, bind="127.0.0.1", volumes=None, noport=False, k8s=None):
        worker = noport or self.app["kind"] == "worker"
        env = self.env()
        if worker:
            env.pop("PORT", None)
        e = eng or self.engine
        rt = self.p.runtime_for(self.app, e, log, local=e is self.engine)
        ok, out = e.start(name, image, env, port, 0 if worker else self.app["container_port"],
                          labels={"terabits.app": self.slug, "terabits.deployment": str(self.id)},
                          memory=self.app["memory"], cpus=self.app["cpus"], bind=bind, volumes=volumes,
                          command=(self.app["run_command"] or None) if self.app["kind"] == "worker" else None, runtime=rt, **({"k8s": k8s} if k8s else {}))
        if not ok:
            log(out)
            raise StageFailed(f"não foi possível iniciar o container {name}")

    # ------------------------------------------------------------ execução
    def execute(self, image_override=None):
        self.db.x("UPDATE deployments SET status='running', started_at=? WHERE id=?", (time.time(), self.id))
        a = self.app
        image = image_override or self.dep["image"]
        try:
            if image_override:
                self._values()
                why = "escala" if self.dep["trigger"] == "scale" else "rollback"
                for s in ("source", "preflight", "scan", "test", "build", "security"):
                    self._skip(s, f"reaproveitando a imagem {image_override} ({why}, sem rebuild)")
                for opt, msg in (("canary", "a versão já foi validada em produção"), ("bluegreen", "a versão já foi validada em produção"), ("ci", "a versão já passou pelo CI"), ("approval", "versão já aprovada anteriormente"), ("backup", "dados não mudam nesta operação"), ("release", "a versão já passou pelo release")):
                    if self.db.one("SELECT 1 FROM stages WHERE deployment_id=? AND name=?", (self.id, opt)):
                        self._skip(opt, f"{why}: {msg}")
            else:
                image = self._source_to_security()
            if self.dep["trigger"] == "check":
                for st in self.db.q("SELECT name FROM stages WHERE deployment_id=? AND status='pending'", (self.id,)):
                    self._skip(st["name"], "validação sem deploy: a produção não é alterada")
                self._finish("checked", "validação concluída (testes e segurança); nada foi publicado")
                return
            self._candidate(image)
            if a["kind"] == "web" and a["strategy"] in ("canary", "bluegreen") and not image_override and not self._k8s_pl():
                rollout.run_stage(self, image, http_get, wait_healthy, StageFailed)
            self._deploy_and_smoke(image)
        except StageFailed as e:
            self._traffic_cleanup()
            self._on_failure(str(e))
        except Exception as e:  # noqa: BLE001
            self._traffic_cleanup()
            self._on_failure(f"erro inesperado: {e}")
        finally:
            self._traffic_cleanup()
            self.p.release(a["id"])

    def _source_to_security(self):
        a = self.app

        def source(log):
            info = self._retry_net(log, "buscar o código", lambda: gitops.sync(a["repo_url"], a["git_token"], a["branch"], self.repo, ref=self.dep["target_sha"] or None))
            self.db.x("UPDATE deployments SET commit_sha=?, commit_msg=?, commit_author=? WHERE id=?", (info["sha"], info["message"], info["author"], self.id))
            self.p.github_report(a, self.id, "pending", "pipeline em execução", sha=info["sha"])
            self.sha7 = info["sha"][:7]
            self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (info["sha"], a["id"]))
            log(f"commit {self.sha7} por {info['author']}: {info['message']}")
            self.p.history_capture(a, self.id, info["sha"], log)
            try:
                cfg = repoconfig.load(self.repo)
                if not cfg and a["pipeline_toml"]:
                    cfg = repoconfig.parse_text(a["pipeline_toml"])
                    log("usando o código da pipeline cadastrado no painel (o repositório não tem terabits.toml)")
            except repoconfig.ConfigError as e:
                raise StageFailed(str(e))
            self._apply_repo_config(cfg, log)
        self._stage("source", source)
        a = self.app
        self._preflight()
        self._scan()

        def test(log):
            if not (a["test_command"] and a["test_image"]):
                log("nenhum teste configurado para esta aplicação")
                return "skipped"
            self._test_image(a["test_image"], log)
            ok, out = self.engine.run_tests(a["test_image"], a["test_command"], self.repo, a["context_dir"])
            log(out)
            if not ok:
                raise StageFailed("testes falharam")
        self._stage("test", test)

        for st in self.extra:
            def custom(log, st=st):
                self._test_image(st["image"], log)
                ok, out = self.engine.run_tests(st["image"], st["command"], self.repo, a["context_dir"])
                log(out)
                if not ok:
                    if st["allow_failure"]:
                        log("✘ falhou, mas o estágio permite falha (allow_failure) — o pipeline continua")
                        return "warning"
                    raise StageFailed(f"estágio {st['name']} falhou")
            self._stage(st["name"], custom)

        image = f"tb/{self.slug}:{self.id}-{self.sha7}"

        self._build(image)
        self._security(image)

        a = self.app
        if self.dep["trigger"] == "check":
            return image
        if a["require_ci"]:
            self._ci()
        if a["require_approval"]:
            self._approval()
        if a["backup_before_deploy"]:
            self._backup()
        if a["release_command"]:
            self._release(image)
        return image

    def _build(self, image):
        a = self.app

        def build(log):
            ctx = (self.repo / a["context_dir"]).resolve()
            df = (ctx / a["dockerfile"]).resolve()
            if not str(ctx).startswith(str(self.repo.resolve())) or not str(df).startswith(str(self.repo.resolve())):
                raise StageFailed("contexto/Dockerfile fora do repositório")
            cache = self.p.build_cache_ref_for(a)
            hosts = self._registry_hosts() | ({cache.split("/")[0]} if cache else set())
            with self.p.registry_scope(hosts=hosts) as (cfg, errs):
                for e in errs:
                    if not cache or cache.split("/")[0] not in e:      # falha de login só no cache não derruba o build
                        raise StageFailed(e)
                    log("⚠ cache de build indisponível (login no registry falhou); seguindo sem cache")
                    cache = ""
                ok, out = self.engine.build(image, ctx, df, {"APP_VERSION": self.sha7}, config=cfg, cache_ref=cache)
                if ok and cache:
                    pok, pout = self.engine.push_cache(image, cache, config=cfg)
                    log("cache de build publicado em " + cache if pok else "⚠ não foi possível publicar o cache (o deploy segue): " + pout)
            log(out)
            if not ok:
                raise StageFailed("build falhou")
            self.image_id = self.engine.image_id(image)
            self.db.x("UPDATE deployments SET image=? WHERE id=?", (image, self.id))
            if self.image_id:
                log(f"imagem {self.image_id[7:19]} registrada para verificação de integridade")
        self._stage("build", build)

    def _security(self, image):
        a = self.app

        def sec(log):
            warn = False
            df = self.repo / a["context_dir"] / a["dockerfile"]
            for level, msg in security.lint_dockerfile(df):
                log(f"{'⚠' if level == 'aviso' else '✘'} Dockerfile: {msg}")
                warn = warn or level == "aviso"
            log("ℹ segredos, dependências (SCA), SAST e tags: veja o estágio Análise do código (executado antes do build)")
            if a["trivy"]:
                ok, out, ran = self.engine.scan_image(image)
                log(out if ran else "Trivy indisponível; varredura de vulnerabilidades ignorada")
                if not ok:
                    raise StageFailed("vulnerabilidades CRITICAL encontradas na imagem")
                if ran:
                    log("✔ sem vulnerabilidades CRITICAL corrigíveis")
            else:
                log("Trivy desativado para esta aplicação (ative nas configurações)")
            if self.dep["trigger"] != "check":
                self._record_artifact(image, log)
            return "warning" if warn else None
        self._stage("security", sec)

    # ------------------------------------------------------------ integridade do artefato (build → deploy)
    def _gate(self, image, eng, log, label):
        try:
            self.p.gate_artifact(self.app, image, eng, self.policy, log, label)
        except self.p.Error as e:
            raise StageFailed(str(e))

    def _registry_hosts(self):
        df = self.repo / self.app["context_dir"] / self.app["dockerfile"]
        try:
            refs, _ = ds.dockerfile_refs(df)
        except OSError:
            return set()
        return {r["parsed"]["registry"] for r in refs}

    def _test_image(self, ref, log):
        """Imagem de teste do Docker Hub: mesma proteção contra o limite de downloads que as imagens base."""
        try:
            with self.p.registry_scope(hosts={ds.parse_ref(ref)["registry"]}) as (cfg, _errs):
                log(f"imagem de teste {ref}: {self.p.ensure_base_image(ref, cfg, log, engine=self.engine)}")
        except self.p.Error as e:
            raise StageFailed(f"imagem de teste {ref} indisponível: {e}") from None

    # ------------------------------------------------------------ pré-verificação (falhar cedo)
    def _preflight(self):
        a = self.app

        def preflight(log):
            warn = False
            act, _ = self.p.placements(a, persist=False)
            for pl in act:
                eng = self.engine.for_server(pl["server"])
                ok, ver = eng.available()
                if not ok:
                    raise StageFailed(f"o Docker/cluster de {pl['where']} não está acessível ({ver or 'sem resposta'}); nada foi construído")
            log(f"✔ {len(act)} destino(s) de deploy acessível(is)")
            self._values(log)
            root = self.repo.resolve()
            ctx = (self.repo / a["context_dir"]).resolve()
            df = (ctx / a["dockerfile"]).resolve()
            if not str(ctx).startswith(str(root)) or not str(df).startswith(str(root)):
                raise StageFailed("contexto/Dockerfile fora do repositório")
            stack = stackdetect.ensure_dockerfile(ctx, a["dockerfile"], a["container_port"], a["health_path"], web=a["kind"] == "web") if ctx.is_dir() else None
            if stack:
                log(f"✔ o repositório não tem Dockerfile; detectei {stack.name} (por {stack.reason}) e gerei um para este build:")
                log("\n".join("    " + line for line in stack.dockerfile.splitlines()))
                log("ℹ para ajustar o build, copie esse conteúdo para um arquivo Dockerfile no repositório: ele passa a valer no lugar do gerado")
            elif not df.is_file():
                raise StageFailed(f"Dockerfile não encontrado: {a['dockerfile']} (pasta {a['context_dir']}) e não reconheci a tecnologia do projeto; confira a configuração da pipeline")
            else:
                log(f"✔ Dockerfile {a['dockerfile']} encontrado")
            refs, unresolved = ds.dockerfile_refs(df)
            hosts = {r["parsed"]["registry"] for r in refs}
            with self.p.registry_scope(hosts=hosts) as (cfg, errs):
                for e in errs:
                    raise StageFailed(e)
                if cfg:
                    log("✔ login nos registries privados: " + ", ".join(sorted(h for h in hosts if h in {r['host'] for r in self.db.q('SELECT host FROM registries')})))
                pk = self.cfg.data_dir / "cosign.pub"
                for r in refs:
                    try:
                        why = self.p.ensure_base_image(r["ref"], cfg, log, engine=self.engine)
                    except self.p.Error as e:
                        raise StageFailed(f"imagem base {r['ref']} indisponível (linha {r['line']} do Dockerfile): {e}") from None
                    log(f"✔ imagem base {r['ref']}: {why}")
                    if self.policy["verify_signatures"] != "off":
                        if not pk.exists():
                            log("⚠ verificação de assinatura pedida pela política, mas não há chave pública (data/cosign.pub)")
                            warn = True
                            continue
                        sok, detail, ran = self.engine.cosign_verify(r["ref"], pk)
                        if not ran:
                            log(f"⚠ assinatura de {r['ref']} não verificada: {detail}")
                            warn = True
                        elif not sok:
                            if self.policy["verify_signatures"] == "block":
                                raise StageFailed(f"assinatura de {r['ref']} não verificada: {detail}")
                            log(f"⚠ assinatura de {r['ref']} não verificada: {detail}")
                            warn = True
                        else:
                            log(f"✔ assinatura de {r['ref']} verificada (cosign)")
            for ln, ref in unresolved:
                log(f"⚠ FROM {ref} (linha {ln}) usa variável sem valor padrão: não foi possível validar essa imagem agora")
                warn = True
            # variáveis esperadas pelo código x variáveis cadastradas
            ex = ctx / ".env.example"
            if ex.is_file():
                want = {m.group(1) for m in re.finditer(r"(?m)^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", ex.read_text(errors="ignore"))}
                have = set(self.p.effective_env(a["id"])) | {"PORT", "APP_VERSION", "NODE_ENV", "PYTHONUNBUFFERED", "TZ", "LOG_LEVEL"}
                miss = sorted(want - have)
                if miss:
                    log(f"⚠ .env.example lista variáveis sem valor no painel: {', '.join(miss[:15])}" + (" …" if len(miss) > 15 else "") + " (cadastre em Variáveis se a aplicação precisar)")
                    warn = True
                else:
                    log("✔ todas as variáveis do .env.example têm valor")
            exposed = {int(x) for m in re.finditer(r"(?im)^\s*EXPOSE\s+(.+)$", df.read_text(errors="ignore")) for x in re.findall(r"\b(\d{2,5})\b", m.group(1))}
            if a["kind"] == "web" and exposed and a["container_port"] not in exposed:
                log(f"⚠ a porta configurada ({a['container_port']}) não está no EXPOSE do Dockerfile ({', '.join(map(str, sorted(exposed)))}); se o health check falhar, confira a porta")
                warn = True
            if a["kind"] == "web" and not exposed:
                log("ℹ o Dockerfile não tem EXPOSE; se este programa não for um site (terminal ou tarefa), mude o Tipo da aplicação para worker ou cron")
            rc = a["release_command"]
            if rc:
                try:
                    shlex.split(rc)
                except ValueError as e:
                    raise StageFailed(f"comando de release inválido ({e}); a falha seria descoberta só depois do build")
                if re.search(r"rm\s+-rf\s+/(\s|$)|(curl|wget)[^|;&]*\|\s*(ba)?sh|mkfs|dd\s+if=", rc):
                    log("⚠ o comando de release contém um padrão perigoso (rm -rf /, curl | sh, mkfs, dd)")
                    warn = True
                else:
                    log("✔ comando de release com sintaxe válida")
            free = shutil.disk_usage(self.cfg.data_dir).free / 1e9
            if free < 0.3:
                raise StageFailed(f"pouco espaço em disco ({free:.1f} GB livres); o build falharia no meio")
            if free < 2:
                log(f"⚠ pouco espaço em disco ({free:.1f} GB livres)")
                warn = True
            return "warning" if warn else None
        self._stage("preflight", preflight)

    def _dockerfile(self):
        return self.repo / self.app["context_dir"] / self.app["dockerfile"]

    # ------------------------------------------------------------ análise do código (shift-left)
    def _scan(self):
        a = self.app

        def scan(log):
            pol = self.policy
            df = self._dockerfile()
            log(f"política: {pol['preset']} · segredos={pol['secrets']} histórico={pol['history']} SAST={pol['sast']} SCA={pol['sca']} tags={pol['tags']}")
            res = self.p.run_scan(a, self.repo, pol, log, df)
            self.scan_result = res
            for n in res["notes"]:
                log(f"ℹ {n}")
            for t in res["tools"]:
                log(f"ℹ {t}")
            if res["ignored"]:
                log(f"ℹ {res['ignored']} linha(s) ignorada(s) por comentário (nosec/nosemgrep) — conferir em revisão")
            fl = res["findings"]
            if self.app.get("preview_of"):          # previews: tags mutáveis só avisam
                pol = dict(pol, tags="warn" if pol["tags"] == "block" else pol["tags"])
            blocking, warns, waived = ds.evaluate(fl, pol, self.p.active_waivers(), a["id"])
            for w in waived:
                log(f"⊘ isento até {time.strftime('%d/%m/%Y', time.localtime(w['waiver']['expires_at']))} ({w['waiver']['created_by']}: {w['waiver']['reason'][:80]}): {w['fp']}")
            for x in warns[:25]:
                log(f"⚠ [{x['cat'].upper()} {x['sev']}] {x['msg']} — {x['loc']}" + (f" → {x['fix']}" if x["fix"] else ""))
            if len(warns) > 25:
                log(f"⚠ … mais {len(warns) - 25} aviso(s)")
            for x in blocking[:40]:
                log(f"✘ [{x['cat'].upper()} {x['sev']}] {x['msg']} — {x['loc']}" + (f" → {x['fix']}" if x["fix"] else "") + f"  (id: {x['fp']})")
            res["summary"] = {"blocking": len(blocking), "warnings": len(warns), "waived": len(waived), "components": len(res["components"]),
                              "by_cat": {c: sum(1 for x in fl if x["cat"] == c) for c in sorted({x["cat"] for x in fl})}}
            if blocking:
                secrets = [x for x in blocking if x["cat"] in ("secrets", "history")]
                head = f"{len(secrets)} possível(is) segredo(s) no código/histórico" if secrets else f"{len(blocking)} achado(s) bloqueado(s) pela política de segurança ({pol['preset']})"
                raise StageFailed(head + "; corrija ou peça uma exceção com validade a um administrador. Veja o log do estágio")
            if not fl:
                log("✔ nenhum achado")
            else:
                log(f"✔ {len(res['components'])} dependência(s) analisada(s); nada bloqueante")
            return "warning" if (warns or waived) else None
        self._stage("scan", scan)

    def _record_artifact(self, image, log):
        pol = self.policy
        if not pol["sbom"] and pol["attest"] == "off":
            return
        res = dict(self.scan_result or {"components": [], "summary": {}})
        info = self.p.record_artifact(dict(self.dep, commit_sha=self.dep.get("commit_sha") or ""), self.app, image, self.image_id, res)
        log(f"✔ SBOM CycloneDX com {info['components']} componente(s) (sha256 {info['sbom_sha256'][:12]}…) e atestado " + ("assinado" if info["signed"] else "SEM assinatura (cofre desligado)"))

    def _ci(self):
        """Porta de qualidade: só segue se o CI do GitHub/GitLab (checks, pipelines e status) do mesmo commit estiver verde."""
        def ci(log):
            state, detail = self.p.github_wait_ci(self.app, self.dep["commit_sha"] or "", log)
            if state == "skipped":
                return "skipped"
            if state != "success":
                raise StageFailed(detail)
            log(f"✔ {detail}")
        self._stage("ci", ci)

    def _backup(self):
        def backup(log):
            made = self.p.backup_app_data(self.app, "pre-deploy", self.dep["created_by"] or "pipeline", log)
            if not made:
                log("a aplicação não tem bancos vinculados nem volumes: nada para salvar")
                return "skipped"
            log(f"✔ {made} backup(s) criado(s); para voltar os dados use a aba Backups")
        self._stage("backup", backup)

    def _release(self, image):
        def release(log):
            cmd = self.app["release_command"]
            self._gate(image, self.engine, log, "antes do release")
            log(f"$ {cmd}")
            kp = self._k8s_pl()
            if kp:
                keng = self.engine.for_server(kp["server"])
                ok, out = self.engine.push_image_to(image, keng)
                ok, out = keng.run_release(image, cmd, self.env()) if ok else (ok, out)
            else:
                ok, out = self.engine.run_release(image, cmd, self.env(), self.p.volume_mounts(self.app["id"]))
            log(out)
            if not ok:
                raise StageFailed("comando de release falhou (a produção não foi alterada; restaure o backup do banco se a migração foi parcial)")
        self._stage("release", release)

    def _approval(self):
        def approval(log):
            self.db.x("UPDATE deployments SET status='waiting', approval='pending' WHERE id=?", (self.id,))
            self.p.notifier.send("approval", f"Aprovação necessária: {self.app['name']} #{self.id}", f"commit {self.sha7}: {self.dep['commit_msg'] or ''}\nAprove ou rejeite no painel (aba Pipelines).", actions=self.p.notify_actions(self.app["id"], self.id, "approval"), link=f"#/apps/{self.app['id']}/pipelines/{self.id}", app_id=self.app["id"])
            log("⏸ testes e segurança passaram; aguardando um administrador aprovar o deploy em produção")
            end = time.time() + self.p.approval_timeout
            while time.time() < end and not self.p.stop_flag.is_set():
                r = self.db.one("SELECT approval, approved_by FROM deployments WHERE id=?", (self.id,))
                if r["approval"] == "approved":
                    self.db.x("UPDATE deployments SET status='running' WHERE id=?", (self.id,))
                    log(f"✔ aprovado por {r['approved_by']}")
                    return
                if r["approval"] == "rejected":
                    raise StageFailed(f"rejeitado por {r['approved_by']}")
                time.sleep(0.1)
            self.db.x("UPDATE deployments SET approval='expired' WHERE id=?", (self.id,))
            raise StageFailed("tempo de aprovação esgotado")
        self._stage("approval", approval)

    def _candidate(self, image):
        a = self.app
        if a["kind"] == "cron":
            return self._stage("candidate", lambda log: (log("cron job: não há container permanente para testar; o comando roda nos horários agendados"), "skipped")[1])
        if a["kind"] == "worker":
            return self._worker_candidate(image)

        def cand(log):
            self._gate(image, self.engine, log, "candidato")
            name = f"tb-{self.slug}-cand"
            with self.p.temp_port() as port:
                self._start(name, image, port, log)
            log(f"candidato iniciado em 127.0.0.1:{port}; aguardando health check {a['health_path']}")
            try:
                if not wait_healthy(port, a["health_path"], self.p.health_timeout, log):
                    log(self.engine.logs(name, 30))
                    raise StageFailed("candidato não ficou saudável; produção NÃO foi alterada")
                log("✔ candidato saudável")
            finally:
                self.engine.stop(name)
        self._stage("candidate", cand)

    def _traffic_cleanup(self):
        """Remove containers temporários do canário/blue-green e devolve 100% do tráfego às réplicas normais."""
        if not self.rollout_names:
            return
        names, self.rollout_names = self.rollout_names, []
        try:
            self.p.set_traffic(self.app["id"], None)
        except Exception:  # noqa: BLE001
            pass
        for n in names:
            try:
                self.engine.stop(n)
            except Exception:  # noqa: BLE001
                pass

    def _worker_candidate(self, image):
        def cand(log):
            self._gate(image, self.engine, log, "candidato")
            name = f"tb-{self.slug}-cand"
            self._start(name, image, 0, log, noport=True)
            time.sleep(self.p.worker_grace)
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
        act, self.stale = self.p.placements(self.app)
        return act

    def _deploy_and_smoke(self, image):
        a = self.app
        plc = self._placements()

        if a["kind"] == "cron":
            return self._cron_deploy(image)
        worker = a["kind"] == "worker"

        def deploy(log):
            n = len(plc)
            touched_gate = []
            log(f"{n} réplica(s); atualização uma a uma (rolling): " + ("cada réplica só é considerada pronta depois de ficar rodando" if worker else "cada réplica só é considerada pronta depois do health check"))
            for pl in plc:
                eng = self.engine.for_server(pl["server"])
                self.touched.append(pl)
                if pl.get("k8s"):
                    self._deploy_k8s(pl, eng, image, log, worker)
                    continue
                if pl["server"]:
                    ok, msg = self.engine.push_image_to(image, eng)
                    log(f"imagem enviada para {pl['server']['name']}" if ok else f"falha ao enviar a imagem para {pl['server']['name']}: {msg}")
                    if not ok:
                        raise StageFailed(f"não foi possível enviar a imagem para {pl['server']['name']}")
                    self._gate(image, eng, log, f"depois do envio para {pl['server']['name']}")
                elif not touched_gate:
                    self._gate(image, self.engine, log, "deploy")
                    touched_gate.append(1)
                self._start(pl["name"], image, pl["port"], log, eng=eng, bind=pl["bind"], volumes=self.p.volume_mounts(a["id"]))
                if worker:
                    time.sleep(self.p.worker_grace)
                    if eng.status(pl["name"]) != "running":
                        log(eng.logs(pl["name"], 30))
                        raise StageFailed(f"worker {pl['name']} encerrou logo ao iniciar")
                elif not wait_healthy(pl["port"], a["health_path"], self.p.health_timeout, log, host=pl["host"]):
                    log(eng.logs(pl["name"], 30))
                    raise StageFailed(f"réplica {pl['name']} não ficou saudável")
                log(f"✔ {pl['name']} em {pl['where']}")
            self.p.remove_replicas(a["id"], self.stale)
        self._stage("deploy", deploy)

        def smoke(log):
            for pl in plc:
                if pl.get("k8s"):
                    self._smoke_k8s(pl, self.engine.for_server(pl["server"]), worker, log)
                    continue
                if worker:
                    eng = self.engine.for_server(pl["server"])
                    if eng.status(pl["name"]) != "running":
                        raise StageFailed(f"smoke test falhou: worker {pl['name']} não está rodando")
                    log(f"✔ {pl['name']} rodando")
                    continue
                if not wait_healthy(pl["port"], a["health_path"], self.p.health_timeout, log, host=pl["host"]):
                    raise StageFailed(f"smoke test falhou em {pl['name']}")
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
        self.db.x("UPDATE apps SET current_deployment_id=? WHERE id=?", (self.id, a["id"]))
        self._finish("success")
        self.p.prune_images(a["id"])
        self.p.sync_proxy()

    def _deploy_k8s(self, pl, eng, image, log, worker):
        a = self.app
        log(f"destino: cluster Kubernetes {pl['server']['name']} (namespace {eng.ns}); {pl['replicas']} réplica(s) dentro de um Deployment, com atualização progressiva nativa")
        ok, msg = self.engine.push_image_to(image, eng)
        log(f"imagem disponível para o cluster ({eng.load_mode})" if ok else f"falha ao enviar a imagem ao cluster: {msg}")
        if not ok:
            raise StageFailed("não foi possível enviar a imagem para o cluster")
        if self.db.one("SELECT 1 FROM app_databases WHERE app_id=?", (a["id"],)):
            log("aviso: os bancos vinculados são containers deste servidor e não são alcançáveis de dentro do cluster; aponte as variáveis de conexão para um banco acessível pelo cluster")
        k8s = {"replicas": pl["replicas"], "health_path": a["health_path"], "domain": a["domain"], "deadline": max(120, int(self.p.health_timeout) * 10)}
        self._start(pl["name"], image, pl["port"], log, eng=eng, volumes=self.p.volume_mounts(a["id"]), k8s=k8s)
        ok, out = eng.wait_ready(pl["name"], timeout=max(60, int(self.p.health_timeout) * 10))
        log(out)
        if not ok:
            log(eng.logs(pl["name"], 30))
            raise StageFailed(f"o Deployment {pl['name']} não ficou pronto: o Kubernetes mantém as réplicas da versão anterior atendendo")
        log(f"✔ {pl['name']} no cluster {pl['server']['name']} ({pl['replicas']} réplica(s))")

    def _smoke_k8s(self, pl, eng, worker, log):
        a = self.app
        if worker:
            if eng.status(pl["name"]) != "running":
                raise StageFailed(f"smoke test falhou: worker {pl['name']} não está rodando")
            log(f"✔ {pl['name']} rodando")
            return
        st, _, ms = eng.probe(pl["name"], a["container_port"], a["health_path"])
        if not 200 <= st < 400:
            raise StageFailed(f"smoke test falhou em {pl['name']} (health check pelo API server)")
        st, body, ms2 = eng.probe(pl["name"], a["container_port"], "/version")
        if st == 200:
            try:
                v = json.loads(body).get("version")
            except Exception:  # noqa: BLE001
                v = None
            if v is not None and self.sha7 and v != self.sha7:
                raise StageFailed(f"/version de {pl['name']} devolveu {v}, esperado {self.sha7}")
        log(f"✔ {pl['name']} saudável ({ms:.0f} ms)")

    def _cron_deploy(self, image):
        a = self.app

        def deploy(log):
            self._gate(image, self.engine, log, "deploy")
            log(f"agendamento «{a['schedule']}» passa a usar a imagem {image}")
            log(f"comando: {a['run_command']}")
        self._stage("deploy", deploy)
        self._stage("smoke", lambda log: (log("verificação: a imagem existe e o comando está definido"), None)[1] if self.engine.image_exists(image) and a["run_command"] else (_ for _ in ()).throw(StageFailed("imagem ausente ou comando vazio")))
        self.db.x("UPDATE apps SET current_deployment_id=? WHERE id=?", (self.id, a["id"]))
        self._finish("success")
        self.p.prune_images(a["id"])

    def _restore(self):
        """Volta cada réplica já alterada para a versão anterior. → (restauradas, total, observações)"""
        a, note = self.app, ""
        restored = 0
        for pl in self.touched:
            eng = self.engine.for_server(pl["server"])
            if self.prev and self.prev.get("image") and self.engine.image_exists(self.prev["image"]):
                if pl["server"]:
                    self.engine.push_image_to(self.prev["image"], eng)
                try:
                    self.p.gate_artifact(a, self.prev["image"], eng, self.policy, lambda m: None, "restauração")
                except self.p.Error as e:
                    note += f" · {e}; réplica {pl['name']} parada em vez de restaurada"
                    eng.stop(pl["name"])
                    continue
                ok, _ = eng.start(pl["name"], self.prev["image"], {**self.env(), **self.p.version_env(self.prev)}, pl["port"], 0 if a["kind"] == "worker" else a["container_port"],
                                  memory=a["memory"], cpus=a["cpus"], bind=pl["bind"], volumes=self.p.volume_mounts(a["id"]), command=(a["run_command"] or None) if a["kind"] == "worker" else None,
                                  runtime=self.p.runtime_for(a, eng, local=not pl["server"]))
                restored += 1 if ok else 0
            else:
                eng.stop(pl["name"])
        return restored, len(self.touched), note

    def _on_failure(self, why):
        """Falha: marca pendentes como ignorados; se a produção foi tocada, restaura a versão anterior em cada réplica."""
        for s in self.db.q("SELECT id FROM stages WHERE deployment_id=? AND status IN ('pending','running')", (self.id,)):
            self.db.x("UPDATE stages SET status='skipped' WHERE id=?", (s["id"],))
        names = {r["name"] for r in self.db.q("SELECT name FROM stages WHERE deployment_id=?", (self.id,))}
        deploy_row = self.db.one("SELECT status FROM stages WHERE deployment_id=? AND name='deploy'", (self.id,))
        deploy_touched = bool(deploy_row) and deploy_row["status"] in ("success", "failed")
        label = STAGE_LABELS.get(why, why)
        note = f"Falhou em: {label}" if why in names else f"Falhou: {why}"
        if not deploy_touched:
            note += " · a produção não foi alterada"
        a = self.app
        if deploy_touched:
            restored, total, extra = self._restore()
            note += extra
            if self.prev and self.prev.get("image"):
                note += f" · rollback automático para o deploy #{self.prev['id']} ({restored}/{total} réplicas {'ok' if restored == total else 'FALHOU'})"
            else:
                note += " · sem versão anterior; containers removidos"
        try:
            dep = self.db.one("SELECT * FROM deployments WHERE id=?", (self.id,))
            dep["note"] = note
            diag = self.p._compute_diagnosis(dep)
            self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(diag), self.id))
        except Exception:  # noqa: BLE001
            diag = None
        self._diag = diag
        self._finish("failed", note)
        self.db.audit("sistema", "deploy.falhou", f"{a['name']}#{self.id}", note)
        self.p.ai_auto_explain(self.id)
