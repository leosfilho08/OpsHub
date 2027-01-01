"""Ambiente de teste: a versão nova vai primeiro para uma cópia da aplicação e, com um botão, a mesma imagem segue para a produção.

O ambiente de teste é uma aplicação filha (`environment='test'`, `preview_of` = a de produção), com endereço, variáveis, bancos e volumes próprios.
O pipeline é sempre o da produção: `test_env_follow` copia os ajustes antes de cada publicação, então não existem duas configurações para manter.
Enquanto ele existe, os pushes publicam no teste. Com `apps.test_gate` ligado, a produção só recebe o que foi promovido (ou o que um administrador publicar direto).
"""
import json
from typing import Any

from . import gitops
from .area import Area
from .dbengines import DB_ENGINES, ENGINE_NAMES
from .pipedefaults import STEPS
from .previews import BOT, DB_URL

TEST = "test"
# o que o teste copia da produção antes de cada publicação
FOLLOWED = ("repo_url", "git_token", "git_account", "context_dir", "dockerfile", "container_port", "health_path", "kind", "run_command", "test_image", "test_command", "custom_stages",
            "pipeline_toml", "trivy", "trivy_block", "sec_policy", "require_ci", "release_command", "auto_deploy")
OWN = ("branch", "domain", "memory", "cpus")            # o que cada ambiente tem de seu
PRODUCTION_ONLY = ("require_approval", "backup_before_deploy", "memory", "cpus")   # ajustes do opsteira.toml que não valem no teste
KINDS = ("web", "worker")
STATE_CHECK = {"live": ("ok", "O ambiente de teste está no ar e saudável", ""),
               "checking": ("warn", "O ambiente de teste ainda não foi medido", "A primeira leitura sai em até 15 segundos."),
               "down": ("fail", "O ambiente de teste não está respondendo", "Veja os logs dele antes de levar esta versão para a produção.")}


class EnvironmentsMixin(Area):
    def test_env(self, app_id):
        """A linha do ambiente de teste desta aplicação, ou None."""
        return self.db.one("SELECT * FROM apps WHERE preview_of=? AND environment=?", (app_id, TEST))

    @staticmethod
    def _test_env_refusal(a) -> str:
        if a["environment"] == TEST or a["preview_of"]:
            return "Uma cópia não pode ter o próprio ambiente de teste."
        if a["store_item"]:
            return "Um aplicativo do catálogo vem pronto: não há código novo para testar antes."
        if a["kind"] == "cron":
            return "Numa tarefa agendada, a cópia rodaria o mesmo trabalho duas vezes. Use “Validar sem publicar” na aba Versões."
        if a["kind"] not in KINDS:
            return "Ainda não vale para Docker Compose: cada serviço tem a própria imagem. Use “Validar sem publicar” na aba Versões."
        return ""

    # ------------------------------------------------------------------ tela
    def environments_view(self, actor, app_id) -> dict[str, Any]:
        a = self.get_app(app_id)
        if a["environment"] == TEST:
            a = self.get_app(a["preview_of"])
        t, reason = self.test_env(a["id"]), self._test_env_refusal(a)
        out = {"app_id": a["id"], "available": not reason, "reason": reason, "gate": bool(a["test_gate"]), "production": self._env_card(a), "test": None, "plan": None,
               "suggested": {"branch": a["branch"], "memory": a["memory"], "cpus": a["cpus"], "db": self._linked_engine(a["id"])}}
        if t:
            db = self.db.one("SELECT name FROM databases WHERE id=?", (t["preview_db"],)) if t["preview_db"] else None
            out["test"] = {**self._env_card(t), **{k: t[k] for k in OWN}, "database": (db or {}).get("name", "")}
            out["plan"] = self.promote_plan(a["id"])
            here, there = set(self.effective_env(a["id"])), set(self.effective_env(t["id"]))
            out["vars"] = {"only_production": sorted(here - there), "only_test": sorted(there - here)}
        return out

    def _env_card(self, a) -> dict[str, Any]:
        v = self.app_view(a, full=False)
        cur = self.db.one("SELECT id,commit_sha,commit_msg,commit_author,finished_at,promoted_from FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        if cur:
            st = self.p.deploys._stage_status(cur["id"])
            cur.update(tests=st.get("test", "skipped"), security=st.get("security", "skipped"))
        return {**{k: v[k] for k in ("id", "name", "state", "url", "branch", "replicas", "running_pipeline", "last_deployment")}, "domain_url": v.get("domain_url", ""), "access_user": v["access_user"], "kind": a["kind"], "current": cur}

    def _linked_engine(self, app_id):
        r = self.db.one("SELECT d.engine FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=? ORDER BY d.id LIMIT 1", (app_id,))
        return r["engine"] if r else ""

    def test_env_link(self, a, t) -> dict[str, Any] | None:
        """Resumo para a página da aplicação: o ambiente de teste dela (`t`) e se há versão testada esperando."""
        if not t:
            return None
        cur = t["current_deployment_id"]
        return {"id": t["id"], "gate": bool(a["test_gate"]), "waiting": bool(cur) and not self._in_production(a, cur)}

    def _in_production(self, a, test_dep_id) -> bool:
        """A produção está rodando a imagem desta publicação do teste? Vale também para uma volta de versão, que reusa a imagem."""
        cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        return bool(cur and cur["image"] and self.db.one("SELECT 1 FROM deployments WHERE app_id=? AND promoted_from=? AND image=?", (a["id"], test_dep_id, cur["image"])))

    # ------------------------------------------------------------------ criar, ajustar e remover
    def test_env_create(self, actor, app_id, d) -> dict[str, Any]:
        """Cria a cópia e já publica nela. Devolve o id, a publicação iniciada e as variáveis que ficaram de fora."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        reason = self._test_env_refusal(a)
        if reason:
            raise self.Error(reason, 409)
        if self.test_env(app_id):
            raise self.Error("esta aplicação já tem um ambiente de teste", 409)
        engine = str(d.get("db") or "")
        if engine and engine not in DB_ENGINES:
            raise self.Error(f"banco do teste: vazio ou um destes: {ENGINE_NAMES}")
        own = {**{k: a[k] for k in OWN if k != "domain"}, **{k: d[k] for k in OWN if d.get(k)}}
        name = self._free_name(a["slug"])
        tid = self.create_app(actor, {**{k: a[k] for k in FOLLOWED if k not in ("custom_stages", "sec_policy", "pipeline_toml")}, **own, "name": name, "pipeline_follow": False})
        self.db.x("UPDATE apps SET environment=?, preview_of=?, client_id=?, last_seen_sha=? WHERE id=?", (TEST, app_id, a["client_id"], a["last_seen_sha"], tid))
        try:
            self.test_env_follow(self.get_app(tid))
            for v in self.volumes(app_id):
                self.db.x("INSERT INTO app_volumes(app_id,name,path) VALUES(?,?,?)", (tid, v["name"], v["path"]))
            skipped = self._copy_vars(app_id, tid) if d.get("copy_env", True) else []
            if engine:
                self._test_database(actor, tid, name, engine)
        except Exception:
            self._drop_copy(self.get_app(tid))
            raise
        self.db.x("UPDATE apps SET test_gate=? WHERE id=?", (0 if d.get("gate") is False else 1, app_id))
        self.db.audit(actor["username"], "ambiente.teste.criado", a["name"], name + (f"; variáveis não copiadas: {', '.join(skipped)}" if skipped else ""))
        return {"id": tid, "skipped": skipped, "deployment": self.p.deploys.start_deploy(actor["username"], tid) if d.get("deploy", True) else None}

    def _free_name(self, slug, end="-teste") -> str:
        for n in ("", *range(2, 100)):
            name = f"{slug[:40 - len(end) - 2].rstrip('-')}{end}{n}"
            if not self.db.one("SELECT 1 FROM apps WHERE slug=?", (name,)):
                return name
        raise self.Error("não achei um nome livre para o ambiente de teste", 409)

    def _copy_vars(self, src, dst) -> list[Any]:
        """Copia as variáveis (as próprias e as dos grupos), menos as que apontam para um banco: o teste nunca grava nos dados da produção."""
        names = [r["container"] for r in self.db.q("SELECT d.container FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=?", (src,))]
        rows = self.db.q("SELECT v.key,v.value,v.secret FROM app_env_groups x JOIN env_group_vars v ON v.group_id=x.group_id WHERE x.app_id=? ORDER BY x.group_id", (src,))
        skipped = set()
        for e in rows + self.db.q("SELECT key,value,secret FROM envs WHERE app_id=?", (src,)):
            if DB_URL.match(e["value"]) or any(n in e["value"] for n in names):
                skipped.add(e["key"])
                continue
            self.db.x("INSERT OR REPLACE INTO envs(app_id,key,value,secret) VALUES(?,?,?,?)", (dst, e["key"], self.db.seal(e["value"]), e["secret"]))
        return sorted(skipped)

    def _test_database(self, actor, tid, name, engine) -> None:
        dbname = f"{name}-db"[:40].strip("-")
        self.p.data.create_database(actor, dbname, engine)
        did = self.db.one("SELECT id FROM databases WHERE name=?", (dbname,))["id"]
        self.db.x("UPDATE apps SET preview_db=? WHERE id=?", (did, tid))
        self.p.data.link_database(actor, tid, did)

    def test_env_update(self, actor, app_id, d) -> dict[str, Any]:
        self.require(actor, "dev")
        a, t = self._env_pair(app_id)
        own = {k: d[k] for k in OWN if k in d}
        if own:
            self.update_app(actor, t["id"], own)
        if "gate" in d and bool(d["gate"]) != bool(a["test_gate"]):
            if not d["gate"]:
                self.require(actor, "admin")
            self.db.x("UPDATE apps SET test_gate=? WHERE id=?", (int(bool(d["gate"])), app_id))
            self.db.audit(actor["username"], "ambiente.teste.regra", a["name"], "a produção só recebe versões promovidas" if d["gate"] else "a produção também pode ser publicada direto")
        return self.environments_view(actor, app_id)

    def test_env_remove(self, actor, app_id) -> None:
        """Remove a cópia, o banco que foi criado para ela e devolve os pushes à produção, sem publicar nada agora."""
        self.require(actor, "admin")
        a, t = self._env_pair(app_id)
        if t["id"] in self.p._running:
            raise self.Error("há uma publicação em andamento no ambiente de teste", 409)
        self._drop_copy(t)
        self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", ((t["last_seen_sha"] if t["branch"] == a["branch"] else "") or a["last_seen_sha"], app_id))
        self.db.audit(actor["username"], "ambiente.teste.removido", a["name"], t["name"])

    def _drop_copy(self, copy) -> None:
        """Apaga uma cópia (teste ou prévia) e o banco que o painel criou só para ela."""
        self.delete_app(BOT, copy["id"])
        if copy["preview_db"] and not self.db.one("SELECT 1 FROM app_databases WHERE database_id=?", (copy["preview_db"],)):
            self.p.data.delete_database(BOT, copy["preview_db"])

    def _env_pair(self, app_id) -> tuple[Any, Any]:
        a, t = self.get_app(app_id), self.test_env(app_id)
        if not t:
            raise self.Error("esta aplicação não tem ambiente de teste", 404)
        return a, t

    # ------------------------------------------------------------------ deploys e pushes
    def test_env_follow(self, t) -> None:
        """O teste passa a usar o mesmo pipeline da produção."""
        a = self.get_app(t["preview_of"])
        a.update(self.p.deploys._follow_columns(a))
        cols = {k: a[k] for k in FOLLOWED}
        cols["git_token"] = self.db.seal(cols["git_token"]) if cols["git_token"] else cols["git_token"]
        cols["pipeline_follow"] = json.dumps([k for k in self.p.deploys.follows(a) if k in STEPS])     # testes e release de reserva da pipeline padrão
        self.p.deploys._write_app(t["id"], cols)

    def test_env_guard(self, a, fields) -> None:
        """No ambiente de teste só muda o que é dele: o resto seria trocado de volta na próxima publicação."""
        if a["environment"] and set(fields) - set(OWN):
            raise self.Error(f"o ambiente de teste usa a configuração de {self.get_app(a['preview_of'])['name']}; mude lá", 409)

    def test_gate(self, a) -> bool:
        """A produção só pode receber versões promovidas?"""
        return bool(a["test_gate"]) and bool(self.test_env(a["id"]))

    def push_target(self, a, branch):
        """Qual ambiente publica quando chega um push nesta branch: o de teste, a produção ou nenhum (None)."""
        t = self.test_env(a["id"])
        if t and branch == t["branch"]:
            return t
        return a if branch == a["branch"] and not (t and a["test_gate"]) else None

    # ------------------------------------------------------------------ promover
    def promote_plan(self, app_id) -> dict[str, Any]:
        """Checagens antes de levar a versão do teste para a produção. level: ok | warn | fail. safe = nenhuma falha."""
        a, t = self._env_pair(app_id)
        checks = []
        add = lambda level, title, detail="": checks.append({"level": level, "title": title, "detail": detail})  # noqa: E731
        dep = self.db.one("SELECT * FROM deployments WHERE id=?", (t["current_deployment_id"],)) if t["current_deployment_id"] else None
        if not dep:
            add("fail", "Nada foi publicado no teste ainda", "Publique no ambiente de teste primeiro.")
            return {"safe": False, "warnings": 0, "checks": checks, "deployment": None, "done": False, "changes": []}
        done = self._in_production(a, dep["id"])
        if done:
            add("fail", "A produção já está nesta versão")
        if app_id in self.p._running:
            add("fail", "Há uma publicação em andamento na produção", "Espere terminar antes de promover.")
        if t["id"] in self.p._running:
            add("warn", "Há uma publicação em andamento no teste", "A versão promovida é a que está no ar no teste agora, não a que está sendo publicada.")
        add(*STATE_CHECK.get(self._running_state(t), STATE_CHECK["checking"]))
        self._plan_image(add, dep)
        self._plan_settings(add, a, t)
        off = [s["name"] for s in self.db.q("SELECT s.name FROM replicas r JOIN servers s ON s.id=r.server_id WHERE r.app_id=? AND s.status='offline'", (app_id,))]
        if off:
            add("fail", "Fora do ar na produção: " + ", ".join(off), "Promova quando estiverem online.")
        return {"safe": not any(c["level"] == "fail" for c in checks), "warnings": sum(c["level"] == "warn" for c in checks), "checks": checks, "deployment": dep["id"], "done": done, "version": self._version_of(dep["id"]), "production": self._version_of(a["current_deployment_id"]),
                "changes": [] if done else self._promote_changes(a, t, dep["commit_sha"])}

    def _version_of(self, dep_id):
        """O que identifica uma versão para quem vai confirmar a promoção."""
        return self.db.one("SELECT id,commit_sha,commit_msg FROM deployments WHERE id=?", (dep_id,)) if dep_id else None

    def _running_state(self, t) -> str:
        """Situação da versão que está no ar, mesmo com um pipeline novo em andamento."""
        s = self.db.one("SELECT healthy FROM samples WHERE app_id=? ORDER BY ts DESC LIMIT 1", (t["id"],))
        return "checking" if not s else "live" if s["healthy"] else "down"

    def _plan_image(self, add, dep) -> None:
        if self.engine.image_exists(dep["image"]):
            add("ok", "É a mesma imagem que está no teste", "Nada é construído de novo.")
        else:
            add("fail", "A imagem testada não está mais neste computador", "Publique de novo no ambiente de teste.")
        st = self.p.deploys._stage_status(dep["id"])
        self._plan_tests(add, dep, st.get("test") in ("success", "warning"))
        sec = st.get("security") == "success"
        add("ok" if sec else "warn", "Verificações de segurança passaram" if sec else "Verificação de segurança com avisos", "" if sec else "Veja o log do estágio Segurança no teste.")

    def _plan_tests(self, add, dep, ran) -> None:
        """Vale o último resultado de cada teste nesta versão: um que barra e falhou segura a promoção até passar de novo."""
        rows = self.db.q("""SELECT t.name, t.blocking, r.status FROM test_runs r JOIN app_tests t ON t.id=r.test_id AND t.enabled=1
            WHERE r.id IN (SELECT MAX(id) FROM test_runs WHERE deployment_id=? AND status NOT IN ('queued','running','canceled') GROUP BY test_id)""", (dep["id"],))
        bad = [r for r in rows if r["status"] not in ("passed", "skipped")]
        for level, hold in (("fail", True), ("warn", False)):
            names = [r["name"] for r in bad if bool(r["blocking"]) == hold]
            if names:
                add(level, "Testes que falharam nesta versão: " + ", ".join(names), "Corrija e publique de novo no teste." if hold else "Eles só avisam; a promoção pode seguir.")
        if not bad:
            ran = ran or bool(rows)
            add("ok" if ran else "warn", "Testes passaram" if ran else "Esta versão não passou por testes automáticos", "" if ran else "Cadastre os testes desta aplicação na aba Testes.")

    def _plan_settings(self, add, a, t) -> None:
        missing = sorted(set(self.effective_env(t["id"])) - set(self.effective_env(a["id"])) - {"PORT", "APP_VERSION"})
        if missing:
            add("warn", "O teste usa variáveis que a produção não tem: " + ", ".join(missing[:6]), "Crie na produção as que esta versão precisar.")
        else:
            add("ok", "A produção tem todas as variáveis que o teste usa")
        steps = {**a, **self.p.deploys.default_steps(a)}
        if steps["release_command"]:
            linked = self.db.one("SELECT 1 FROM app_databases WHERE app_id=?", (a["id"],))
            safe = a["backup_before_deploy"] or not linked
            add("ok" if safe else "warn", "O comando de release vai rodar na produção: " + steps["release_command"][:80],
                "" if safe else "Ele pode mudar o banco. Marque o backup antes de promover.")
        if a["require_approval"]:
            add("ok", "Um administrador ainda vai aprovar antes da troca")

    def _promote_changes(self, a, t, sha) -> list[Any]:
        """Commits que estão no teste e ainda não estão na produção, do mais novo ao mais antigo."""
        cur = self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        dest = self.p.deploys._repo_dir(t)
        if not cur or cur["commit_sha"] == sha or not gitops.is_ancestor(dest, cur["commit_sha"], sha):
            return []
        try:
            return [{"sha": c["sha"], "author": c["author_name"], "subject": c["subject"], "at": c["authored_at"]} for c in gitops.history(dest, sha, since=cur["commit_sha"], limit=30)]
        except gitops.GitError:
            return []

    def start_promotion(self, actor, app_id, backup_first=False) -> int:
        """Leva para a produção a imagem que está no ar no teste, passando por aprovação, backup, release, candidata e troca gradual."""
        self.require(actor, "dev")
        a, _ = self._env_pair(app_id)
        plan = self.promote_plan(app_id)
        if not plan["safe"]:
            raise self.Error("não dá para promover: " + "; ".join(c["title"] for c in plan["checks"] if c["level"] == "fail"), 409)
        dep = self.db.one("SELECT * FROM deployments WHERE id=?", (plan["deployment"],))
        self.p.copies.guard_missing_volumes(a)
        if backup_first:
            self.p.copies.backup_app_data(a, "pre-deploy", actor["username"], why="antes de promover a versão do teste")
        waiting = self.p.deploys.queued_at(app_id)
        self.p.deploys._claim(app_id)
        try:
            did = self.p.deploys._new_deployment(a, "promote", actor["username"], self.p.deploys._stages_for(a, "promote"), sha=dep["commit_sha"], msg=dep["commit_msg"], author=dep["commit_author"])
            self.db.x("UPDATE deployments SET promoted_from=? WHERE id=?", (dep["id"], did))
        except Exception:
            self.p.deploys.release(app_id)
            raise
        self.db.audit(actor["username"], "deploy.promovido", a["name"], f"#{did}: versão {(dep['commit_sha'] or '')[:7]} do teste (#{dep['id']})")
        if waiting:
            self.p.deploys._dequeue(app_id, waiting)
        self.p.deploys._spawn(did)
        return did
