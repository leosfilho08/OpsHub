"""Ambientes de preview por Pull Request: cada PR aberto ganha uma cópia temporária da aplicação, com URL própria,
que é atualizada a cada push e REMOVIDA quando o PR fecha. PRs de forks são ignorados (rodariam código de terceiros com seus segredos)."""
import json
import re
import time
from typing import Any

from . import proxy as proxymod
from .area import Area
from .dbengines import DB_ENGINES, ENGINE_NAMES

BOT = {"username": "preview-bot", "role": "admin"}
DB_URL = re.compile(r"^\s*(postgres(ql)?|mysql|mariadb|mongodb(\+srv)?|redis|amqp)://", re.I)
BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")
DEFAULTS = {"max": 5, "db": "", "memory": "256m", "cpus": "0.5", "comment": True}


def opts_of(a) -> dict[str, Any]:
    try:
        o = json.loads(a.get("preview_opts") or "{}")
    except ValueError:
        o = {}
    return {**DEFAULTS, **o}


class PreviewsMixin(Area):
    def preview_settings(self, app_id) -> dict[str, Any]:
        a = self.get_app(app_id)
        o = opts_of(a)
        return {"enabled": bool(a["previews_enabled"]), **o, "base_domain": self.db.setting("preview_domain"), "github_ok": bool(self.p.git.github_for(a)),
                "is_preview": bool(a["preview_of"])}

    def previews_configure(self, actor, app_id, d) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if a["preview_of"]:
            raise self.Error("uma aplicação de preview não pode criar previews")
        if a["kind"] != "web":
            raise self.Error("previews valem só para aplicações web")
        o = opts_of(a)
        if "max" in d:
            try:
                o["max"] = max(1, min(20, int(d["max"])))
            except (TypeError, ValueError):
                raise self.Error("limite de previews inválido") from None
        if "db" in d:
            if d["db"] and d["db"] not in DB_ENGINES:
                raise self.Error(f"banco do preview: vazio ou um destes: {ENGINE_NAMES}")
            o["db"] = d["db"]
        for k, rx in (("memory", r"^\d+[mg]$"),):
            if k in d:
                if not re.match(rx, str(d[k])):
                    raise self.Error("memória do preview: ex. 256m")
                o[k] = str(d[k])
        if "cpus" in d:
            try:
                float(d["cpus"])
            except ValueError:
                raise self.Error("cpus inválido") from None
            o["cpus"] = str(d["cpus"])
        if "comment" in d:
            o["comment"] = bool(d["comment"])
        self.db.x("UPDATE apps SET preview_opts=?, previews_enabled=? WHERE id=?", (json.dumps({k: o[k] for k in DEFAULTS}), 1 if d.get("enabled", a["previews_enabled"]) else 0, app_id))
        if d.get("base_domain") is not None:
            dom = str(d["base_domain"]).strip().lower()
            if dom and not proxymod.valid_domain(dom):
                raise self.Error("domínio base inválido (ex.: preview.exemplo.com.br, com DNS curinga *.preview.exemplo.com.br)")
            self.require(actor, "admin")
            self.db.set_setting("preview_domain", dom)
        self.db.audit(actor["username"], "previews.configurados", a["name"], "ligados" if d.get("enabled", a["previews_enabled"]) else "desligados")
        return self.preview_settings(app_id)

    def previews_list(self, app_id) -> list[Any]:
        self.get_app(app_id)
        out = []
        for p in self.db.q("SELECT * FROM apps WHERE preview_of=? AND environment='' ORDER BY pr_number", (app_id,)):
            cur = self.db.one("SELECT status,commit_sha,finished_at FROM deployments WHERE id=?", (p["current_deployment_id"],)) if p["current_deployment_id"] else None
            last = self.db.one("SELECT id,status FROM deployments WHERE app_id=? ORDER BY id DESC LIMIT 1", (p["id"],))
            out.append({"id": p["id"], "name": p["name"], "pr": p["pr_number"], "title": p["pr_title"], "branch": p["branch"], "url": self.preview_url(p), "published": bool(cur),
                        "last": last, "running": p["id"] in self.p._running, "commit": (cur or {}).get("commit_sha", "")[:7] if cur else ""})
        return out

    def preview_url(self, p) -> str:
        if p["domain"]:
            return f"https://{p['domain']}"
        return self.p.network.app_address(p)

    def _preview_name(self, parent, n) -> str:
        return f"{parent['slug'][:30].rstrip('-')}-pr{n}"

    def _clone_envs(self, parent, child) -> list[Any]:
        skipped = []
        for e in self.db.q("SELECT key,value,secret FROM envs WHERE app_id=?", (parent["id"],)):
            if DB_URL.match(e["value"]):
                skipped.append(e["key"])
                continue
            self.db.x("INSERT OR REPLACE INTO envs(app_id,key,value,secret) VALUES(?,?,?,?)", (child, e["key"], self.db.seal(e["value"]), e["secret"]))
        return skipped

    def previews_sync(self, app_id) -> dict[str, Any]:
        """Cria/atualiza os previews dos PRs abertos e remove os dos PRs que fecharam. Devolve um resumo."""
        parent = self.get_app(app_id)
        if not parent["previews_enabled"] or parent["preview_of"]:
            return {"created": [], "updated": [], "removed": [], "skipped": []}
        gh = self.p.git.github_for(parent)
        if not gh:
            raise self.Error("previews precisam de repositório do GitHub ou GitLab e token (Integrações, GitHub e GitLab)", 409)
        client, owner, repo = gh
        pulls = client.list_pulls(owner, repo)
        if pulls is None:
            raise self.Error("não foi possível listar os Pull Requests (token sem permissão?)", 502)
        o = opts_of(parent)
        res = {"created": [], "updated": [], "removed": [], "skipped": []}
        want = {}
        for pr in pulls:
            head, base = pr.get("head") or {}, pr.get("base") or {}
            if (head.get("repo") or {}).get("full_name") != (base.get("repo") or {}).get("full_name") or not head.get("repo"):
                res["skipped"].append({"pr": pr.get("number"), "why": "PR de fork (código de terceiros; não roda com seus segredos)"})
                continue
            if not BRANCH.match(head.get("ref", "")) or head["ref"].startswith("-"):
                res["skipped"].append({"pr": pr.get("number"), "why": "nome de branch não suportado"})
                continue
            want[int(pr["number"])] = pr
        existing = {p["pr_number"]: p for p in self.db.q("SELECT * FROM apps WHERE preview_of=? AND environment=''", (app_id,))}
        for n, p in existing.items():
            if n not in want:
                self._preview_remove(p, client, owner, repo)
                res["removed"].append(n)
        for n, pr in sorted(want.items()):
            p = existing.get(n)
            sha = pr["head"].get("sha", "")
            if not p:
                if len(existing) - len(res["removed"]) + len(res["created"]) >= o["max"]:
                    res["skipped"].append({"pr": n, "why": f"limite de {o['max']} previews simultâneos"})
                    continue
                pid = self._preview_create(parent, pr, o)
                res["created"].append(n)
                self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (sha, pid))
                self._preview_deploy(pid)
            else:
                self.db.x("UPDATE apps SET pr_title=? WHERE id=?", (pr.get("title", "")[:120], p["id"]))
                if sha and sha != p["last_seen_sha"] and p["id"] not in self.p._running and p["id"] not in self.p._restarting:      # ocupada: a próxima passada pega
                    self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (sha, p["id"]))
                    self._preview_deploy(p["id"])
                    res["updated"].append(n)
        return res

    def _preview_create(self, parent, pr, o):
        n = int(pr["number"])
        name = self._preview_name(parent, n)
        d = {"name": name, "repo_url": parent["repo_url"], "git_token": parent["git_token"], "branch": pr["head"]["ref"], "context_dir": parent["context_dir"], "dockerfile": parent["dockerfile"],
             "container_port": parent["container_port"], "health_path": parent["health_path"], "test_image": parent["test_image"], "test_command": parent["test_command"],
             "memory": o["memory"], "cpus": o["cpus"], "auto_deploy": 0, "trivy": parent["trivy"], "trivy_block": parent["trivy_block"], "pipeline_follow": False}
        base = self.db.setting("preview_domain")
        if base:
            d["domain"] = f"{name}.{base}"
        pid = self.create_app(BOT, d)
        self.db.x("UPDATE apps SET preview_of=?, pr_number=?, pr_title=?, client_id=?, custom_stages=?, pipeline_toml=?, git_account=? WHERE id=?",
                  (parent["id"], n, pr.get("title", "")[:120], parent["client_id"], parent["custom_stages"], parent["pipeline_toml"], parent["git_account"], pid))
        skipped = self._clone_envs(parent, pid)
        if o["db"]:
            dbname = f"{name}-db"[:40].strip("-")
            self.p.data.create_database(BOT, dbname, o["db"])
            did = self.db.one("SELECT id FROM databases WHERE name=?", (dbname,))["id"]
            self.p.data.link_database(BOT, pid, did)
            self.db.x("UPDATE apps SET preview_db=? WHERE id=?", (did, pid))
        self.db.audit("preview-bot", "preview.criado", name, f"PR #{n}" + (f"; variáveis de banco não copiadas: {', '.join(skipped)}" if skipped else ""))
        return pid

    def _preview_deploy(self, pid) -> int | None:
        try:
            did = self.p.deploys.start_deploy("preview-bot", pid, "preview")
        except Exception:  # noqa: BLE001
            return None
        # quando terminar, comenta no PR com a URL
        import threading

        def after() -> None:
            end = time.time() + 1800
            while time.time() < end and pid in self.p._running:
                time.sleep(0.2)
            try:
                self._preview_comment(pid, did)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=after, daemon=True).start()
        return did

    def _preview_comment(self, pid, did) -> None:
        p = self.db.one("SELECT * FROM apps WHERE id=?", (pid,))
        if not p:
            return
        parent = self.db.one("SELECT * FROM apps WHERE id=?", (p["preview_of"],))
        if not parent or not opts_of(parent)["comment"]:
            return
        gh = self.p.git.github_for(parent)
        d = self.db.one("SELECT status,commit_sha FROM deployments WHERE id=?", (did,))
        if not gh or not d:
            return
        ok = d["status"] == "success"
        text = (f"🔍 **Preview da Opsteira**: {self.preview_url(p)}\nCommit `{(d['commit_sha'] or '')[:7]}`. Este ambiente some quando o PR fechar." if ok
                else f"⚠️ **Preview da Opsteira** falhou no commit `{(d['commit_sha'] or '')[:7]}`. Veja a publicação #{did} no painel.")
        key = f"prcomment:{p['id']}"
        cid = self.db.setting(key)
        if cid and gh[0].edit_comment(gh[1], gh[2], cid, text, number=p["pr_number"]):
            return
        new = gh[0].comment(gh[1], gh[2], p["pr_number"], text)
        if new:
            self.db.set_setting(key, str(new))

    def _preview_remove(self, p, client=None, owner=None, repo=None) -> None:
        if not p["preview_of"] or not p["pr_number"]:
            return
        for _ in range(100):
            if p["id"] not in self.p._running:
                break
            time.sleep(0.1)
        self._drop_copy(p)
        self.db.x("DELETE FROM settings WHERE key=?", (f"prcomment:{p['id']}",))
        self.db.audit("preview-bot", "preview.removido", p["name"], f"PR #{p['pr_number']} fechado")

    def previews_remove(self, actor, preview_id) -> dict[str, Any]:
        self.require(actor, "dev")
        p = self.get_app(preview_id)
        if not p["preview_of"] or p["environment"]:
            raise self.Error("esta aplicação não é um preview", 409)
        self._preview_remove(p)
        return {"ok": True}

    def previews_tick(self) -> None:
        for a in self.db.q("SELECT id FROM apps WHERE previews_enabled=1 AND preview_of IS NULL"):
            try:
                self.previews_sync(a["id"])
            except Exception:  # noqa: BLE001
                continue
