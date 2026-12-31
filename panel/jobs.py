"""Tipos de aplicação além do site: WORKER (processo contínuo, sem porta) e CRON (comando agendado). COMPOSE mora em composeapp.py."""
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .area import Area
from .usage import mem_mb

KINDS = ("web", "worker", "cron", "compose")
ALIASES = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]
NAMES = {3: {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}, 4: {d: i for i, d in enumerate("sun mon tue wed thu fri sat".split())}}

WEEKDAYS = ("domingo", "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado")


class CronError(ValueError):
    pass


def _field(txt, idx) -> set[Any]:
    lo, hi = RANGES[idx]
    out = set()
    for part in txt.lower().split(","):
        if not part:
            raise CronError("campo vazio")
        step = 1
        if "/" in part:
            part, st = part.split("/", 1)
            if not st.isdigit() or int(st) < 1:
                raise CronError(f"passo inválido: /{st}")
            step = int(st)
        if part == "*":
            a, b = lo, hi
        else:
            if "-" in part:
                x, y = part.split("-", 1)
            else:
                x = y = part
            def num(v) -> int:
                v = NAMES.get(idx, {}).get(v, v)
                if not str(v).isdigit():
                    raise CronError(f"valor inválido: {v}")
                return int(v)
            a, b = num(x), num(y)
            if "/" in txt and "-" not in part and part != "*" and x == y and step != 1:
                b = hi
        if a < lo or b > hi or a > b:
            raise CronError(f"valor fora do intervalo {lo}-{hi}: {part}")
        out.update(range(a, b + 1, step))
    if idx == 4:
        out = {0 if v == 7 else v for v in out}
    return out


def parse(expr) -> dict[str, Any]:
    """Expressão cron de 5 campos (min hora dia mês dia-da-semana) ou @hourly/@daily/@weekly/@monthly. Devolve os conjuntos."""
    e = ALIASES.get(expr.strip().lower(), expr.strip())
    parts = e.split()
    if len(parts) != 5:
        raise CronError("use 5 campos: minuto hora dia mês dia-da-semana (ex.: 0 3 * * *)")
    sets = [_field(p, i) for i, p in enumerate(parts)]
    return {"min": sets[0], "hour": sets[1], "dom": sets[2], "mon": sets[3], "dow": sets[4], "dom_star": parts[2] == "*", "dow_star": parts[4] == "*"}


def matches(c, t) -> bool:
    dom_ok, dow_ok = t.day in c["dom"], ((t.weekday() + 1) % 7) in c["dow"]
    day_ok = (dom_ok and dow_ok) if (c["dom_star"] or c["dow_star"]) else (dom_ok or dow_ok)   # regra do cron: dia do mês OU da semana quando ambos restritos
    return t.minute in c["min"] and t.hour in c["hour"] and t.month in c["mon"] and day_ok


def next_runs(expr, after=None, n=3, tz=None) -> list[Any]:
    c = parse(expr)
    t = (after or datetime.now(tz)).replace(second=0, microsecond=0) + timedelta(minutes=1)
    out, limit = [], t + timedelta(days=370)
    whole_day = {**c, "min": range(60), "hour": range(24)}
    while len(out) < n and t < limit:
        if not matches(whole_day, t):        # o dia não serve: pula direto para o próximo
            t = t.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        if matches(c, t):
            out.append(t)
        t += timedelta(minutes=1)
    return out


def describe(expr):
    try:
        e = ALIASES.get(expr.strip().lower(), expr.strip())
        m, h, dom, mon, dow = e.split()
        if e == "* * * * *":
            return "a cada minuto"
        if m.startswith("*/") and (h, dom, mon, dow) == ("*", "*", "*", "*"):
            return f"a cada {m[2:]} minutos"
        if m.isdigit() and h == "*" and (dom, mon, dow) == ("*", "*", "*"):
            return f"toda hora, no minuto {m}"
        if m.isdigit() and h.isdigit() and (dom, mon, dow) == ("*", "*", "*"):
            return f"todo dia às {int(h):02d}:{int(m):02d}"
        if m.isdigit() and h.isdigit() and dom == "*" and mon == "*" and re.fullmatch(r"[0-7](,[0-7])*", dow):
            days = [WEEKDAYS[int(x) % 7] for x in dow.split(",")]
            return ("todo " if days[0] in ("sábado", "domingo") else "toda ") + (", ".join(days[:-1]) + " e " if len(days) > 1 else "") + f"{days[-1]} às {int(h):02d}:{int(m):02d}"
        if m.isdigit() and h.isdigit() and dom.isdigit() and mon == "*" and dow == "*":
            return f"todo dia {int(dom)} do mês às {int(h):02d}:{int(m):02d}"
        if m.isdigit() and h.isdigit() and dom == "*" and mon == "*" and dow != "*":
            return f"às {int(h):02d}:{int(m):02d} nos dias da semana {dow}"
        return e
    except Exception:  # noqa: BLE001
        return expr


class JobsMixin(Area):
    job_timeout = 3600
    _cron_last = None

    def _tz(self):
        name = self.db.setting("timezone")
        if name:
            try:
                return ZoneInfo(name)
            except Exception:  # noqa: BLE001
                return None
        return None

    def clock(self) -> dict[str, Any]:
        """Fuso usado nos agendamentos e no horário para publicar, e que horas são nele."""
        return {"timezone": self.db.setting("timezone"), "now": f"{datetime.now(self._tz()):%H:%M}", "name": self.db.setting("timezone") or time.tzname[time.localtime().tm_isdst > 0]}

    def set_timezone(self, actor, name) -> dict[str, Any]:
        self.require(actor, "admin")
        name = str(name or "").strip()
        try:
            name and ZoneInfo(name)
        except (OSError, ValueError, KeyError):         # não existe, ou tenta sair da pasta dos fusos
            raise self.Error("fuso horário desconhecido (ex.: America/Sao_Paulo)") from None
        self.db.set_setting("timezone", name)
        self.db.audit(actor["username"], "config.fuso", name or "do servidor")
        return self.clock()

    def validate_schedule(self, expr) -> str:
        if not str(expr or "").strip():
            raise self.Error("informe o agendamento (ex.: 0 3 * * * = todo dia às 03:00)")
        try:
            parse(expr)
        except CronError as e:
            raise self.Error(f"agendamento inválido: {e}") from None
        return str(expr).strip()

    def cron_preview(self, expr) -> dict[str, Any]:
        try:
            runs = next_runs(expr, datetime.now(self._tz()), 3, self._tz())
        except CronError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "text": describe(expr), "next": [r.strftime("%d/%m/%Y %H:%M") for r in runs]}

    def job_runs(self, app_id, limit=30) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        rows = self.db.q("SELECT id,trigger,status,started_at,finished_at FROM cron_runs WHERE app_id=? ORDER BY id DESC LIMIT ?", (app_id, limit))
        nxt = None
        if a["kind"] == "cron" and a["schedule"]:
            try:
                nxt = next_runs(a["schedule"], datetime.now(self._tz()), 1, self._tz())[0].strftime("%d/%m/%Y %H:%M")
            except Exception:  # noqa: BLE001
                nxt = None
        return {"runs": rows, "next": nxt, "schedule": a["schedule"], "text": describe(a["schedule"]) if a["schedule"] else "", "command": a["run_command"]}

    def job_run_log(self, run_id):
        r = self.db.one("SELECT * FROM cron_runs WHERE id=?", (run_id,))
        if not r:
            raise self.Error("execução não encontrada", 404)
        return r

    def once_memory(self, a):
        """Limite do comando que roda uma vez (release e tarefa agendada): PANEL_RELEASE_MEMORY, ou a memória da aplicação se for maior."""
        return max(self.cfg.release_memory, a["memory"] or "", key=lambda text: mem_mb(text) or 0)

    def run_job(self, app_id, trigger="schedule", actor=None, wait=False) -> int:
        a = self.p.apps.get_app(app_id)
        if a["kind"] != "cron":
            raise self.Error("esta aplicação não é um cron job", 409)
        cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        if not cur or not cur["image"]:
            raise self.Error("publique o cron job antes de executar (publique)", 409)
        if not self.engine.image_exists(cur["image"]):
            raise self.Error("a imagem foi removida; publique de novo", 410)
        with self.p._mu:
            if ("job", app_id) in self.p._running:
                raise self.Error("este job já está em execução", 409)
            self.p._running.add(("job", app_id))
        rid = self.db.x("INSERT INTO cron_runs(app_id,trigger,status,started_at) VALUES(?,?,?,?)", (app_id, trigger, "running", time.time()))

        def go() -> None:
            try:
                env = {**self.p.vaults.runtime_env(app_id, fresh=False), **self.p.apps.version_env(self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],)))}
                ok, out = self.engine.run_release(cur["image"], a["run_command"], env, self.p.apps.volume_mounts(app_id), timeout=self.job_timeout, runtime=self.p.security.runtime_for(a, self.engine), memory=self.once_memory(a))
            except Exception as e:  # noqa: BLE001
                ok, out = False, f"erro: {e}"
            self.db.x("UPDATE cron_runs SET status=?, finished_at=?, log=? WHERE id=?", ("success" if ok else "failed", time.time(), str(out)[-6000:], rid))
            self.db.x("DELETE FROM cron_runs WHERE app_id=? AND id NOT IN (SELECT id FROM cron_runs WHERE app_id=? ORDER BY id DESC LIMIT 100)", (app_id, app_id))
            self.p.monitoring.set_alert(f"job.failed:{app_id}", not ok, "warning", f"Cron job {a['name']} falhou", (str(out)[-200:] or "sem saída"), "job.failed", "alert.resolved")
            with self.p._mu:
                self.p._running.discard(("job", app_id))
        who = actor.get("username") if isinstance(actor, dict) else actor
        if who:
            try:
                self.db.audit(who, "job.executado", a["name"], f"#{rid}")
            except Exception:  # noqa: BLE001
                pass
        t = threading.Thread(target=go, daemon=True, name=f"job-{app_id}")
        t.start()
        if wait:
            t.join(30)
        return rid

    def cron_tick(self, now=None) -> list[Any]:
        """Chamado a cada ~30 s: dispara os jobs cujo minuto chegou (uma vez por minuto, sem sobreposição)."""
        t = (now or datetime.now(self._tz())).replace(second=0, microsecond=0)
        last = self._cron_last
        if last is None:
            last = self._cron_last = {}
        fired = []
        for a in self.db.q("SELECT * FROM apps WHERE kind='cron' AND schedule!='' AND current_deployment_id IS NOT NULL AND stopped_at IS NULL"):
            if last.get(a["id"]) == t:
                continue
            try:
                if not matches(parse(a["schedule"]), t):
                    continue
            except CronError:
                continue
            last[a["id"]] = t
            try:
                fired.append(self.run_job(a["id"], "schedule"))
            except Exception:  # noqa: BLE001
                continue
        return fired
