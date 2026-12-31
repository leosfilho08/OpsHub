"""Central de notificações dentro do painel: cada evento (pipeline passou/falhou/passou com avisos, alerta, backup, infraestrutura,
Ansible…) vira um item na caixa de entrada, com leitura por usuário, filtros e link para a tela certa.

Segurança: título/texto passam pelo removedor de segredos (diagnose.redact) e têm tamanho limitado; o link só pode ser uma rota interna
(#/...); o painel mostra tudo como texto (nunca HTML); itens de áreas sensíveis só aparecem para dev/admin; abrir um item nunca executa ação."""
import re
import time
from typing import Any

from .area import Area
from . import diagnose, security

# evento -> (severidade, papel mínimo para ver)
EVENT_META = {
    "ci.failed": ("warning", "viewer"), "deploy.success": ("success", "viewer"), "deploy.failed": ("critical", "viewer"), "deploy.attention": ("warning", "viewer"), "deploy.slow": ("warning", "viewer"), "rollback": ("warning", "viewer"), "approval": ("warning", "viewer"),
    "health.down": ("critical", "viewer"), "health.up": ("success", "viewer"), "alert.firing": ("warning", "viewer"), "alert.resolved": ("success", "viewer"),
    "backup.failed": ("critical", "viewer"), "backup.restored": ("info", "dev"), "job.failed": ("warning", "viewer"), "test.failed": ("warning", "viewer"), "preview": ("info", "viewer"), "canary": ("warning", "viewer"),
    "infra.apply": ("success", "dev"), "infra.failed": ("critical", "dev"), "ansible.failed": ("critical", "dev"), "ansible.drift": ("warning", "dev"), "catalog.installed": ("success", "admin"), "catalog.failed": ("critical", "admin"), "check.attention": ("warning", "viewer"), "test": ("info", "viewer"),
}
SEVERITIES = ("critical", "warning", "success", "info")
LINK_RX = re.compile(r"^#/(?!.*\.\.)[A-Za-z0-9/_.-]{0,120}$")
KEEP_ROWS, KEEP_DAYS, DEDUPE_SECONDS = 1500, 90, 600


def settle(db, about) -> None:
    """O assunto se resolveu (alguém aprovou, o alerta passou, o backup seguinte deu certo): os avisos dele ficam na lista, mas não pedem mais nada."""
    if about:
        db.x("UPDATE inbox SET settled_at=? WHERE about=? AND settled_at IS NULL AND severity IN ('critical','warning')", (time.time(), about))


def settle_problems(db, app_id, keep=()) -> None:
    """A publicação nova não tem mais estes problemas."""
    marks = ",".join("?" * len(keep))
    db.x(f"UPDATE inbox SET settled_at=? WHERE app_id=? AND event='deploy.attention' AND settled_at IS NULL AND problem NOT IN ({marks})", (time.time(), app_id, *keep))  # nosec B608: só interrogações


def settle_problem(db, app_id, problem) -> None:
    db.x("UPDATE inbox SET settled_at=? WHERE app_id=? AND problem=? AND settled_at IS NULL", (time.time(), app_id, problem))


def record_problem(db, event, problem, title, body, link, app_id):
    """O mesmo problema na mesma aplicação continua sendo o mesmo aviso: quem já leu não lê de novo a cada publicação."""
    try:
        old = db.one("SELECT id, count FROM inbox WHERE problem=? AND app_id=? AND settled_at IS NULL ORDER BY id DESC LIMIT 1", (problem, app_id))
        if old:
            db.x("UPDATE inbox SET ts=?, count=?, body=?, link=? WHERE id=?", (time.time(), old["count"] + 1, diagnose.redact(body)[:1200], link, old["id"]))
            return old["id"]
    except Exception:  # noqa: BLE001
        return None
    return record(db, event, title, body, link, app_id=app_id, problem=problem)


def record(db, event, title, body="", link="", severity="", app_id=None, min_role="", about="", problem=""):
    """Grava um item. Nunca levanta erro (notificar não pode derrubar uma publicação). Mesmo evento+título não lido em 10 min vira 'N vezes'."""
    try:
        sev0, role0 = EVENT_META.get(event, ("info", "viewer"))
        sev = severity if severity in SEVERITIES else sev0
        role = min_role if min_role in security.ROLES else role0
        title = diagnose.redact(str(title or "")).strip()[:160] or "(sem título)"
        body = diagnose.redact(str(body or "")).strip()[:1200]
        link = link if LINK_RX.fullmatch(link or "") else ""
        app_name = ""
        if app_id:
            r = db.one("SELECT name FROM apps WHERE id=?", (app_id,))
            app_name = r["name"] if r else ""
        now, key = time.time(), f"{event}|{app_id or 0}|{title}"
        last = db.one("SELECT id, count FROM inbox WHERE dedupe=? AND ts>? ORDER BY id DESC LIMIT 1", (key, now - DEDUPE_SECONDS))
        if last:
            db.x("UPDATE inbox SET ts=?, count=?, body=?, link=?, settled_at=NULL WHERE id=?", (now, last["count"] + 1, body, link, last["id"]))
            db.x("DELETE FROM inbox_read WHERE inbox_id=?", (last["id"],))       # voltou a acontecer: volta a ser não lido
            return last["id"]
        nid = db.x("INSERT INTO inbox(ts,event,severity,title,body,link,app_id,app_name,min_role,dedupe,about,problem) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (now, event, sev, title, body, link, app_id, app_name, role, key, about, problem))
        db.x("DELETE FROM inbox WHERE ts<? OR id NOT IN (SELECT id FROM inbox ORDER BY id DESC LIMIT ?)", (now - KEEP_DAYS * 86400, KEEP_ROWS))
        db.x("DELETE FROM inbox_read WHERE inbox_id NOT IN (SELECT id FROM inbox)")
        return nid
    except Exception:  # noqa: BLE001
        return None


# um problema em aberto é uma linha só; depois de resolvido, vai para outra linha, que não pede nada
GROUP = "CASE WHEN i.problem='' THEN 'n:'||i.id ELSE i.problem||(i.settled_at IS NULL) END"


class InboxMixin(Area):
    @staticmethod
    def _inbox_roles(user) -> list[Any]:
        lvl = security.ROLES[user["role"]]
        return [r for r, n in security.ROLES.items() if n <= lvl]

    def _inbox_scope(self, user) -> tuple[str, list[Any]]:
        """Trecho de SQL com o que a pessoa pode ver: avisos do perfil dela e, para um cliente, só os das próprias aplicações."""
        roles = self._inbox_roles(user)
        sql, args = f"min_role IN ({','.join('?' * len(roles))})", list(roles)
        if user.get("client_id") is not None:
            ids = [a["id"] for a in self.p.orgs.visible_apps(user)]
            sql, args = f"{sql} AND app_id IN ({','.join('?' * len(ids)) or 'NULL'})", args + ids
        return sql, args

    def inbox_count(self, user) -> dict[str, Any]:
        scope, args = self._inbox_scope(user)
        rows = self.db.q(f"SELECT i.severity, COUNT(DISTINCT {GROUP}) n FROM inbox i LEFT JOIN inbox_read r ON r.inbox_id=i.id AND r.user=? WHERE r.inbox_id IS NULL AND i.settled_at IS NULL AND {scope} GROUP BY i.severity", (user["username"], *args))
        by = {r["severity"]: r["n"] for r in rows}
        critical, warning = by.get("critical", 0), by.get("warning", 0)
        return {"unread": sum(by.values()), "critical": critical, "warning": warning, "attention": critical + warning}

    def inbox_list(self, user, filt="all", app_id=None, q="", before=None, limit=40) -> dict[str, Any]:
        scope, args = self._inbox_scope(user)
        where = [scope]
        if filt == "unread":
            where.append("r.inbox_id IS NULL AND i.settled_at IS NULL")
        elif filt == "attention":            # o mesmo que o número do menu conta
            where.append("r.inbox_id IS NULL AND i.settled_at IS NULL AND i.severity IN ('critical','warning')")
        elif filt in SEVERITIES:
            where.append("i.severity=?")
            args.append(filt)
        if app_id:
            where.append("i.app_id=?")
            args.append(int(app_id))
        if q:
            where.append("(i.title LIKE ? ESCAPE '\\' OR i.body LIKE ? ESCAPE '\\')")
            like = "%" + str(q)[:60].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [like, like]
        limit = max(1, min(int(limit or 40), 100))
        # primeiro os grupos da página, pelo aviso mais novo de cada um; depois, os avisos deles
        last = self.db.one("SELECT ts, id FROM inbox WHERE id=?", (int(before),)) if before else None
        page = f"SELECT {GROUP} AS g, MAX(i.ts) AS last, MAX(i.id) AS top FROM inbox i LEFT JOIN inbox_read r ON r.inbox_id=i.id AND r.user=? WHERE {' AND '.join(where)} GROUP BY g HAVING (last, top) < (?, ?) ORDER BY last DESC, top DESC LIMIT ?"
        groups = [r["g"] for r in self.db.q(page, (user["username"], *args, *((last["ts"], last["id"]) if last else (1 << 62, 0)), limit + 1))]
        rows = self.db.q(f"""SELECT i.*, {GROUP} AS g, (r.inbox_id IS NOT NULL) AS is_read FROM inbox i LEFT JOIN inbox_read r ON r.inbox_id=i.id AND r.user=?
                             WHERE {' AND '.join(where)} AND g IN ({','.join('?' * len(groups[:limit]))}) ORDER BY i.ts DESC, i.id DESC""", (user["username"], *args, *groups[:limit]))
        members = {}
        for r in rows:
            members.setdefault(r["g"], []).append(r)
        return {"items": [self._inbox_item(members[g]) for g in groups[:limit]], "more": len(groups) > limit, "counts": self.inbox_count(user)}

    @staticmethod
    def _inbox_item(rows) -> dict[Any, Any]:
        """Um aviso, com a data do mais novo. Os de mesmo problema levam em `each` a linha de cada publicação ou aplicação."""
        top = rows[0]
        item = {k: top[k] for k in ("ts", "event", "severity", "title", "body", "link", "app_id", "app_name", "count", "settled_at", "problem")}
        item.update(id=top["id"], read=all(r["is_read"] for r in rows), ids=[r["id"] for r in rows if not r["is_read"]] or [r["id"] for r in rows])
        if len(rows) > 1:
            item["each"] = [{k: r[k] for k in ("id", "ts", "title", "body", "link", "app_id", "app_name", "count")} for r in rows]
        return item

    def inbox_catch_up(self) -> None:
        """Na partida: acerta os avisos gravados antes de existir o assunto e os de uma publicação que terminou com o painel desligado."""
        for r in self.db.q("SELECT id, event, title, link, about FROM inbox WHERE settled_at IS NULL AND severity IN ('critical','warning')"):
            deploy = re.search(r"/pipelines/(\d+)$", r["link"] or "")
            if r["event"] == "approval" and deploy:
                over = not self.db.one("SELECT 1 FROM deployments WHERE id=? AND status='waiting'", (int(deploy[1]),))
            elif not r["about"] and r["event"] in ("alert.firing", "health.down", "job.failed", "test.failed"):
                over = not self.db.one("SELECT 1 FROM alerts WHERE title=? AND resolved_at IS NULL", (r["title"],)) and self.db.one("SELECT 1 FROM alerts WHERE title=?", (r["title"],))
            else:
                continue
            if over:
                self.db.x("UPDATE inbox SET settled_at=? WHERE id=?", (time.time(), r["id"]))

    def inbox_mark(self, user, d):
        scope, args = self._inbox_scope(user)
        if d.get("all"):
            self.db.x(f"INSERT OR IGNORE INTO inbox_read(user,inbox_id) SELECT ?, id FROM inbox WHERE {scope}", (user["username"], *args))
        else:
            ids = d.get("ids")
            if not isinstance(ids, list) or len(ids) > 200 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                raise self.Error("ids inválidos")
            for i in ids:
                if d.get("unread"):
                    self.db.x("DELETE FROM inbox_read WHERE user=? AND inbox_id=?", (user["username"], i))
                else:
                    self.db.x(f"INSERT OR IGNORE INTO inbox_read(user,inbox_id) SELECT ?, id FROM inbox WHERE id=? AND {scope}", (user["username"], i, *args))
        return self.inbox_count(user)

    def inbox_clear(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        self.db.x("DELETE FROM inbox")
        self.db.x("DELETE FROM inbox_read")
        self.db.audit(actor["username"], "notificacoes.limpar", "caixa de entrada")
        return {"ok": True}
