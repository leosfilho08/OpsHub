"""Histórico de commits do repositório: capturado a cada publicação (estágio "source") e navegável por app, por publicação e por commit.

Guarda quem fez o quê (autor, data, mensagem, arquivos e linhas alteradas) no banco do painel. O diff completo é lido sob demanda
do clone local e só para quem é "dev" ou mais; e-mails de autores ficam mascarados para "viewer". Trechos que parecem segredo são
removidos de mensagens e diffs. Capturar o histórico nunca derruba uma publicação.
"""
import json
import re
import time
from typing import Any

from .area import Area
from . import diagnose, gitops, security

INITIAL_LIMIT = 1000        # primeira importação: até N commits da branch
RANGE_LIMIT = 500           # commits novos por publicação (se uma publicação trouxer mais, o resto fica de fora e é avisado)
SYNC_MAX = 5000
BODY_MAX = 4000

_RX = [(rx, rep) for rx, rep in diagnose._SECRET_RX if "HASH" not in rep]


def scrub(text: str) -> str:
    for rx, rep in _RX:
        text = rx.sub(rep, text)
    return text


def mask_email(e: str) -> str:
    if not e or "@" not in e:
        return ""
    u, _, d = e.partition("@")
    return (u[:1] + "•••@" + d) if u else "•••@" + d


class HistoryMixin(Area):
    # ------------------------------------------------------------------ captura
    def _repo_dir(self, app):
        return self.cfg.repos_dir / app["slug"]

    def _history_store(self, app_id, rows) -> int:
        for c in reversed(rows):      # do mais antigo ao mais novo: o id cresce com a história (desempate quando o horário é igual)
            self.db.x("""INSERT OR IGNORE INTO commits(app_id,sha,parents,author_name,author_email,authored_at,committer_name,committer_email,committed_at,
                               subject,body,files_count,additions,deletions,files,is_merge,imported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (app_id, c["sha"], " ".join(c["parents"]), c["author_name"][:200], c["author_email"][:200], c["authored_at"], c["committer_name"][:200],
                             c["committer_email"][:200], c["committed_at"], scrub(c["subject"])[:300], scrub(c["body"])[:BODY_MAX], c["files_count"], c["additions"],
                             c["deletions"], json.dumps(c["files"]), 1 if len(c["parents"]) > 1 else 0, time.time()))
        return len(rows)

    def history_capture(self, app, dep_id, sha, log=lambda m: None) -> int:
        """Chamado pelo pipeline depois do clone: importa os commits novos e liga-os a esta publicação. Nunca levanta exceção."""
        try:
            dest = self._repo_dir(app)
            prev = self.db.one("SELECT commit_sha FROM deployments WHERE app_id=? AND id<? AND commit_sha IS NOT NULL AND commit_sha<>'' ORDER BY id DESC LIMIT 1", (app["id"], dep_id))
            last = prev["commit_sha"] if prev else None
            if last == sha:                       # mesmo commit de novo (redeploy/rollback de código): nada novo
                rows, first = [], False
            else:
                since = last if last and gitops.is_ancestor(dest, last, sha) else None
                first = since is None             # primeira publicação ou história reescrita (force-push): importa a branch
                rows = gitops.history(dest, sha, since=since, limit=INITIAL_LIMIT if first else RANGE_LIMIT)
            self._history_store(app["id"], rows)
            self.db.x("DELETE FROM deployment_commits WHERE deployment_id=?", (dep_id,))
            for i, c in enumerate(rows[:RANGE_LIMIT]):
                self.db.x("INSERT OR IGNORE INTO deployment_commits(deployment_id,sha,ord) VALUES(?,?,?)", (dep_id, c["sha"], i))
            authors = sorted({c["author_name"] for c in rows})
            if not rows:
                log("histórico: nenhum commit novo desde a última publicação")
            elif first:
                log(f"histórico: {len(rows)} commit(s) importado(s) (primeira importação desta aplicação)")
            else:
                log(f"histórico: {len(rows)} commit(s) novo(s) nesta publicação por {', '.join(authors[:5])}{'…' if len(authors) > 5 else ''}")
            return len(rows)
        except Exception as e:  # noqa: BLE001
            log(f"aviso: não foi possível registrar o histórico de commits ({str(e)[:120]})")
            return 0

    def history_sync(self, actor, app_id, limit=INITIAL_LIMIT) -> dict[str, Any]:
        """Atualiza o histórico sem publicar: busca o remoto (fetch) e importa até `limit` commits da branch."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        dest = self._repo_dir(a)
        limit = max(1, min(int(limit or INITIAL_LIMIT), SYNC_MAX))
        if not (dest / ".git").exists():
            raise self.Error("ainda não há clone local desta aplicação: publique primeiro", 409)
        gitops.refresh(self.p.git.repo_of(a), self.p.git.clone_token(a), dest)
        rev = f"origin/{a['branch']}"
        try:
            rows = gitops.history(dest, rev, limit=limit)
        except gitops.GitError:
            rows = gitops.history(dest, "HEAD", limit=limit)
        before = self.db.one("SELECT COUNT(*) n FROM commits WHERE app_id=?", (app_id,))["n"]
        self._history_store(app_id, rows)
        total = self.db.one("SELECT COUNT(*) n FROM commits WHERE app_id=?", (app_id,))["n"]
        if total > before:
            self.db.audit(actor["username"], "historico.sincronizado", a["name"], f"{total - before} novo(s), {total} no total")
        return {"added": total - before, "total": total}

    # ------------------------------------------------------------------ leitura
    def _can_dev(self, user) -> bool:
        return bool(user) and security.ROLES[user["role"]] >= security.ROLES["dev"]

    def _commit_view(self, c, app, user, detail=False) -> dict[str, Any]:
        full = self._can_dev(user)
        v = {"sha": c["sha"], "short": c["sha"][:7], "subject": c["subject"], "author": c["author_name"],
             "author_email": c["author_email"] if full else mask_email(c["author_email"]), "authored_at": c["authored_at"],
             "committer": c["committer_name"], "committed_at": c["committed_at"], "files_count": c["files_count"],
             "additions": c["additions"], "deletions": c["deletions"], "is_merge": bool(c["is_merge"]), "url": self.p.git.git_commit_url(app, c["sha"])}
        if detail:
            v.update({"body": c["body"], "parents": c["parents"].split(), "files": json.loads(c["files"] or "[]"),
                      "committer_email": c["committer_email"] if full else mask_email(c["committer_email"])})
        return v

    def history_list(self, app_id, user=None, q="", author="", deployment=None, limit=50, offset=0, since=None, until=None) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        try:
            limit, offset = max(1, min(int(limit or 50), 200)), max(0, int(offset or 0))
            since = float(since) if since else None
            until = float(until) if until else None
            deployment = int(deployment) if deployment else None
        except (TypeError, ValueError):
            raise self.Error("parâmetros de busca inválidos")
        where, args = ["c.app_id=?"], [app_id]
        if deployment:
            where.append("c.sha IN (SELECT sha FROM deployment_commits WHERE deployment_id=?)")
            args.append(deployment)
        if q:
            like = "%" + str(q).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clause, extra = "c.subject LIKE ? ESCAPE '\\' OR c.body LIKE ? ESCAPE '\\' OR c.files LIKE ? ESCAPE '\\' OR c.author_name LIKE ? ESCAPE '\\'", [like, like, like, like]
            if re.fullmatch(r"[0-9a-fA-F]{4,40}", str(q).strip()):
                clause += " OR c.sha LIKE ?"
                extra.append(str(q).strip().lower() + "%")
            where.append("(" + clause + ")")
            args += extra
        if author:
            where.append("c.author_name=?")
            args.append(str(author))
        if since:
            where.append("c.authored_at>=?")
            args.append(since)
        if until:
            where.append("c.authored_at<=?")
            args.append(until)
        w = " AND ".join(where)
        total = self.db.one(f"SELECT COUNT(*) n FROM commits c WHERE {w}", tuple(args))["n"]
        rows = self.db.q(f"SELECT c.* FROM commits c WHERE {w} ORDER BY c.authored_at DESC, c.id DESC LIMIT ? OFFSET ?", (*args, limit, offset))
        items = [self._commit_view(r, a, user) for r in rows]
        if items:
            marks = ",".join("?" * len(items))
            dmap = {}
            for r in self.db.q(f"SELECT dc.sha, dc.deployment_id FROM deployment_commits dc JOIN deployments d ON d.id=dc.deployment_id WHERE d.app_id=? AND dc.sha IN ({marks}) ORDER BY dc.deployment_id",
                               (app_id, *[i["sha"] for i in items])):
                dmap.setdefault(r["sha"], []).append(r["deployment_id"])
            states = self.commit_states(a, [i["sha"] for i in items])
            for i in items:
                i.update(states[i["sha"]], deployments=dmap.get(i["sha"], []))
        authors = self.db.q("""SELECT author_name AS name, COUNT(*) AS commits, SUM(additions) AS additions, SUM(deletions) AS deletions, MAX(authored_at) AS last_at
                               FROM commits WHERE app_id=? GROUP BY author_name ORDER BY commits DESC LIMIT 50""", (app_id,))
        head = self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        return {"total": total, "items": items, "authors": authors, "limit": limit, "offset": offset, "deployed_sha": head["commit_sha"] if head else None,
                "git_provider": (self.p.git.git_info(a) or {}).get("kind")}

    def history_commit(self, app_id, sha, user=None, diff=False) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        if not gitops.SHA_RE.match(sha or ""):
            raise self.Error("sha inválido")
        c = self.db.one("SELECT * FROM commits WHERE app_id=? AND sha LIKE ? ORDER BY authored_at DESC LIMIT 1", (app_id, sha.lower() + "%"))
        if not c:
            raise self.Error("commit não encontrado no histórico desta aplicação", 404)
        v = self._commit_view(c, a, user, detail=True)
        v["deployments"] = [dict(r) for r in self.db.q(
            "SELECT d.id, d.status, d.trigger, d.started_at FROM deployment_commits dc JOIN deployments d ON d.id=dc.deployment_id WHERE d.app_id=? AND dc.sha=? ORDER BY d.id", (app_id, c["sha"]))]
        v["patch"] = None
        if diff:
            if not self._can_dev(user):
                raise self.Error("o diff completo é visível só para quem tem o papel dev ou admin", 403)
            try:
                p = gitops.commit_patch(self._repo_dir(a), c["sha"])
                v["patch"] = {"text": scrub(p["patch"]), "truncated": p["truncated"]}
            except gitops.GitError as e:
                v["patch"] = {"text": "", "truncated": False, "error": str(e)}
        return v

    def deployment_history(self, dep_id, user=None) -> dict[str, Any]:
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise self.Error("publicação não encontrada", 404)
        a = self.p.apps.get_app(d["app_id"])
        rows = self.db.q("SELECT c.* FROM deployment_commits dc JOIN commits c ON c.sha=dc.sha AND c.app_id=? WHERE dc.deployment_id=? ORDER BY dc.ord", (a["id"], dep_id))
        items = [self._commit_view(r, a, user) for r in rows]
        by = {}
        for i in items:
            e = by.setdefault(i["author"], {"name": i["author"], "commits": 0, "additions": 0, "deletions": 0})
            e["commits"] += 1
            e["additions"] += i["additions"]
            e["deletions"] += i["deletions"]
        return {"deployment": dep_id, "head": d["commit_sha"], "head_url": self.p.git.git_commit_url(a, d["commit_sha"]), "total": len(items), "items": items,
                "authors": sorted(by.values(), key=lambda x: -x["commits"]), "additions": sum(i["additions"] for i in items), "deletions": sum(i["deletions"] for i in items)}

    def history_counts(self, dep_ids) -> dict[Any, Any]:
        if not dep_ids:
            return {}
        marks = ",".join("?" * len(dep_ids))
        return {r["deployment_id"]: r["n"] for r in self.db.q(f"SELECT deployment_id, COUNT(*) n FROM deployment_commits WHERE deployment_id IN ({marks}) GROUP BY deployment_id", tuple(dep_ids))}
