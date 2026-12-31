"""Página de status pública de cada organização (sem login) e os avisos que a equipe escreve nela, com início e fim."""
import hmac
import html
import re
import time
from datetime import datetime
from typing import Any

from .area import Area

DAY = 86400
KEEP_ENDED = 90 * DAY
MAX_OPEN = 20


def status_word(st):
    return {"up": "Operacional", "degraded": "Degradado", "down": "Indisponível", "none": "Sem dados"}.get(st, st)


def zone() -> str:
    """O fuso do servidor, para quem lê a página de outro lugar: UTC ou UTC-3."""
    hours = datetime.now().astimezone().utcoffset().total_seconds() / 3600      # type: ignore[union-attr]
    return f"UTC{hours:+g}" if hours else "UTC"


def when(notice, now) -> str:
    """O período em uma frase, do jeito que quem não é técnico lê."""
    day = lambda ts: datetime.fromtimestamp(ts).strftime("%d/%m/%Y às %H:%M")  # noqa: E731
    if notice["starts_at"] > now:
        return f"Programado para {day(notice['starts_at'])}, com término previsto em {day(notice['ends_at'])}"
    return f"Desde {day(notice['starts_at'])}, com término previsto em {day(notice['ends_at'])}"


class StatusPageMixin(Area):
    # ------------------------------------------------------------------ avisos escritos pela equipe
    def _open_notices(self, cid) -> list[dict[str, Any]]:
        now = time.time()
        rows = self.db.q("SELECT * FROM status_notices WHERE (client_id=? OR client_id IS NULL) AND ends_at>? ORDER BY starts_at", (cid, now))
        return [{"title": n["title"], "text": n["text"], "starts_at": n["starts_at"], "ends_at": n["ends_at"], "when": when(n, now)} for n in rows]

    def status_notices(self, actor, cid) -> list[Any]:
        """Os avisos abertos e os dos últimos 90 dias, para a equipe."""
        self.require(actor, "viewer")
        self._client(cid)
        return self.db.q("SELECT * FROM status_notices WHERE (client_id=? OR client_id IS NULL) AND ends_at>? ORDER BY ends_at DESC", (cid, time.time() - KEEP_ENDED))

    def _notice(self, nid):
        n = self.db.one("SELECT * FROM status_notices WHERE id=?", (nid,))
        if not n:
            raise self.Error("aviso não encontrado", 404)
        return n

    def notice_save(self, actor, cid, d, nid=None) -> dict[str, Any]:
        """`everyone`: aparece na página de todas as organizações."""
        self.require(actor, "admin")
        org = self._client(cid)
        if nid is not None and self._notice(nid)["client_id"] not in (cid, None):
            raise self.Error("aviso não encontrado", 404)
        title, text = str(d.get("title") or "").strip()[:120], str(d.get("text") or "").strip()[:2000]
        if not title:
            raise self.Error("escreva o título do aviso", 400, {"field": "title"})
        try:
            start, end = float(d.get("starts_at") or time.time()), float(d.get("ends_at") or 0)
        except (TypeError, ValueError):
            raise self.Error("horário do aviso inválido", 400, {"field": "starts_at"}) from None
        if end <= start:
            raise self.Error("o fim precisa ser depois do início", 400, {"field": "ends_at"})
        if end <= time.time():
            raise self.Error("o fim já passou: escolha um horário à frente", 400, {"field": "ends_at"})
        if end - start > 366 * DAY:
            raise self.Error("um aviso vale por no máximo um ano", 400, {"field": "ends_at"})
        target = None if d.get("everyone") else cid
        if nid is None:
            if self.db.one("SELECT COUNT(*) n FROM status_notices WHERE ends_at>?", (time.time(),))["n"] >= MAX_OPEN:
                raise self.Error(f"já há {MAX_OPEN} avisos abertos: encerre algum antes", 409)
            nid = self.db.x("INSERT INTO status_notices(client_id,title,text,starts_at,ends_at,created_by) VALUES(?,?,?,?,?,?)", (target, title, text, start, end, actor["username"]))
        else:
            self.db.x("UPDATE status_notices SET client_id=?, title=?, text=?, starts_at=?, ends_at=? WHERE id=?", (target, title, text, start, end, nid))
        self.db.x("DELETE FROM status_notices WHERE ends_at<?", (time.time() - KEEP_ENDED,))
        self.db.audit(actor["username"], "status.aviso", "todas as organizações" if target is None else org["name"], title)
        return {"id": nid}

    def notice_end(self, actor, cid, nid) -> dict[str, Any]:
        """Encerra agora o que está valendo; o que ainda não começou é apagado."""
        self.require(actor, "admin")
        n, now = self._notice(nid), time.time()
        if n["client_id"] not in (cid, None):
            raise self.Error("aviso não encontrado", 404)
        if n["starts_at"] > now:
            self.db.x("DELETE FROM status_notices WHERE id=?", (nid,))
        else:
            self.db.x("UPDATE status_notices SET ends_at=? WHERE id=? AND ends_at>?", (now, nid, now))
        self.db.audit(actor["username"], "status.aviso_encerrado", "", n["title"])
        return {"ok": True}

    # ------------------------------------------------------------------ a página
    def public_status(self, key) -> dict[str, Any]:
        """key = '<slug>-<token>'. Compara em tempo constante e só devolve dados que o cliente pode ver."""
        key = key or ""
        # o token tem sempre 16 caracteres (token_urlsafe(12)); o identificador pode ter hífens, então separamos pelo fim
        if not 20 <= len(key) <= 60 or key[-17] != "-" or not re.match(r"^[A-Za-z0-9_-]{16}$", key[-16:]) or not re.match(r"^[a-z0-9-]{3,40}$", key[:-17]):
            raise self.Error("página não encontrada", 404)
        c = self.db.one("SELECT * FROM clients WHERE slug=?", (key[:-17],))
        if not c or not c["status_public"] or not hmac.compare_digest(c["status_token"], key[-16:]):
            raise self.Error("página não encontrada", 404)
        apps = self.db.q("SELECT * FROM apps WHERE client_id=? AND preview_of IS NULL ORDER BY name", (c["id"],))
        items = []
        for a in apps:
            days = self._daily_uptime(a["id"])
            vals = [d["pct"] for d in days if d["pct"] is not None]
            items.append({"name": a["name"], "status": self._app_state(a), "uptime_30d": round(sum(vals) / len(vals), 2) if vals else None, "days": days})
        states = [i["status"] for i in items if i["status"] != "none"]
        overall = "none" if not states else ("down" if "down" in states and all(s == "down" for s in states) else ("degraded" if any(s != "up" for s in states) else "up"))
        incidents = [{"app": self.db.one("SELECT name FROM apps WHERE id=?", (x["app_id"],))["name"], "start": x["start"], "end": x["end"], "minutes": x["minutes"]}
                     for x in self._incidents([a["id"] for a in apps])]
        return {"client": c["title"] or c["name"], "overall": overall, "overall_label": status_word(overall), "apps": items, "incidents": incidents, "notices": self._open_notices(c["id"]), "updated_at": time.time()}

    def public_status_html(self, key) -> str:
        d = self.public_status(key)
        e = html.escape
        col = {k: f"var(--{k})" for k in ("up", "degraded", "down", "none")}

        def bars(days) -> str:
            return "".join(f'<i title="{e(x["day"])}: {"sem dados" if x["pct"] is None else str(x["pct"]) + "%"}" style="background:{col["none"] if x["pct"] is None else (col["up"] if x["pct"] >= 99.5 else (col["degraded"] if x["pct"] >= 95 else col["down"]))}"></i>' for x in days)
        rows = "".join(f'<section><div class="r"><b>{e(a["name"])}</b><span style="color:{col[a["status"]]}">{e(status_word(a["status"]))}</span></div><div class="bars">{bars(a["days"])}</div>'
                       f'<small>Disponibilidade nos últimos 30 dias: {"—" if a["uptime_30d"] is None else str(a["uptime_30d"]) + "%"}</small></section>' for a in d["apps"]) or "<section>Nenhum serviço publicado.</section>"
        inc = "".join(f'<li>{e(i["app"])}: fora do ar por {i["minutes"]:g} min em {datetime.fromtimestamp(i["start"]).strftime("%d/%m/%Y %H:%M")}{"" if i["end"] else " (em andamento)"}</li>' for i in d["incidents"]) or "<li>Nenhum incidente nos últimos 30 dias.</li>"
        notices = "".join(f'<article class="note"><b>{e(n["title"])}</b><small>{e(n["when"])}</small>{"<p>" + e(n["text"]) + "</p>" if n["text"] else ""}</article>' for n in d["notices"])
        b = self.p.access.brand()
        brandbar = ('<div class="bk">' + (f'<img src="{e(b["logo_url"])}" alt="" style="height:26px;max-width:160px;object-fit:contain">') + (f'<b>{e(b["name"])}</b>' if b["logo_mode"] != "wordmark" or not b["logo"] else "") + '</div>')
        return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><meta http-equiv="refresh" content="60"><title>Status · {e(d["client"])}</title>
<style>:root{{color-scheme:light dark;--bg:light-dark(#fbfbfc,#0d0e12);--card:light-dark(#fff,#14161b);--line:light-dark(#e3e5ea,#292d36);--text:light-dark(#1b1d22,#e6e8ed);--muted:light-dark(#5c6270,#9ba1ae);--up:light-dark(#1a7f4b,#4cb782);--degraded:light-dark(#9a5b00,#e2a13c);--down:light-dark(#c62a2f,#f2777a);--none:light-dark(#c3c7d0,#3a3f4b)}}
body{{font:15px/1.5 Inter,-apple-system,system-ui,"Segoe UI",sans-serif;margin:0;background:var(--bg);color:var(--text)}}main{{max-width:720px;margin:0 auto;padding:40px 18px}}h1{{font-size:24px;font-weight:600;letter-spacing:-.02em;margin:0 0 4px}}h2{{font-size:16px;font-weight:600;margin:32px 0 10px}}
.sub,small,footer{{color:var(--muted)}}.banner{{margin:20px 0;padding:14px 18px;border:1px solid var(--line);border-left:3px solid {col[d["overall"]]};border-radius:6px;background:var(--card);font-weight:600}}
.note{{margin:20px 0 0;padding:14px 18px;border:1px solid var(--line);border-left:3px solid var(--degraded);border-radius:6px;background:var(--card)}}.note small{{display:block}}.note p{{margin:8px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}}
.list{{border:1px solid var(--line);border-radius:6px;background:var(--card)}}section{{padding:16px 18px}}section+section{{border-top:1px solid var(--line)}}.r{{display:flex;justify-content:space-between;gap:8px}}.r span{{font-size:13px;font-weight:500}}.bars{{display:flex;gap:2px;margin:12px 0 8px;height:26px}}.bars i{{flex:1;border-radius:2px}}
small{{font-size:13px}}ul{{margin:0;padding:0;list-style:none}}li{{padding:10px 0;border-bottom:1px solid var(--line)}}.bk{{display:flex;gap:10px;align-items:center;margin-bottom:24px;color:var(--muted)}}footer{{margin-top:32px;font-size:12px}}</style></head>
<body><main>{brandbar}<h1>{e(d["client"])}</h1><div class="sub">Estado dos serviços</div>{notices}<div class="banner">{e(d["overall_label"])}</div><div class="list">{rows}</div><h2>Incidentes recentes</h2><ul>{inc}</ul>
<footer>Atualizado em {datetime.fromtimestamp(d["updated_at"]).strftime("%d/%m/%Y %H:%M")} · horários em {zone()} · a página se atualiza sozinha a cada minuto.</footer></main></body></html>"""
