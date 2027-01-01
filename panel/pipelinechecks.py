"""Estágios que validam antes de publicar: pré-verificação, análise do código, testes, build e segurança da imagem."""
import json
import re
import shlex
import shutil
import time
from typing import Any

from . import compose, devsecops as ds, gitops, problems, repoconfig, security, stackdetect
from .farm import Away, can_leave
from .part import Part
from .pipelinebase import StageFailed


class ChecksStages(Part):
    _cves: set[str]

    def _source_to_security(self) -> str:
        a = self.app

        def source(log) -> None:
            info = self._retry_net(log, "buscar o código", lambda: gitops.sync(self.p.git.repo_of(a), self.p.git.clone_token(a), a["branch"], self.repo, ref=self.dep["target_sha"] or None))
            self.db.x("UPDATE deployments SET commit_sha=?, commit_msg=?, commit_author=? WHERE id=?", (info["sha"], info["message"], info["author"], self.id))
            self.p.git.github_report(a, self.id, "pending", "pipeline em execução", sha=info["sha"])
            self.sha7 = info["sha"][:7]
            self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (info["sha"], a["id"]))
            log(f"commit {self.sha7} por {info['author']}: {info['message']}")
            self.p.deploys.history_capture(a, self.id, info["sha"], log)
            try:
                cfg = repoconfig.load(self.repo)
                if not cfg and a["pipeline_toml"]:
                    cfg = repoconfig.parse_text(a["pipeline_toml"])
                    log("usando o código da pipeline cadastrado no painel (o repositório não tem opsteira.toml)")
            except repoconfig.ConfigError as e:
                raise StageFailed(str(e))
            self._apply_repo_config(cfg, log)
        self._stage("source", source)
        a = self.app
        self._preflight()
        self._scan()
        offer = self.p.farm.offer() if self.p.farm.on and self._can_leave() else None
        try:
            with self.p.work.turn(self.id, self._in_line, offer) as waited:
                if waited:
                    self._started()
                if offer and offer.name:
                    self.maker = Away(self, offer)
                return self._test_to_security()
        finally:
            if offer and offer.name:
                self.maker.close()
                self.maker = self.engine
            elif offer:
                offer.withdraw()

    def _can_leave(self) -> bool:
        """Dá para testar e construir em outra máquina? Não, se usa uma imagem que só existe aqui ou se a assinatura da base foi conferida aqui."""
        images = [self.app["test_image"] or "", *(st["image"] for st in self.extra)]
        return self.policy["verify_signatures"] == "off" and all(can_leave(x) for x in [*images, *(df.read_text(errors="replace") for df in self._dockerfiles() if df.is_file())])

    def _dockerfiles(self) -> list[Any]:
        return [self.repo / self.app["context_dir"] / self.app["dockerfile"]]

    @staticmethod
    def host_of(image):
        return ds.parse_ref(image)["registry"]

    def _started(self) -> None:
        self.db.x("UPDATE deployments SET status='running', note='' WHERE id=?", (self.id,))

    def _in_line(self, why) -> None:
        self.db.x("UPDATE deployments SET status='queued', note=? WHERE id=?", (f"Na fila para testar e construir: {why}. Começa sozinha quando houver memória.", self.id))

    def _test_to_security(self) -> str:
        """A parte que gasta memória: testes, etapas extras, build e verificação da imagem."""
        a = self.app
        self._test_stage()

        for st in self.extra:
            def custom(log, st=st) -> str | None:
                self._test_image(st["image"], log)
                ok, out = self.maker.run_tests(st["image"], st["command"], self.repo, a["context_dir"], name=f"tb-{self.slug}-etapa", cache=self.slug)
                log(out)
                if not ok:
                    if st["allow_failure"]:
                        log("✘ falhou, mas o estágio permite falha (allow_failure) — o pipeline continua")
                        return "warning"
                    raise StageFailed(f"estágio {st['name']} falhou")
                return None
            self._stage(st["name"], custom)

        image = f"tb/{self.slug}:{self.id}-{self.sha7}"
        self._build(image)
        self._security(image)
        return image

    def _before_release(self, image):
        """O que uma versão pronta passa antes de tocar na aplicação: registry, CI, aprovação, backup e release."""
        a = self.app
        if self.dep["trigger"] == "check":
            return image
        if self.db.one("SELECT 1 FROM stages WHERE deployment_id=? AND name='publish'", (self.id,)):
            self._publish()
        if a["require_ci"]:
            self._ci()
        if a["require_approval"]:
            self._approval()
        if a["backup_before_deploy"]:
            self._backup()
        if a["release_command"]:
            self._release(image)
        return image

    def _public_env(self) -> dict[Any, Any]:
        """Variáveis que o build do frontend grava no site (VITE_, NEXT_PUBLIC_…). Só essas entram no build: as outras ficam para quando o container roda."""
        return {k: v for k, v in self._values().items() if stackdetect.PUBLIC_ENV.match(k)} if self.app["kind"] != "compose" else {}

    def _build_env(self, df, log) -> dict[Any, Any]:
        """As públicas que o Dockerfile declara com ARG. As que faltam viram um aviso: sem o ARG, o site sai sem o valor."""
        declared = set(re.findall(r"(?mi)^\s*ARG\s+([A-Za-z_]\w*)", df.read_text(errors="ignore")))
        public = self._public_env()
        if missing := sorted(set(public) - declared):
            log(f"ℹ {', '.join(missing[:8])}: para o site usar no build, acrescente ARG com esse nome no Dockerfile, antes do comando de build")
        return {k: v for k, v in public.items() if k in declared}

    def _build(self, image) -> None:
        a = self.app

        def build(log) -> None:
            ctx = (self.repo / a["context_dir"]).resolve()
            df = (ctx / a["dockerfile"]).resolve()
            if not compose.inside(self.repo, ctx) or not compose.inside(self.repo, df):
                raise StageFailed("contexto/Dockerfile fora do repositório")
            cache = self.p.monitoring.build_cache_ref_for(a)
            hosts = self._registry_hosts() | ({cache.split("/")[0]} if cache else set())
            with self.p.security.registry_scope(hosts=hosts) as (cfg, errs):
                for e in errs:
                    if not cache or cache.split("/")[0] not in e:      # falha de login só no cache não derruba o build
                        raise StageFailed(e)
                    log("⚠ cache de build indisponível (login no registry falhou); seguindo sem cache")
                    cache = ""
                ok, out = self.maker.build(image, ctx, df, {"APP_VERSION": self.sha7, **self._build_env(df, log)}, config=cfg, cache_ref=cache)
                if ok and cache:
                    pok, pout = self.engine.push_cache(image, cache, config=cfg)
                    log("cache de build publicado em " + cache if pok else "⚠ não foi possível publicar o cache (a publicação segue): " + pout)
            log(out)
            if not ok:
                raise StageFailed("build falhou")
            self.image_id = self.engine.image_id(image)
            self.db.x("UPDATE deployments SET image=? WHERE id=?", (image, self.id))
            if self.image_id:
                log(f"imagem {self.image_id[7:19]} registrada para verificação de integridade")
        self._stage("build", build)

    def _security(self, image) -> None:
        a = self.app

        def sec(log) -> str | None:
            warn = False
            df = self.repo / a["context_dir"] / a["dockerfile"]
            for level, msg in security.lint_dockerfile(df):
                log(f"{'⚠' if level == 'aviso' else '✘'} Dockerfile: {msg}")
                warn = warn or level == "aviso"
            log("ℹ segredos, dependências (SCA), SAST e tags: veja o estágio Análise do código (executado antes do build)")
            warn = self._scan_cves({"imagem": image}, log) or warn
            if self.dep["trigger"] != "check":
                self._record_artifact(image, log)
            return "warning" if warn else None
        self._stage("security", sec)

    def _fresh_base(self) -> bool:
        """Alguém pediu a imagem base nova: vale só para esta publicação."""
        fresh = self.db.one("SELECT fresh_base FROM apps WHERE id=?", (self.app["id"],))["fresh_base"]
        if fresh:
            self.db.x("UPDATE apps SET fresh_base=0 WHERE id=?", (self.app["id"],))
        return bool(fresh)

    def _scan_cves(self, images, log, ready=()):
        """Procura CVEs nas imagens {nome: ref}. `ready`: as que vieram prontas, que só avisam. Devolve True se há algo a olhar."""
        a, warn, done = self.app, False, set()
        if not a["trivy"]:
            log("varredura de vulnerabilidades desligada nesta aplicação (ligue em Configuração)")
            return False
        for name, ref in images.items():
            if ref in done:
                continue
            done.add(ref)
            ok, out, ran = self.engine.scan_image(ref)
            if not ran:
                log(f"⚠ {name}: a varredura de vulnerabilidades não rodou ({problems.reason(out)}); a publicação segue, e o painel confere a imagem sozinho mais tarde")
                if problems.reason(out) != out:
                    log(f"detalhe técnico: {out}")
                self._noscan = out
                self.p.monitoring.scan_later(a["id"], self.id, ref, out)
                return True         # a causa é do Trivy ou da rede: tentar nas outras imagens daria no mesmo
            log(f"{'✔' if ok else '⚠'} {name}{f' (imagem pronta {ref})' if name in ready else ''}: {out}")
            if not ok and a["trivy_block"] and name not in ready:
                raise StageFailed(f"vulnerabilidades CRITICAL encontradas ({name})")
            warn = warn or not ok
            if not ok:
                self._cves |= {"pronta"} if name in ready else getattr(out, "origins", set()) or {"pacote"}
        if warn:
            if "pronta" in self._cves:
                log("a falha de uma imagem pronta não é do seu código: troque a versão dela no arquivo do Compose quando sair uma corrigida")
            log("a publicação segue: atualize a imagem base ou o pacote quando puder. Para barrar nesses casos, ligue «CVE crítica bloqueia a publicação» em Configuração")
        return warn

    def _publish(self) -> None:
        def publish(log) -> str | None:
            dep = self.db.one("SELECT * FROM deployments WHERE id=?", (self.id,))
            if not self.p.deploys.image_publish(self.p.deploys._images_of(self.app, dep), self.engine, log):
                log("a publicação segue com a imagem que está no computador; confira o login em Integrações, Docker Hub e registries")
                return "warning"
            self.db.x("UPDATE deployments SET published=1 WHERE id=?", (self.id,))
            return None
        self._stage("publish", publish)

    def _registry_hosts(self) -> set[Any]:
        df = self.repo / self.app["context_dir"] / self.app["dockerfile"]
        try:
            refs, _ = ds.dockerfile_refs(df)
        except OSError:
            return set()
        return {r["parsed"]["registry"] for r in refs}

    def _test_image(self, ref, log) -> None:
        try:
            self.p.security.own_images_gate(ref, self.app)
            if self.maker is self.engine:           # em outra máquina, quem baixa é ela
                self.p.testing.ensure_test_image(ref, log)
        except self.p.Error as e:
            raise StageFailed(f"imagem de teste {ref} indisponível: {e}") from None

    # ------------------------------------------------------------ pré-verificação (falhar cedo)
    def _preflight(self) -> None:
        a = self.app

        def preflight(log) -> str | None:
            warn = False
            act, _ = self.p.machines.placements(a, persist=False)
            for pl in act:
                eng = self.engine.for_server(pl["server"])
                ok, ver = eng.available()
                if not ok:
                    raise StageFailed(f"o Docker/cluster de {pl['where']} não está acessível ({ver or 'sem resposta'}); nada foi construído")
            log(f"✔ {len(act)} destino(s) de publicação acessível(is)")
            self._values(log)
            ctx = (self.repo / a["context_dir"]).resolve()
            df = (ctx / a["dockerfile"]).resolve()
            if not compose.inside(self.repo, ctx) or not compose.inside(self.repo, df):
                raise StageFailed("contexto/Dockerfile fora do repositório")
            stack = stackdetect.ensure_dockerfile(ctx, a["dockerfile"], a["container_port"], a["health_path"], web=a["kind"] == "web", recipes=self.p.system.recipes(), public=sorted(self._public_env())) if ctx.is_dir() else None
            if stack:
                log(f"✔ o repositório não tem Dockerfile; detectei {stack.name} (por {stack.reason}) e gerei um para este build:")
                log("\n".join("    " + line for line in stack.dockerfile.splitlines()))
                log("ℹ para ajustar o build, copie esse conteúdo para um arquivo Dockerfile no repositório: ele passa a valer no lugar do gerado")
            elif not df.is_file():
                why = stackdetect.why_not(ctx) if ctx.is_dir() and a["dockerfile"] == "Dockerfile" else None
                if why:
                    raise StageFailed(f"não roda em container Linux: {why['title']}. {why['text']}")
                raise StageFailed(f"Dockerfile não encontrado: {a['dockerfile']} (pasta {a['context_dir']}) e não reconheci a tecnologia do projeto; confira a configuração da pipeline")
            else:
                log(f"✔ Dockerfile {a['dockerfile']} encontrado")
            try:
                self.p.security.own_images_gate(df.read_text(errors="replace"), a)
            except self.p.Error as e:
                raise StageFailed(str(e)) from None
            refs, unresolved = ds.dockerfile_refs(df)
            hosts = {r["parsed"]["registry"] for r in refs}
            fresh = self._fresh_base()
            with self.p.security.registry_scope(hosts=hosts) as (cfg, errs):
                for problem in errs:
                    raise StageFailed(problem)
                if cfg:
                    log("✔ login nos registries privados: " + ", ".join(sorted(h for h in hosts if h in {r['host'] for r in self.db.q('SELECT host FROM registries')})))
                pk = self.cfg.data_dir / "cosign.pub"
                for r in refs:
                    try:
                        why = self.p.security.ensure_base_image(r["ref"], cfg, log, engine=self.engine, fresh=fresh)
                    except self.p.Error as e:
                        raise StageFailed(f"imagem base {r['ref']} indisponível (linha {r['line']} do Dockerfile): {e}") from None
                    log(f"✔ imagem base {r['ref']}: {why}")
                    if self.policy["verify_signatures"] != "off":
                        if pk.exists():
                            sok, detail, _ = self.engine.cosign_verify(r["ref"], pk, cfg)
                        else:
                            sok, detail = False, "falta a chave pública de quem assina, no arquivo data/cosign.pub"
                        # sem a chave ou sem o programa também não há garantia: em "bloquear", só passa o que foi conferido
                        if not sok:
                            if self.policy["verify_signatures"] == "block":
                                raise StageFailed(f"assinatura de {r['ref']} não verificada: {detail}")
                            log(f"⚠ assinatura de {r['ref']} não verificada: {detail}")
                            warn = True
                        else:
                            log(f"✔ assinatura de {r['ref']} verificada (cosign): {detail}")
            for ln, ref in unresolved:
                log(f"⚠ FROM {ref} (linha {ln}) usa variável sem valor padrão: não foi possível validar essa imagem agora")
                warn = True
            # variáveis esperadas pelo código x variáveis cadastradas
            ex = ctx / ".env.example"
            if ex.is_file() and compose.inside(self.repo, ex):
                want = {m.group(1) for m in re.finditer(r"(?m)^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", ex.read_text(errors="ignore"))}
                have = set(self.p.apps.effective_env(a["id"])) | {"PORT", "APP_VERSION", "NODE_ENV", "PYTHONUNBUFFERED", "TZ", "LOG_LEVEL"}
                miss = sorted(want - have)
                if miss:
                    log(f"⚠ .env.example lista variáveis sem valor no painel: {', '.join(miss[:15])}" + (" …" if len(miss) > 15 else "") + " (cadastre em Variáveis se a aplicação precisar)")
                    warn = True
                else:
                    log("✔ todas as variáveis do .env.example têm valor")
            if self.p.apps.note_needs(a, ctx, log):
                warn = True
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
    def _scan(self) -> None:
        a = self.app

        def scan(log) -> str | None:
            pol = self.policy
            df = self._dockerfile()
            log(f"política: {pol['preset']} · segredos={pol['secrets']} histórico={pol['history']} SAST={pol['sast']} SCA={pol['sca']} tags={pol['tags']}")
            res = self.p.security.run_scan(a, self.repo, pol, log, df)
            self.scan_result = res
            for n in res["notes"]:
                log(f"ℹ {n}")
            broken = [t for t in res["tools"] if t.startswith("⚠")]
            for t in res["tools"]:
                log(t if t in broken else f"ℹ {t}")
            if res["ignored"]:
                log(f"ℹ {res['ignored']} linha(s) ignorada(s) por comentário (nosec/nosemgrep) — conferir em revisão")
            fl = res["findings"]
            if self.app.get("preview_of"):          # previews: tags mutáveis só avisam
                pol = dict(pol, tags="warn" if pol["tags"] == "block" else pol["tags"])
            blocking, warns, waived = ds.evaluate(fl, pol, self.p.security.active_waivers(), a["preview_of"] or a["id"])     # uma cópia herda as exceções da aplicação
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
            return "warning" if (warns or waived or broken) else None
        self._stage("scan", scan)

    def _record_artifact(self, image, log) -> None:
        pol = self.policy
        if not pol["sbom"] and pol["attest"] == "off":
            return
        res = dict(self.scan_result or {"components": [], "summary": {}})
        source = "embutido"
        if not res["components"]:      # projeto sem lockfile: a lista vem da própria imagem
            res["components"], source = self._image_components(image)
        info = self.p.security.record_artifact(dict(self.dep, commit_sha=self.dep.get("commit_sha") or ""), self.app, image, self.image_id, res, source or "embutido")
        log(f"✔ SBOM CycloneDX com {info['components']} componente(s) (sha256 {info['sbom_sha256'][:12]}…) e atestado " + ("assinado" if info["signed"] else "SEM assinatura (cofre desligado)"))

    def _image_components(self, image) -> tuple[list[dict[str, Any]], Any]:
        raw, tool = self.engine.sbom_image(image)
        try:
            found = json.loads(raw).get("components", []) if raw else []
        except ValueError:
            found = []
        return [{"name": c["name"], "version": c.get("version", ""), "purl": c["purl"]} for c in found if c.get("name") and c.get("purl")], tool

    def _ci(self) -> None:
        """Porta de qualidade: só segue se o CI do GitHub/GitLab (checks, pipelines e status) do mesmo commit estiver verde."""
        def ci(log) -> str | None:
            state, detail = self.p.git.github_wait_ci(self.app, self.dep["commit_sha"] or "", log)
            if state == "skipped":
                return "skipped"
            if state != "success":
                raise StageFailed(detail)
            log(f"✔ {detail}")
            return None
        self._stage("ci", ci)
