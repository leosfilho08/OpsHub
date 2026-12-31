"""Auditoria: busca, exportação e tempo de guarda.

Os registros ficam para sempre até um administrador escolher um prazo. Apagar não tem volta, por isso a escolha diz antes quantos
registros saem, exige confirmação e deixa o próprio registro do que foi feito."""
import csv
import io
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .area import Area
from .clients import csv_safe
from .words import count

DAY = 86400
FOREVER = 0
MIN_DAYS, MAX_DAYS = 30, 3650
PAGE_MAX = 200
CODES_MAX = 300
BY_APP = ("app.alterada", "env.alterada", "env.revelada", "pipeline.codigo", "projeto.publicacao_adiada", "webhook.rejeitado")      # alvo gravado só com o número da aplicação
EXPORT_MAX = 200_000                       # o arquivo é montado na memória
COLUMNS = "id,ts,user,action,target,detail,ip"


def _like(text) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class AuditLogMixin(Area):
    def _audit_where(self, f) -> tuple[str, list[Any]]:
        """Filtros da tela → (condição SQL, parâmetros). Os valores do usuário só entram como parâmetro."""
        cond = ["1=1"]
        args: list[Any] = []
        for key, sql in (("since", "ts>=?"), ("until", "ts<?"), ("before", "id<?")):
            if f.get(key):
                try:
                    args.append(float(f[key]))
                except ValueError:
                    raise self.Error("período inválido") from None
                cond.append(sql)
        if f.get("user"):
            cond.append("user=?")
            args.append(f["user"])
        if f.get("area"):
            cond.append("action LIKE ? ESCAPE '\\'")
            args.append(_like(f["area"] + ".")[1:])
        if str(f.get("q") or "").strip():
            named = [c for c in str(f.get("codes") or "").split(",") if c][:CODES_MAX]      # ações cujo nome na tela tem o texto buscado
            cond.append(f"(action IN ({','.join('?' * len(named)) or 'NULL'}) OR (COALESCE(user,'')||' '||action||' '||COALESCE(target,'')||' '||COALESCE(detail,'')||' '||COALESCE(ip,'')) LIKE ? ESCAPE '\\'"
                        f" OR (action IN ({','.join('?' * len(BY_APP))}) AND target IN (SELECT CAST(id AS TEXT) FROM apps WHERE name LIKE ? ESCAPE '\\')))")
            text = _like(str(f["q"]).strip()[:100])
            args += [*named, text, *BY_APP, text]
        return " AND ".join(cond), args

    def audit_log(self, filters=None, limit=PAGE_MAX) -> list[Any]:
        """Uma página, do mais novo ao mais antigo; `before` (id do último recebido) traz a seguinte."""
        where, args = self._audit_where(filters or {})
        return self.db.q(f"SELECT {COLUMNS} FROM audit WHERE {where} ORDER BY id DESC LIMIT ?", (*args, limit))  # nosec B608: condição montada só com textos fixos

    def audit_page(self, filters) -> list[Any]:
        """Uma página para a tela: `about` dá o nome da aplicação quando o alvo foi gravado só com um número."""
        try:
            size = max(1, min(int(filters.get("limit") or PAGE_MAX), PAGE_MAX))
        except ValueError:
            size = PAGE_MAX
        rows = self.audit_log(filters, size)
        apps = {str(a["id"]): a["name"] for a in self.db.q("SELECT id,name FROM apps")}
        dbs = {str(d["id"]): d["name"] for d in self.db.q("SELECT id,name FROM databases")}
        deploys = {r["target"][1:] for r in rows if re.fullmatch(r"#\d+", r["target"] or "")}
        owner = {str(d["id"]): d["app_id"] for d in self.db.q(f"SELECT id,app_id FROM deployments WHERE id IN ({','.join('?' * len(deploys)) or 'NULL'})", list(deploys))}
        for r in rows:
            target = r["target"] or ""
            if r["action"] in BY_APP:
                r["about"] = apps.get(target) or f"aplicação {target}, já removida"
            elif r["action"] == "banco.desvinculado" and "↔" in target:
                a, d = target.split("↔", 1)
                r["about"] = f"{dbs.get(d) or f'banco {d}, já removido'} de {apps.get(a) or f'aplicação {a}, já removida'}"
            elif target[1:] in owner:
                r["about"] = f"{apps.get(str(owner[target[1:]])) or 'aplicação já removida'}, publicação {target}"
        return rows

    def audit_info(self) -> dict[str, Any]:
        """O que a tela precisa para montar os filtros e mostrar o tempo de guarda."""
        r = self.db.one("SELECT COUNT(*) n, MIN(ts) oldest FROM audit")
        return {"total": r["n"], "oldest": r["oldest"], "retention_days": self.audit_retention(),
                "users": [x["user"] for x in self.db.q("SELECT DISTINCT user FROM audit WHERE user<>'' ORDER BY user COLLATE NOCASE")],
                "areas": sorted({x["action"].split(".")[0] for x in self.db.q("SELECT DISTINCT action FROM audit")})}

    # ------------------------------------------------------------------ exportação
    def audit_export(self, actor, fmt, filters) -> tuple[str, str]:
        """Todos os registros do filtro → (texto, tipo). As horas saem no fuso de quem pediu (`tz`: minutos em relação a UTC)."""
        self.require(actor, "admin")
        if fmt not in ("csv", "json"):
            raise self.Error("formato: csv ou json")
        try:
            zone = timezone(timedelta(minutes=int(filters.get("tz") or 0)))
        except ValueError:
            raise self.Error("fuso horário inválido") from None
        rows = self.audit_log({k: v for k, v in filters.items() if k != "before"}, EXPORT_MAX + 1)
        if len(rows) > EXPORT_MAX:
            raise self.Error(f"são mais de {EXPORT_MAX} registros; escolha um período menor e exporte em partes")
        self.db.audit(actor["username"], "auditoria.exportada", fmt, count(len(rows), "registro", "registros"))
        when = [datetime.fromtimestamp(r["ts"], zone) for r in rows]
        if fmt == "json":
            return json.dumps([{**r, "when": w.isoformat(timespec="seconds")} for r, w in zip(rows, when)], ensure_ascii=False, indent=1), "application/json"
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")                       # ponto e vírgula e BOM: o Excel em português abre com colunas e acentos certos
        w.writerow([f"quando ({zone})", "usuario", "acao", "alvo", "detalhe", "ip"])
        for r, d in zip(rows, when):
            w.writerow([d.strftime("%Y-%m-%d %H:%M:%S"), *(csv_safe(r[k] or "") for k in ("user", "action", "target", "detail", "ip"))])
        return "\ufeff" + buf.getvalue(), "text/csv"

    # ------------------------------------------------------------------ tempo de guarda
    def audit_retention(self) -> int:
        return int(self.db.setting("audit_retention_days") or FOREVER)

    def _audit_older_than(self, days, now=None) -> tuple[Any]:
        return ((now or time.time()) - days * DAY,)

    def audit_retention_preview(self, days) -> dict[str, Any]:
        """Quantos registros seriam apagados agora com esse prazo."""
        days = self._audit_days(days)
        return {"days": days, "would_delete": self.db.one("SELECT COUNT(*) n FROM audit WHERE ts<?", self._audit_older_than(days))["n"] if days else 0}

    def _audit_days(self, days):
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise self.Error("prazo inválido") from None
        if days != FOREVER and not MIN_DAYS <= days <= MAX_DAYS:
            raise self.Error(f"prazo: guardar tudo (0) ou de {MIN_DAYS} a {MAX_DAYS} dias")
        return days

    def set_audit_retention(self, actor, days, confirm=False) -> dict[str, Any]:
        self.require(actor, "admin")
        plan, old = self.audit_retention_preview(days), self.audit_retention()
        if plan["would_delete"] and confirm is not True:
            raise self.Error(f"esse prazo apaga {count(plan['would_delete'], 'registro', 'registros')} agora, sem volta; confirme para continuar", 409, {"would_delete": plan["would_delete"]})
        self.db.set_setting("audit_retention_days", str(plan["days"]))
        label = lambda d: f"{d} dias" if d else "guardar tudo"
        self.db.audit(actor["username"], "auditoria.prazo", "painel", f"{label(old)} → {label(plan['days'])}")
        return {**self.audit_info(), "deleted": self.audit_cleanup()}

    def audit_cleanup(self, now=None):
        """Apaga o que passou do prazo e registra quantos saíram. Sem prazo escolhido, não apaga nada."""
        days = self.audit_retention()
        if not days:
            return 0
        with self.db.lock:
            n = self.db.conn.execute("DELETE FROM audit WHERE ts<?", self._audit_older_than(days, now)).rowcount
        if n:
            self.db.audit("sistema", "auditoria.limpeza", "painel", f"{count(n, 'registro apagado', 'registros apagados')} com mais de {days} dias")
        return n
