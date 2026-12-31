"""Central de versões e rollback: quais versões/commits dá para voltar, com checagens de segurança antes."""
import json
import time
from typing import Any

from . import gitops, pipecode, pipeline, repoconfig
from .area import Area
from .words import count
from .editrev import changed_meanwhile, rev_of


class VersionsMixin(Area):
    def _stage_status(self, dep_id) -> dict[Any, Any]:
        """Resultado de cada estágio. Quem reaproveita uma imagem (promoção, volta de versão, escala) mostra o que aconteceu no pipeline que a construiu."""
        out = {}
        for _ in range(20):
            for r in self.db.q("SELECT name,status FROM stages WHERE deployment_id=?", (dep_id,)):
                if out.get(r["name"], "skipped") == "skipped":
                    out[r["name"]] = r["status"]
            d = self.db.one("SELECT COALESCE(promoted_from,rollback_of) origin FROM deployments WHERE id=?", (dep_id,))
            if not d or not d["origin"]:
                break
            dep_id = d["origin"]
        return out

    def migrations_after(self, app_id, dep_id) -> list[Any]:
        """Publicações que rodaram o comando de release (migração do banco) depois da versão `dep_id`, do mais antigo ao mais novo."""
        rows = self.db.q("SELECT d.id FROM deployments d JOIN stages s ON s.deployment_id=d.id WHERE d.app_id=? AND d.id>? AND d.status='success' AND d.trigger NOT IN ('rollback','scale') AND s.name='release' AND s.status='success' ORDER BY d.id", (app_id, dep_id))
        return [r["id"] for r in rows]

    def rollback_plan(self, app_id, dep_id, present=None) -> dict[str, Any]:
        """Checagens antes de voltar para a versão `dep_id`. level: ok | warn | fail. safe = nenhuma falha. `present`: imagens que já se sabe que existem aqui."""
        a = self.p.apps.get_app(app_id)
        t = self.db.one("SELECT * FROM deployments WHERE id=? AND app_id=?", (dep_id, app_id))
        checks = []
        add = lambda level, title, detail="": checks.append({"level": level, "title": title, "detail": detail})  # noqa: E731
        if not t or t["status"] != "success" or not t["image"] or t["trigger"] == "check":
            add("fail", "Esta versão nunca foi publicada com sucesso", "Só dá para voltar para versões que já rodaram em produção.")
            return {"safe": False, "checks": checks, "deployment": dep_id}
        if t["id"] == a["current_deployment_id"]:
            add("fail", "Já é a versão em produção")
        if app_id in self.p._running:
            add("fail", "Há uma publicação em andamento", "Espere terminar ou cancele antes de voltar.")
        if t["image"] in present if present is not None else self.engine.image_exists(t["image"]):
            add("ok", "Imagem Docker disponível", t["image"])
        elif t["published"]:
            add("ok", "Imagem guardada no registry", "Ela será baixada de volta antes do rollback.")
        else:
            add("fail", "A imagem desta versão foi removida", "Use \"Publicação deste commit\" para reconstruir com testes e validações.")
        if a["kind"] == "compose":
            miss = self.p.apps.compose_missing(a, t["image"], published=t["published"])
            add("fail" if miss else "ok", miss or "Arquivos e imagens de todos os serviços disponíveis", "Use \"Publicação deste commit\" para reconstruir." if miss else "")
        st = self._stage_status(t["id"])
        tst = st.get("test")
        add({"success": "ok", "warning": "ok"}.get(str(tst), "warn"), "Testes passaram quando foi publicada" if tst in ("success", "warning") else "Esta versão foi publicada sem testes",
            "" if tst in ("success", "warning") else "Não havia testes configurados naquele momento.")
        sec = st.get("security")
        add("ok" if sec == "success" else "warn", "Verificações de segurança passaram" if sec == "success" else "Verificação de segurança com avisos", "" if sec == "success" else "Veja o log do pipeline original.")
        snap = json.loads(t["snapshot"] or "{}")
        if snap:
            if snap.get("container_port") != a["container_port"]:
                add("fail", f"A porta do container mudou ({snap.get('container_port')} → {a['container_port']})", "A versão antiga espera outra porta. Ajuste a porta antes ou reconstrua o commit.")
            if snap.get("health_path") != a["health_path"]:
                add("warn", f"A verificação de saúde mudou ({snap.get('health_path')} → {a['health_path']})", "A versão antiga pode não responder no caminho atual; a conferência vai dizer.")
            gone = sorted(set(snap.get("env_keys", [])) - set(self.p.apps.effective_env(app_id)) - {"PORT", "APP_VERSION"})
            if gone:
                add("warn", "Variáveis que a versão usava foram removidas: " + ", ".join(gone[:6]), "Recrie-as em Variáveis se a versão antiga depender delas.")
            else:
                add("ok", "Variáveis de ambiente compatíveis")
        else:
            add("warn", "Sem registro da configuração daquela época", "Versão publicada antes do registro de configuração; a validação será feita pela verificação de saúde e pela conferência.")
        later = self.migrations_after(app_id, dep_id)
        if later:
            add("warn", count(len(later), "migração de banco rodou", "migrações de banco rodaram") + " depois desta versão", "O banco pode estar mais novo que o código antigo. Marque \"fazer backup antes\" e confira a compatibilidade.")
        dbs = self.db.q("SELECT d.id,d.name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app_id,))
        for d in dbs:
            b = self.db.one("SELECT created_at FROM backups WHERE kind='database' AND ref_id=? AND status='ok' ORDER BY id DESC LIMIT 1", (d["id"],))
            add("ok" if b and time.time() - b["created_at"] < 86400 else "warn", f"Banco {d['name']}: " + (("último backup há menos de 1 h" if time.time() - b["created_at"] < 3600 else f"último backup há {int((time.time() - b['created_at']) / 3600)} h") if b else "sem backup"), "" if b and time.time() - b["created_at"] < 86400 else "Faça um backup antes de voltar.")
        off = [s["name"] for s in self.db.q("SELECT s.name FROM replicas r JOIN servers s ON s.id=r.server_id WHERE r.app_id=? AND s.status='offline'", (app_id,))]
        add("fail" if off else "ok", "Fora do ar: " + ", ".join(off) if off else "Servidores das réplicas online", "Volte quando estiverem online." if off else "")
        add("ok", "Conferência durante a troca", "O painel liga a versão, espera ela responder, troca uma réplica por vez e confere de novo. Se falhar, volta sozinho.")
        return {"safe": not any(c["level"] == "fail" for c in checks), "warnings": sum(c["level"] == "warn" for c in checks), "checks": checks, "deployment": dep_id}

    def rollback_overview(self, app_id) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        rows = self.db.q("SELECT * FROM deployments WHERE app_id=? AND status='success' AND image!='' AND trigger NOT IN ('check') ORDER BY id DESC LIMIT 40", (app_id,))
        seen, versions, present = set(), [], self.engine.images_present([d["image"] for d in rows])
        for d in rows:
            if d["image"] in seen:
                continue
            seen.add(d["image"])
            st = self._stage_status(d["id"])
            plan = self.rollback_plan(app_id, d["id"], present) if d["id"] != a["current_deployment_id"] else None
            versions.append({"id": d["id"], "commit_sha": d["commit_sha"], "commit_msg": d["commit_msg"], "commit_author": d["commit_author"], "finished_at": d["finished_at"], "image": d["image"],
                             "current": d["id"] == a["current_deployment_id"], "tests": st.get("test", "skipped"), "security": st.get("security", "skipped"), "trigger": d["trigger"],
                             "image_present": bool(d["published"]) or d["image"] in present, "safe": plan["safe"] if plan else None, "warnings": plan["warnings"] if plan else 0,
                             "blocked": [c["title"] for c in plan["checks"] if c["level"] == "fail"] if plan else []})
        return {"current_id": a["current_deployment_id"], "versions": versions}

    def commit_states(self, a, shas) -> dict[Any, Any]:
        """{commit: o que já aconteceu com ele aqui}: no ar, já publicado, só validado, com falha ou nunca publicado."""
        past = {}
        for r in self.db.q(f"SELECT commit_sha,status,id,image,trigger,published FROM deployments WHERE app_id=? AND commit_sha IN ({','.join('?' * len(shas)) or 'NULL'}) ORDER BY id", (a["id"], *shas)):  # nosec B608: só interrogações
            past.setdefault(r["commit_sha"], []).append(r)
        out = {}
        for sha in shas:
            hist = past.get(sha, [])
            ok = [h for h in hist if h["status"] == "success" and h["image"] and h["trigger"] != "check"]
            chk = [h for h in hist if h["status"] in ("checked", "check_failed")]
            cur = any(h["id"] == a["current_deployment_id"] for h in ok)
            state = "current" if cur else "deployed" if ok else "failed" if any(h["status"] == "failed" for h in hist) else "validated" if any(h["status"] == "checked" for h in chk) else "never"
            out[sha] = {"state": state, "deployment": ok[-1]["id"] if ok else None, "image_present": bool(ok) and (bool(ok[-1]["published"]) or self.engine.image_exists(ok[-1]["image"])),
                        "last_check": chk[-1]["status"] if chk else None}
        return out

    # ------------------------------------------------------------------ código da pipeline
    def pipeline_code_get(self, app_id) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        code = a["pipeline_toml"] or ""
        return {"code": code, "rev": rev_of(code), "values": self.pipeline_code_check(code).get("values", {}), "repo_overrides": bool(repoconfig.file_in(self.cfg.repos_dir / a["slug"]))}

    def pipeline_code_check(self, text) -> dict[str, Any]:
        try:
            cfg = repoconfig.parse_text(str(text))
        except repoconfig.ConfigError as e:
            return {"ok": False, "errors": [x.strip() for x in str(e).split(";") if x.strip()], "problems": pipecode.problems(str(text), e), "stages": []}
        eff = [s for s in pipeline.stage_names(bool(cfg.get("require_approval")), [e["name"] for e in cfg.get("stages", [])], bool(cfg.get("backup_before_deploy")), bool(cfg.get("release_command")), bool(cfg.get("require_ci")))]
        return {"ok": True, "errors": [], "problems": [], "stages": eff, "applies": sorted(k for k in cfg if k != "stages"),
                "values": {k: v for k, v in cfg.items() if not k.startswith("_") and k != "repo_env"}}

    def pipeline_code_set(self, actor, app_id, text, seen=None) -> dict[str, Any]:
        self.require(actor, "dev")
        self.p.apps.test_env_guard(self.p.apps.get_app(app_id), ("pipeline_toml",))
        text = str(text)
        if text.strip():
            r = self.pipeline_code_check(text)
            if not r["ok"]:
                raise self.Error("; ".join(r["errors"]))
        with self.p._edit_mu:
            if seen is not None and seen != rev_of(self.p.apps.get_app(app_id)["pipeline_toml"] or ""):
                raise changed_meanwhile("o código da pipeline mudou")
            self.db.x("UPDATE apps SET pipeline_toml=? WHERE id=?", (text, app_id))
        self.db.audit(actor["username"], "pipeline.codigo", str(app_id), f"{len(text)} caracteres")
        return {"ok": True}
