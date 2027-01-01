"""Testes de cada aplicação: quantos a equipe quiser, do próprio repositório, de outro repositório ou prontos da Opsteira.

Aqui ficam o cadastro, a execução e o histórico. O container que roda o teste mora em enginetests.py, os prontos em testkinds.py e a
passagem pela pipeline em pipelinetests.py. As cópias de uma aplicação (ambiente de teste e prévias) usam os testes da original."""
import contextlib
import json
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import devsecops as ds, gitops, jobs, testdetect, testkinds, testreport
from .area import Area
from .enginetests import APP_HOST, TIMED_OUT
from .logs import get_logger
from .errors import whole

SOURCES = ("app", "git", "ready")
MOMENTS = ("before", "after", "manual")
MEMORY = ("512m", "1g", "2g", "4g")
KEEP_RUNS, HISTORY, LOG_KEEP, MAX_TESTS = 30, 15, 60000, 50
AT_ONCE = 2                     # testes ao mesmo tempo no computador todo: eles dividem o processador com as aplicações
OPEN = ("queued", "running")
GOOD = ("passed", "skipped")
EDITABLE = ("name", "source", "kind", "config", "image", "command", "dir", "repo_url", "branch", "token", "opens_app", "env_keys", "moment", "schedule", "blocking", "enabled", "locked", "minutes", "memory")
BLANK = {"name": "", "source": "app", "kind": "", "config": "{}", "image": "", "command": "", "dir": ".", "repo_url": "", "branch": "main", "token": "", "opens_app": 0, "env_keys": "[]", "moment": "before",
         "schedule": "", "blocking": 1, "enabled": 1, "locked": 0, "minutes": 15, "memory": "1g"}
IMAGE = re.compile(r"^[a-z0-9][A-Za-z0-9._/:@-]{0,199}$")
BRANCH = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]{0,79}$")
FOLDER = re.compile(r"^[A-Za-z0-9._@ -]+(/[A-Za-z0-9._@ -]+)*$")
VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
FOR_ORGS = ("id", "name", "kind_name", "moment", "schedule_text", "blocking", "last", "history")      # o resultado, nunca como o teste é feito
EXIT_NOTES = {TIMED_OUT: "passou do tempo máximo", -9: "faltou memória: aumente o limite do teste", 126: "o comando existe, mas não pode ser executado", 127: "comando não encontrado nesta imagem"}


@dataclass
class Place:
    """A versão testada e como chegar nela. Sem `url`, o teste só recebe o código."""
    app: dict
    sha: str = ""
    deployment: int | None = None
    url: str = ""              # visto pelo painel
    container: str = ""        # container a que o teste se liga, quando está neste computador
    why: str = ""              # por que não há endereço

    @property
    def inner(self):
        """O endereço visto de dentro do container do teste."""
        return f"http://{APP_HOST}:{self.app['container_port']}" if self.container else self.url


@dataclass
class Result:
    status: str
    note: str = ""
    cases: tuple = ()
    log: str = ""


class AppTestsMixin(Area):
    # ------------------------------------------------------------------ consultas
    def _tests_owner(self, a):
        return a["preview_of"] or a["id"]

    def _get_test(self, app_id, test_id):
        t = self.db.one("SELECT * FROM app_tests WHERE id=? AND app_id=?", (test_id, app_id))
        if not t:
            raise self.Error("teste não encontrado", 404)
        return t

    def tests_for(self, a, moment, opens=None) -> list[Any]:
        """Os testes ligados deste momento da publicação. `opens`: só os que abrem (ou não abrem) a aplicação."""
        rows = self.db.q("SELECT * FROM app_tests WHERE app_id=? AND enabled=1 AND moment=? ORDER BY id", (self._tests_owner(a), moment))
        return [t for t in rows if opens is None or bool(t["opens_app"]) == opens]

    def tests_after(self, a, trigger="") -> bool:
        """Esta publicação tem testes depois de ir ao ar? Voltar versão, escalar e promover usam uma imagem que já passou por eles."""
        return trigger not in ("rollback", "scale", "promote", "check") and bool(self.tests_for(a, "after"))

    def has_gate_test(self, app_id) -> bool:
        """Existe um teste ligado que barra a publicação antes de ela acontecer? É o que a regra obrigatória pede."""
        return bool(self.db.one("SELECT 1 FROM app_tests WHERE app_id=? AND enabled=1 AND blocking=1 AND moment='before'", (app_id,)))

    @staticmethod
    def _run_public(r) -> dict[str, Any]:
        return {**{k: r[k] for k in ("id", "status", "place", "deployment_id", "sha", "trigger", "actor", "started_at", "finished_at", "total", "failed", "skipped", "note")},
                "seconds": round((r["finished_at"] or time.time()) - r["started_at"], 1) if r["started_at"] else None}

    def _test_public(self, t, runs) -> dict[Any, Any]:
        out = {k: t[k] for k in ("id", "name", "source", "kind", "image", "command", "dir", "repo_url", "branch", "moment", "schedule", "minutes", "memory", "created_by")}
        out.update({k: bool(t[k]) for k in ("opens_app", "blocking", "enabled", "locked")})
        out.update(config=json.loads(t["config"]), env_keys=json.loads(t["env_keys"]), has_token=bool(t["token"]), schedule_text=jobs.describe(t["schedule"]) if t["schedule"] else "",
                   kind_name=testkinds.NAMES.get(t["kind"], ""), last=self._run_public(runs[0]) if runs else None, history=[self._run_public(r) for r in runs])
        return out

    def tests_overview(self, app_id, user=None) -> dict[str, Any]:
        """Tudo o que a aba Testes mostra, inclusive o teste que já mora na configuração da pipeline.
        Quem é de uma organização acompanha os resultados dos testes ligados; o comando, o repositório e as variáveis ficam com a equipe."""
        a = self.p.apps.get_app(app_id)
        if a["preview_of"]:
            raise self.Error("uma cópia usa os testes da aplicação original", 409)
        runs = {}
        for r in self.db.q("""SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY test_id ORDER BY id DESC) AS pos FROM test_runs WHERE app_id=?) WHERE pos<=? ORDER BY id DESC""", (app_id, HISTORY)):
            runs.setdefault(r["test_id"], []).append(r)
        steps = {**a, **self.p.deploys.default_steps(a)}
        tests = [self._test_public(t, runs.get(t["id"], [])) for t in self.db.q("SELECT * FROM app_tests WHERE app_id=? ORDER BY id", (app_id,))]
        if (user or {}).get("client_id") is not None:
            return {"tests": [{k: t[k] for k in FOR_ORGS} for t in tests if t["enabled"]], "pipeline_tests": bool(steps["test_command"])}
        return {"tests": tests, "idle": [t["name"] for t in self.idle_tests(a) or []],
                "pipeline": {"image": steps["test_image"] or "", "command": steps["test_command"] or ""}, "required": "tests" in self.p.deploys.locks_for(a), "has_page": a["kind"] in ("web", "compose"),
                "candidate": a["kind"] == "web", "test_env": bool(self.p.apps.test_env(app_id)), "published": bool(a["current_deployment_id"]), "variables": sorted(self.p.apps.effective_env(app_id)), "domain": a["domain"] or ""}

    def test_run_view(self, app_id, run_id, user=None) -> dict[str, Any]:
        """Um resultado com os casos e o log. Numa organização, o log do teste segue a regra do log da aplicação: só o perfil dev lê."""
        r = self.db.one("SELECT r.*, t.name FROM test_runs r JOIN app_tests t ON t.id=r.test_id WHERE r.id=? AND r.app_id=?", (run_id, app_id))
        if not r:
            raise self.Error("execução não encontrada", 404)
        user = user or {}
        text = r["log"] if user.get("client_id") is None or user["role"] == "dev" else None
        if r["status"] == "running" and text is not None:
            with contextlib.suppress(Exception):         # o container pode ainda não existir
                text = self.engine.test_log(self._test_box(run_id), 400) or text
        return {**self._run_public(r), "name": r["name"], "test_id": r["test_id"], "cases": json.loads(r["cases"]), "log": text}

    # ------------------------------------------------------------------ cadastro
    def _checked_test(self, a, d, old) -> dict[str, Any]:
        """Os campos do pedido conferidos, prontos para gravar. O que não veio fica como estava."""
        t = {**BLANK, **{k: old[k] for k in EDITABLE if old}, **{k: d[k] for k in EDITABLE if k in d and k not in ("config", "env_keys", "token")}}
        t["name"] = str(t["name"]).strip()
        if not 1 <= len(t["name"]) <= 60:
            raise self.Error("dê um nome ao teste, com até 60 letras")
        if t["source"] not in SOURCES or t["moment"] not in MOMENTS or t["memory"] not in MEMORY:
            raise self.Error("origem, momento ou memória do teste inválidos")
        for k in ("opens_app", "blocking", "enabled", "locked"):
            t[k] = int(bool(t[k]))
        try:
            t["minutes"] = int(t["minutes"])
        except (TypeError, ValueError):
            t["minutes"] = 0
        if not 1 <= t["minutes"] <= 60:
            raise self.Error("tempo máximo do teste: use de 1 a 60 minutos")
        t["schedule"] = self.validate_schedule(t["schedule"]) if str(t["schedule"] or "").strip() else ""
        self._ready_fields(t, d, old) if t["source"] == "ready" else self._code_fields(a, t, d, old)
        self._moment_rules(a, t)
        return t

    def _ready_fields(self, t, d, old) -> None:
        given = d.get("config", json.loads(old["config"]) if old and old["kind"] == t["kind"] else {})
        try:
            t["config"] = json.dumps(testkinds.clean_config(t["kind"], given), ensure_ascii=False)
        except testkinds.KindError as e:
            raise self.Error(str(e)) from None
        t.update(opens_app=1, image="", command="", dir=".", repo_url="", token="", env_keys="[]")

    def _code_fields(self, a, t, d, old) -> None:
        t.update(kind="", config="{}", image=str(t["image"]).strip(), command=str(t["command"]).replace("\r\n", "\n").strip(), dir=str(t["dir"] or ".").strip().strip("/") or ".")
        if not IMAGE.match(t["image"]):
            raise self.Error("imagem do teste inválida (ex.: node:22-alpine)")
        if not t["command"] or len(t["command"]) > 4000:
            raise self.Error("escreva o comando que roda o teste (ex.: npm ci && npm test), com até 4000 letras")
        if t["dir"] != "." and (not FOLDER.match(t["dir"]) or ".." in t["dir"].split("/")):
            raise self.Error("pasta do teste inválida: use um caminho dentro do repositório, como tests ou apps/web")
        keys = d.get("env_keys", json.loads(old["env_keys"]) if old else [])
        if not isinstance(keys, list) or not all(isinstance(k, str) and VARIABLE.match(k) for k in keys) or len(keys) > 60:
            raise self.Error("lista de variáveis do teste inválida")
        t["env_keys"] = json.dumps(sorted(set(keys)))
        if t["source"] == "app":
            if not a["repo_url"]:
                raise self.Error("esta aplicação não tem repositório; use um teste de outro repositório ou um pronto")
            t.update(repo_url="", token="")
            return
        t["repo_url"] = str(t["repo_url"]).strip()
        why = gitops.validate_repo_url(t["repo_url"], self.cfg.allow_local_repos)
        if why:
            raise self.Error(why)
        if not BRANCH.match(str(t["branch"])):
            raise self.Error("branch do repositório de testes inválida")
        if "token" in d:                 # vazio apaga; ausente mantém o guardado
            t["token"] = str(d["token"] or "").strip()
        elif old and old["repo_url"] != t["repo_url"]:
            t["token"] = ""              # token de um endereço nunca é enviado a outro

    def _moment_rules(self, a, t) -> None:
        if not t["opens_app"]:
            return
        if a["kind"] not in ("web", "compose"):
            raise self.Error("esta aplicação não abre uma página: use um teste que só precise do código")
        if a["kind"] == "compose" and t["moment"] == "before":
            raise self.Error("numa aplicação Docker Compose só há uma cópia no ar por vez: escolha «Depois de publicar» para um teste que abre a aplicação")

    def _test_guard(self, actor, t, d) -> None:
        """Teste travado: só administrador muda, desliga ou remove. O cadeado também é só dele."""
        if actor["role"] != "admin" and ((t and t["locked"]) or ("locked" in d and bool(d["locked"]) != bool(t and t["locked"]))):
            raise self.Error("este teste é obrigatório: só um administrador pode mudar" if t and t["locked"] else "só um administrador pode tornar um teste obrigatório", 403)

    def test_save(self, actor, app_id, d, test_id=None):
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        if a["preview_of"] or a["store_item"]:
            raise self.Error("os testes ficam na aplicação original" if a["preview_of"] else "aplicativos do catálogo não têm testes próprios", 409)
        old = self._get_test(app_id, test_id) if test_id else None
        self._test_guard(actor, old, d)
        t = self._checked_test(a, d, old)
        if self.db.one("SELECT 1 FROM app_tests WHERE app_id=? AND name=? COLLATE NOCASE AND id IS NOT ?", (app_id, t["name"], test_id)):
            raise self.Error("já existe um teste com esse nome nesta aplicação", 409)
        if not old and self.db.one("SELECT COUNT(*) AS n FROM app_tests WHERE app_id=?", (app_id,))["n"] >= MAX_TESTS:
            raise self.Error(f"cada aplicação guarda até {MAX_TESTS} testes", 409)
        row, now = {**t, "token": self.db.seal(t["token"]) if t["token"] else ""}, time.time()
        cols = list(EDITABLE)
        if old:
            self.db.x(f"UPDATE app_tests SET {','.join(c + '=?' for c in cols)}, updated_at=? WHERE id=?", (*(row[c] for c in cols), now, test_id))
        else:
            test_id = self.db.x(f"INSERT INTO app_tests(app_id,created_by,created_at,updated_at,{','.join(cols)}) VALUES(?,?,?,?,{','.join('?' * len(cols))})", (app_id, actor["username"], now, now, *(row[c] for c in cols)))  # nosec B608 - nomes fixos de EDITABLE
        self.db.audit(actor["username"], "teste.alterado" if old else "teste.criado", a["name"], t["name"])
        return test_id

    def test_remove(self, actor, app_id, test_id) -> None:
        self.require(actor, "dev")
        a, t = self.p.apps.get_app(app_id), self._get_test(app_id, test_id)
        self._test_guard(actor, t, {})
        if self.db.one("SELECT 1 FROM test_runs WHERE test_id=? AND status IN ('queued','running')", (test_id,)):
            raise self.Error("este teste está rodando; cancele ou espere terminar", 409)
        self._forget_tests([t])
        self.db.audit(actor["username"], "teste.removido", a["name"], t["name"])

    def _forget_tests(self, tests) -> None:
        for t in tests:
            self.db.x("DELETE FROM test_runs WHERE test_id=?", (t["id"],))
            self.db.x("DELETE FROM app_tests WHERE id=?", (t["id"],))
            self.p.monitoring.set_alert(self._test_alert(t), False)
            shutil.rmtree(self._test_repo(t), ignore_errors=True)

    # ------------------------------------------------------------------ procurar testes num repositório
    def tests_found(self, actor, app_id, d) -> dict[str, Any]:
        """Sugestões prontas para salvar: do repositório da aplicação ou de outro endereço, sem rodar nada."""
        self.require(actor, "dev")
        a, url = self.p.apps.get_app(app_id), str(d.get("repo_url") or "").strip()
        try:
            if not url:
                with tempfile.TemporaryDirectory(prefix="tb-tests-") as tmp:
                    dest = self.p.deploys._repo_dir(a)
                    if not (dest / ".git").exists():      # ainda não publicou nenhuma vez
                        dest = Path(tmp) / "repo"
                        gitops.clone_shallow(self.p.git.repo_of(a), self.p.git.clone_token(a), a["branch"], dest)
                    return {"found": testdetect.detect(dest)}
            why = gitops.validate_repo_url(url, self.cfg.allow_local_repos)
            branch = str(d.get("branch") or "").strip()
            if why or (branch and not BRANCH.match(branch)):
                raise self.Error(why or "branch inválida")
            old = self._get_test(app_id, whole(d["id"], "teste")) if d.get("id") else None
            token = str(d.get("token") or "") or (old["token"] if old and old["repo_url"] == url else "")
            default, branches = gitops.remote_branches(url, token)
            branch = branch if branch in branches else default
            with tempfile.TemporaryDirectory(prefix="tb-tests-") as tmp:
                gitops.clone_shallow(url, token, branch, Path(tmp) / "repo")
                return {"found": testdetect.detect(Path(tmp) / "repo"), "branch": branch, "branches": branches[:200]}
        except gitops.GitError as e:
            raise self.Error(f"não foi possível ler o repositório: {e}", 502) from None

    # ------------------------------------------------------------------ onde o teste roda
    def _place_at(self, a, pl, sha, dep_id) -> Place:
        """O endereço de uma réplica no ar. Num cluster só se chega pelo domínio."""
        if pl.get("k8s"):
            return Place(a, sha, dep_id, url=f"https://{a['domain']}" if a["domain"] else "", why="" if a["domain"] else "num cluster Kubernetes, o teste precisa de um domínio para abrir a aplicação")
        return Place(a, sha, dep_id, url=f"http://{pl['host']}:{pl['port']}", container="" if pl["server"] else pl["name"])

    def _live_place(self, a, t) -> Place:
        """A versão que está no ar. Um teste escrito pela equipe que abre a aplicação pode criar dados: havendo ambiente de teste, é lá que ele roda;
        os prontos só leem páginas e conferem a produção. Quem só precisa do código usa, na falta de uma versão, o último commit da branch."""
        opens = t["opens_app"]
        if opens and t["source"] != "ready":
            env = self.p.apps.test_env(a["id"])
            a = env if env and env["current_deployment_id"] else a
        dep = self.db.one("SELECT id, commit_sha FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        if opens and not dep:
            raise self.Error("publique a aplicação antes: este teste precisa dela no ar", 409)
        if opens:
            return self._place_at(a, self.p.machines.placements(a, persist=False)[0][0], dep["commit_sha"], dep["id"])      # type: ignore[index]
        return Place(a, dep["commit_sha"] if dep else "", dep["id"] if dep else None)

    # ------------------------------------------------------------------ execução
    @staticmethod
    def _test_box(run_id) -> str:
        return f"tb-testes-{run_id}"

    @staticmethod
    def _test_alert(t) -> str:
        return f"test.failed:{t['app_id']}:{t['id']}"

    def _test_repo(self, t):
        return self.cfg.data_dir / "tests" / str(t["id"])

    def tests_init(self) -> None:
        """Ao ligar o painel: o que ficou pela metade é encerrado, e os containers que sobraram saem."""
        self._test_slots, self._test_stops, self._test_git, self._idle_seen = threading.BoundedSemaphore(AT_ONCE), {}, threading.Lock(), {}
        if self.p.owns_work and self.db.one("SELECT 1 FROM test_runs WHERE status IN ('queued','running')"):
            self.db.x("UPDATE test_runs SET status='error', note='o painel reiniciou no meio do teste', finished_at=? WHERE status IN ('queued','running')", (time.time(),))
            threading.Thread(target=self.engine.clean_tests, daemon=True, name="limpa-testes").start()

    def _new_run(self, t, place, trigger, actor) -> int:
        rid = self.db.x("INSERT INTO test_runs(test_id,app_id,place,deployment_id,sha,trigger,status,actor,started_at) VALUES(?,?,?,?,?,?,'queued',?,?)",
                        (t["id"], t["app_id"], "preview" if place.app["preview_of"] and not place.app["environment"] else place.app["environment"] or "", place.deployment, place.sha, trigger, actor, time.time()))
        self._test_stops[rid] = threading.Event()
        return rid

    def start_test(self, actor, app_id, test_id, trigger="manual") -> int:
        """Roda um teste agora, contra a versão que está no ar. Devolve o número da execução."""
        a, t = self.p.apps.get_app(app_id), self._get_test(app_id, test_id)
        with self.p._mu:
            if self.db.one("SELECT 1 FROM test_runs WHERE test_id=? AND trigger!='pipeline' AND status IN ('queued','running')", (test_id,)):
                raise self.Error("este teste já está rodando", 409)
            rid = self._new_run(t, self._live_place(a, t), trigger, actor)
        threading.Thread(target=self._test_job, args=(t, app_id, rid, trigger), daemon=True, name=f"test-{rid}").start()
        return rid

    def start_tests(self, actor, app_id) -> dict[str, Any]:
        """Roda todos os ligados. Os que não podem rodar agora voltam com o motivo."""
        self.require(actor, "dev")
        out = {"runs": [], "skipped": []}
        for t in self.db.q("SELECT id,name FROM app_tests WHERE app_id=? AND enabled=1 ORDER BY id", (app_id,)):
            try:
                out["runs"].append(self.start_test(actor["username"], app_id, t["id"]))
            except self.Error as e:
                out["skipped"].append(f"{t['name']}: {e}")
        return out

    def _test_job(self, t, app_id, rid, trigger) -> None:
        stop = self._test_stops[rid]
        while app_id in self.p.deploys.busy_apps() and not stop.is_set() and not self.p.stop_flag.wait(1):
            pass                                  # no meio de uma publicação os containers estão sendo trocados
        run = self._run_test(t, lambda: self._live_place(self.p.apps.get_app(app_id), t), rid)
        bad = run["status"] in ("failed", "error")
        if trigger == "schedule" or not bad:
            app = self.p.apps.get_app(app_id)
            self.p.monitoring.set_alert(self._test_alert(t), bad, "warning", f"Teste {t['name']} de {app['name']} falhou", run["note"] or "veja o resultado na aba Testes", "test.failed", "alert.resolved")

    def _run_test(self, t, place, rid):
        """Espera a vez, roda e grava. `place` pode ser uma função, para olhar a versão no ar só quando a vez chegar. Devolve a linha gravada."""
        stop = self._test_stops[rid]
        try:
            while not self._test_slots.acquire(timeout=0.5):
                if stop.is_set():
                    return self._close_run(t, rid, Result("canceled"))
            try:
                self.db.x("UPDATE test_runs SET status='running', started_at=? WHERE id=?", (time.time(), rid))
                res = self._perform(t, place() if callable(place) else place, rid, stop) if not stop.is_set() else Result("canceled")
            except (self.Error, gitops.GitError) as e:
                res = Result("error", str(e))
            except Exception as e:  # noqa: BLE001 - o teste nunca fica «rodando» para sempre
                get_logger(self.cfg.logs_dir, "panel").exception("teste %s", t["id"])
                res = Result("error", f"erro inesperado: {e}")
            finally:
                self._test_slots.release()
            if stop.is_set():
                res = Result("canceled", "", res.cases, res.log)
            return self._close_run(t, rid, res)
        finally:
            self._test_stops.pop(rid, None)

    def _close_run(self, t, rid, res):
        sums = testreport.totals(res.cases)
        self.db.x("UPDATE test_runs SET status=?, finished_at=?, note=?, log=?, cases=?, total=?, failed=?, skipped=? WHERE id=?",
                  (res.status, time.time(), res.note[:500], res.log[-LOG_KEEP:], json.dumps(list(res.cases)[:testreport.MAX_CASES], ensure_ascii=False), sums["total"], sums["failed"], sums["skipped"], rid))
        self.db.x("DELETE FROM test_runs WHERE test_id=? AND status NOT IN ('queued','running') AND id NOT IN (SELECT id FROM test_runs WHERE test_id=? ORDER BY id DESC LIMIT ?)", (t["id"], t["id"], KEEP_RUNS))
        return self.db.one("SELECT * FROM test_runs WHERE id=?", (rid,))

    def test_cancel(self, actor, app_id, run_id) -> None:
        self.require(actor, "dev")
        r = self.db.one("SELECT * FROM test_runs WHERE id=? AND app_id=?", (run_id, app_id))
        stop = self._test_stops.get(run_id)
        if not r or not stop or r["status"] not in OPEN:
            raise self.Error("esta execução já terminou", 409)
        stop.set()
        self.engine.stop_test(self._test_box(run_id))

    def tests_stop(self, dep_id) -> None:
        """A publicação foi cancelada: os testes dela param junto."""
        for r in self.db.q("SELECT id FROM test_runs WHERE deployment_id=? AND status IN ('queued','running')", (dep_id,)):
            stop = self._test_stops.get(r["id"])
            if stop:
                stop.set()
                self.engine.stop_test(self._test_box(r["id"]))

    def _perform(self, t, place, rid, stop) -> Result:
        if t["opens_app"] and not place.url:
            return Result("skipped", place.why or "a aplicação não está no ar")
        if t["source"] == "ready" and t["kind"] != "browser":
            return self._perform_ready(t, place, stop)
        return self._perform_boxed(t, place, rid)

    def _perform_ready(self, t, place, stop) -> Result:
        lines = []
        cases = testkinds.run(t["kind"], testkinds.Check(place.url, json.loads(t["config"]), place.app["domain"] or "", lines.append, stop))
        cases.sort(key=lambda c: c["status"] != testreport.FAILED)
        bad = [c for c in cases if c["status"] == testreport.FAILED]
        status = "failed" if bad else "skipped" if cases and all(c["status"] == testreport.SKIPPED for c in cases) else "passed"
        return Result(status, cases[0]["message"] if status != "passed" else "", tuple(cases), "\n".join(str(x) for x in lines))

    def _perform_boxed(self, t, place, rid) -> Result:
        """Teste em container: leva uma cópia do código, só as variáveis escolhidas e nenhum acesso às pastas do painel."""
        said, code, secret = [], [], {}
        env = {"CI": "true", "COMMIT_SHA": place.sha}
        if t["opens_app"]:
            env["TEST_URL"] = place.inner
        image, command = t["image"], t["command"]
        try:
            if t["source"] == "ready":
                image, command, extra, tar = testkinds.browser_job(json.loads(t["config"]))
                code.append(tar)
                env.update(extra)
            else:
                code += self._test_code(t, place, env)
                keys = set(json.loads(t["env_keys"]))
                secret = {k: v for k, v in self.p.vaults.runtime_env(place.app["id"], said.append, fresh=False).items() if k in keys} if keys else {}
            self.ensure_test_image(image, said.append)
            workdir = "/src" if t["dir"] in ("", ".") else f"/src/{t['dir']}"
            rc, out, files = self.engine.run_isolated(self._test_box(rid), image, command, {**secret, **env}, code, workdir, t["memory"], t["minutes"] * 60, join=place.container if t["opens_app"] else "", cache=place.app["slug"])
        finally:
            for tar in code:
                tar.close()
        for v in sorted((v for v in secret.values() if len(v) >= 6), key=len, reverse=True):
            out = out.replace(v, "***")
        text = "\n".join([*said, f"$ {command}" if t["source"] != "ready" else "", out]).strip()
        cases = testreport.from_junit(files) or testreport.from_log(out)
        cases.sort(key=lambda c: c["status"] != testreport.FAILED)
        if rc == 125:
            return Result("error", (out.strip().splitlines() or ["o teste não começou"])[-1][:300], (), text)
        bad = rc != 0 or (files and any(c["status"] == testreport.FAILED for c in cases))
        return Result("failed" if bad else "passed", (EXIT_NOTES.get(rc) or ("" if cases else f"o comando terminou com o código {rc}")) if bad else "", tuple(cases), text)

    def _test_code(self, t, place, env) -> list[Any]:
        """Os arquivos que o teste recebe. O da aplicação vai em /src; num teste de outro repositório, ele vai em /src e a aplicação em /app."""
        own = self._app_code(place, "src" if t["source"] == "app" else "app", needed=t["source"] == "app")
        if t["source"] == "app":
            return own
        with self._test_git:                      # a cópia do repositório de testes é uma só: duas execuções não a atualizam ao mesmo tempo
            info = gitops.sync(t["repo_url"], t["token"], t["branch"], self._test_repo(t))
            tar = gitops.pack(self._test_repo(t), info["sha"], "src")
        if own:
            env["APP_DIR"] = "/app"
        return [tar, *own]

    def _app_code(self, place, prefix, needed) -> list[Any]:
        """O código da versão testada. Falta no clone quando a aplicação nunca publicou ou recebeu a versão promovida do ambiente de teste."""
        a, dest = place.app, self.p.deploys._repo_dir(place.app)
        if not a["repo_url"]:
            return []
        try:
            return [gitops.pack(dest, gitops.ensure_commit(self.p.git.repo_of(a), self.p.git.clone_token(a), a["branch"], dest, place.sha), prefix)]
        except gitops.GitError:
            if needed:
                raise
            return []

    def ensure_test_image(self, ref, log) -> None:
        """Baixa a imagem do teste se faltar, com o login do registry e a proteção contra o limite do Docker Hub."""
        with self.p.security.registry_scope(hosts={ds.parse_ref(ref)["registry"]}) as (cfg, _errs):
            log(f"imagem de teste {ref}: {self.p.security.ensure_base_image(ref, cfg, log, engine=self.engine)}")

    # ------------------------------------------------------------------ vários de uma vez (pipeline)
    def run_tests_in(self, tests, place, log) -> tuple[list[Any], list[Any]]:
        """Roda os testes contra um lugar, dois de cada vez, e escreve o resultado de cada um. Devolve (nomes que barram, nomes que só avisam)."""
        ids = {t["id"]: self._new_run(t, place, "pipeline", "pipeline") for t in tests}
        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            runs = list(pool.map(lambda t: self._run_test(t, place, ids[t["id"]]), tests))
        stops, warns = [], []
        for t, r in zip(tests, runs):
            ok = r["status"] in GOOD
            log(f"{'ℹ' if r['status'] == 'skipped' else '✔' if ok else '✘' if t['blocking'] else '⚠'} {t['name']}: {self.test_summary(r)}")
            for c in [c for c in json.loads(r["cases"]) if c["status"] == testreport.FAILED][:10]:
                log(f"    {c['name']}" + (f": {c['message'].splitlines()[0][:300]}" if c["message"] else ""))
            if not ok and not r["total"]:
                log("\n".join("    " + x for x in r["log"].splitlines()[-25:]))
            if not ok:
                (stops if t["blocking"] else warns).append(t["name"])
        return stops, warns

    @staticmethod
    def test_summary(r) -> str:
        """«42 passaram em 12 s», «2 de 42 falharam em 12 s», ou o motivo."""
        took = (r["finished_at"] or 0) - (r["started_at"] or 0)
        spent = " em menos de 1 s" if took < 1 else f" em {took:.0f} s"
        if r["status"] == "skipped":
            return "não se aplica: " + (r["note"] or "nada a testar")
        if r["status"] == "canceled":
            return "cancelado"
        if r["failed"]:
            return f"{r['failed']} de {r['total']} falharam{spent}" if r["total"] > 1 else "falhou" + spent
        if r["status"] != "passed":
            return (r["note"] or "falhou") + ("" if r["status"] == "error" else spent)
        done = r["total"] - r["skipped"]
        return (f"{done} passaram" if done > 1 else "passou") + spent

    # ------------------------------------------------------------------ agenda
    def tests_tick(self, now=None) -> list[Any]:
        """Dispara os testes cujo minuto chegou, uma vez por minuto."""
        t = (now or datetime.now(self._tz())).replace(second=0, microsecond=0)
        stamp, fired = t.strftime("%Y-%m-%d %H:%M"), []
        for row in self.db.q("SELECT id,app_id,schedule FROM app_tests WHERE schedule!='' AND enabled=1 AND last_fire!=? AND app_id NOT IN (SELECT id FROM apps WHERE stopped_at IS NOT NULL)", (stamp,)):
            with contextlib.suppress(jobs.CronError):
                if jobs.matches(jobs.parse(row["schedule"]), t):
                    self.db.x("UPDATE app_tests SET last_fire=? WHERE id=?", (stamp, row["id"]))
                    with contextlib.suppress(self.Error):        # ainda rodando, ou a aplicação nunca foi publicada
                        fired.append(self.start_test("agenda", row["app_id"], row["id"], "schedule"))
        return fired
