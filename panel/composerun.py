"""Pipeline de uma aplicação Docker Compose: os mesmos estágios das outras, com vários serviços em vez de um container."""
import shutil
from pathlib import Path
from typing import Any

from . import compose, devsecops as ds, security, stackdetect
from .composeapp import rel
from .pipeline import Run, StageFailed, http_get, wait_healthy


class ComposeRun(Run):
    plan: Any = None

    def _finish(self, status, note="") -> None:
        super()._finish(status, note)
        self.p.apps.compose_prune(self.p.apps.get_app(self.app["id"]))

    def _strategy(self) -> str:
        return "rolling"

    def _try(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except (compose.ComposeError, self.p.Error) as e:
            if isinstance(e, compose.ComposeError) and len(e.problems) > 1:
                raise StageFailed("o compose precisa de ajustes:\n" + "\n".join("  • " + x for x in e.problems)) from None
            raise StageFailed(str(e)) from None

    # ------------------------------------------------------------ antes de construir
    def _preflight(self) -> None:
        def preflight(log) -> str | None:
            a = self.app
            ok, ver = self.engine.available()
            if not ok:
                raise StageFailed(f"o Docker deste computador não está acessível ({ver or 'sem resposta'}); nada foi construído")
            ver = self.engine.compose_version()
            if not ver:
                raise StageFailed("o plugin Docker Compose não está instalado neste computador (no Ubuntu: sudo apt install docker-compose-v2)")
            free = shutil.disk_usage(self.cfg.data_dir).free / 1e9
            if free < 0.5:
                raise StageFailed(f"pouco espaço em disco ({free:.1f} GB livres); o build falharia no meio")
            folder = (self.repo / a["context_dir"]).resolve()
            if not compose.inside(self.repo, folder):
                raise StageFailed("a pasta configurada fica fora do repositório")
            found = self._try(compose.find_file, folder, a["compose_file"])
            if not compose.inside(self.repo, found):
                raise StageFailed("o arquivo do Compose é um atalho para fora do repositório")
            self.file = str(found.relative_to(self.repo.resolve()))
            log(f"✔ {self.file} encontrado · Docker Compose {ver}")
            self.image = f"tb/{self.slug}:{self.id}-{self.sha7}"
            self.src = self._try(self.p.apps.compose_snapshot, a, self.id, self.repo)
            self.plan = plan = self._try(self.p.apps.compose_resolve, a, self.id, self.image, self.env(), file=self.file, adopt=True)
            if plan["port"] != a["container_port"] and self.dep["trigger"] != "check":
                self.db.x("UPDATE apps SET container_port=? WHERE id=?", (plan["port"], a["id"]))
                self.db.x("UPDATE deployments SET snapshot=json_set(snapshot,'$.container_port',?) WHERE id=?", (plan["port"], self.id))
                log(f"ℹ a porta da aplicação passou de {a['container_port']} para {plan['port']}, como está no compose")
            self.app = dict(self.app, container_port=plan["port"])
            log(f"✔ {len(plan['services'])} serviço(s): " + ", ".join(s["name"] + (" (principal)" if s["main"] else " (roda uma vez)" if s["once"] else "") for s in plan["services"]))
            for n in plan["notes"]:
                log("ℹ " + n)
            for w in plan["warnings"]:
                log("⚠ " + w + (" (cadastre em Variáveis, se o serviço precisar)" if "variable is not set" in w else ""))
            self._base_images(log)
            return "warning" if plan["warnings"] else None
        self._stage("preflight", preflight)

    def _base_images(self, log) -> None:
        """Baixa o que o compose usa pronto e o que os Dockerfiles usam de base, obedecendo à política de imagens."""
        refs = {}
        for name, img in self.plan["pulls"].items():
            self._try(self.p.security.image_policy_gate, img, self.app)
            self._try(self.p.security.own_images_gate, img, self.app)
            refs.setdefault(img, f"serviço {name}")
        for name, b in self.plan["builds"].items():
            df = Path(b["dockerfile"])
            stack = stackdetect.ensure_dockerfile(Path(b["context"]), df.name, self.app["container_port"], self.app["health_path"], web=name == self.plan["main"], recipes=self.p.system.recipes()) if not df.is_file() and Path(b["context"]).is_dir() else None
            if stack:
                log(f"✔ serviço {name}: sem Dockerfile; detectei {stack.name} e gerei um para este build")
            if not df.is_file():
                raise StageFailed(f"serviço {name}: Dockerfile não encontrado e não reconheci a tecnologia da pasta")
            self._try(self.p.security.own_images_gate, df.read_text(errors="replace"), self.app)
            for r in ds.dockerfile_refs(df)[0]:
                refs.setdefault(r["ref"], f"base do serviço {name}")
        with self.p.security.registry_scope(hosts={ds.parse_ref(r)["registry"] for r in refs}) as (cfg, errs):
            for e in errs:
                raise StageFailed(e)
            fresh = self._fresh_base()
            for ref, why in refs.items():
                log(f"✔ imagem {ref} ({why}): {self._try(self.p.security.ensure_base_image, ref, cfg, log, engine=self.engine, fresh=fresh)}")

    def _dockerfiles(self) -> list[Path]:
        return [Path(b["dockerfile"]) for b in self.plan["builds"].values()]

    def _dockerfile(self):
        b = self.plan["builds"].get(self.plan["main"]) or next(iter(self.plan["builds"].values()), None)
        return Path(b["dockerfile"]) if b else self.repo / "Dockerfile"

    # ------------------------------------------------------------ construir e conferir
    def _build(self, image) -> None:
        plan = self.plan

        def build(log) -> None:
            hosts = {ds.parse_ref(r["ref"])["registry"] for b in plan["builds"].values() for r in ds.dockerfile_refs(Path(b["dockerfile"]))[0]}
            built = []
            with self.p.security.registry_scope(hosts=hosts) as (cfg, errs):
                for e in errs:
                    raise StageFailed(e)
                for name, b in plan["builds"].items():
                    ref = plan["doc"]["services"][name]["image"]
                    log(f"— construindo {name} (pasta {rel(b['context'], self.src)})")
                    ok, out = self.maker.build(ref, Path(b["context"]), Path(b["dockerfile"]), {"APP_VERSION": self.sha7, **b["args"]}, config=cfg, target=b["target"])
                    log(out)
                    if not ok:
                        raise StageFailed(f"build do serviço {name} falhou")
                    built.append(ref)
            pulled = plan["pulls"].get(plan["main"])
            if pulled:      # serviço principal com imagem pronta: a etiqueta da versão permite voltar mesmo se a original mudar
                if not self.engine.tag(pulled, image):
                    raise StageFailed(f"não foi possível guardar a versão da imagem {pulled}")
                built.append(image)
                log(f"serviço principal usa a imagem pronta {pulled}; guardada como {image}")
            self.image_id = self.engine.image_id(image)
            images = built + [r for n, r in plan["pulls"].items() if n != plan["main"]]
            self.p.apps.compose_save_meta(self.app, self.id, {"file": self.file, "main": plan["main"], "port": plan["port"], "images": images, "copies": plan["copies"], "volumes": plan["volumes"]})
            self.db.x("UPDATE deployments SET image=? WHERE id=?", (image, self.id))
            log(f"✔ {len(plan['builds'])} imagem(ns) construída(s), {len(plan['pulls'])} pronta(s)")
        self._stage("build", build)

    def _security(self, image) -> None:
        def sec(log) -> str | None:
            warn = False
            for name, b in self.plan["builds"].items():
                for level, msg in security.lint_dockerfile(Path(b["dockerfile"])):
                    log(f"{'⚠' if level == 'aviso' else '✘'} {name}: {msg}")
                    warn = warn or level == "aviso"
            log("✔ o compose não pede acesso ao servidor (privilégios, pastas, rede e dispositivos conferidos)")
            warn = self._scan_cves({n: s["image"] for n, s in self.plan["doc"]["services"].items()}, log, ready=self.plan["pulls"]) or warn
            if self.dep["trigger"] != "check":
                self._record_artifact(image, log)
            return "warning" if warn else None
        self._stage("security", sec)

    # ------------------------------------------------------------ publicar
    def _candidate(self, image) -> None:
        self._skip("candidate", "Docker Compose: os serviços dividem volumes e bancos, então duas cópias ao mesmo tempo poderiam estragar os dados. "
                                "A versão nova é conferida logo depois de subir; se falhar, a anterior volta sozinha")

    def _deploy_and_smoke(self, image) -> None:
        a = self.app
        pl = self._placements()[0]

        def deploy(log) -> None:
            self._gate(image, self.engine, log, "deploy")
            why = self.p.apps.compose_missing(a, image)
            if why:
                raise StageFailed(why)
            self.touched.append(pl)
            log("aplicando o compose: só os serviços que mudaram são recriados")
            try:
                plan = self.p.apps.compose_apply(a, image, self.env(), log)
            except self.p.Error as e:
                self._service_logs(log)
                raise StageFailed(str(e)) from None
            ok, msg = self.p.apps.compose_wait(a, plan["services"], max(self.p.apps.start_seconds(a), 5), log)
            if ok and not wait_healthy(pl["port"], a["health_path"], self.p.apps.start_seconds(a), log, ok=lambda st: self.p.apps.code_ok(a, st)):
                ok, msg = False, f"o serviço principal não respondeu em {a['health_path']}"
            if not ok:
                self._service_logs(log)
                raise StageFailed(msg)
            log(f"✔ no ar: {msg}")
            self.p.apps.compose_sync_volumes(a, plan["volumes"])
        self._stage("deploy", deploy)

        def smoke(log) -> None:
            st, _, ms = http_get(pl["port"], a["health_path"])
            if not self.p.apps.code_ok(a, st):
                raise StageFailed(f"conferência falhou: {a['health_path']} devolveu {st or 'nada'}")
            log(f"✔ {a['health_path']} respondeu {st} em {ms:.0f} ms")
            ok, msg = self.p.apps.compose_wait(a, self._services(), 5)
            if not ok:
                raise StageFailed(msg)
            log(f"✔ serviços: {msg}")
        self._stage("smoke", smoke)
        self._after_tests(pl)
        self._now_live()
        self._finish("success")
        self.p.machines.sync_proxy()

    def _services(self):
        return self.p.apps.app_view(self.p.apps.get_app(self.app["id"]))["compose_services"]

    def _service_logs(self, log) -> None:
        """Mostra o fim do log de quem não ficou bem: é onde está a causa."""
        for r in self.engine.compose_ps(compose.project(self.slug)):
            if r["state"] != "running" or r["health"] == "unhealthy" or r["name"] == f"tb-{self.slug}":
                log(f"===== {r['service']} ({r['state']}) =====\n{self.engine.logs(r['name'], 30)}")

    def _restore(self) -> tuple[int, int, str]:
        prev = self.prev["image"] if self.prev else ""
        if not prev:
            self.engine.compose_down(compose.project(self.slug))
            self.db.x("UPDATE apps SET compose_services='' WHERE id=?", (self.app["id"],))
            return 0, 1, ""
        try:
            plan = self.p.apps.compose_apply(self.app, prev, {**self.env(), **self.p.apps.version_env(self.prev)})
            ok, msg = self.p.apps.compose_wait(self.app, plan["services"], self.p.apps.start_seconds(self.app))
        except self.p.Error as e:
            ok, msg = False, str(e)
        return (1, 1, "") if ok else (0, 1, f" · {msg}")


