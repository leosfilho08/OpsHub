"""Monitoramento do Ansible: recebe o resultado de cada execução (via plugin de callback), guarda o histórico e alerta
sobre falhas, servidores inalcançáveis, divergência de configuração (drift, --check) e falta de execução recente."""
import json
import time
from typing import Any

from .area import Area
from .words import count

STATUS = ("ok", "changed", "failed")


class AnsibleMixin(Area):
    def ansible_report(self, actor, d, external=False) -> dict[str, Any]:
        """`external`: playbook de um repositório da pessoa. Entra no histórico, mas não diz se os servidores estão no estado que a Opsteira deseja."""
        self.require(actor, "dev")
        pb = str(d.get("playbook", "")).strip()[:200]
        if not pb:
            raise self.Error("informe o playbook")
        nums = {}
        for k in ("ok", "changed", "failed", "unreachable", "skipped"):
            v = d.get(k, 0)
            if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 1_000_000:
                raise self.Error(f"{k} inválido")
            nums[k] = v
        hosts = d.get("hosts", [])
        if not isinstance(hosts, list) or len(hosts) > 500:
            raise self.Error("hosts inválido")
        clean_hosts = []
        for h in hosts:
            if not isinstance(h, dict) or not str(h.get("name", "")):
                raise self.Error("host inválido")
            clean_hosts.append({"name": str(h["name"])[:100], **{k: int(h.get(k, 0)) for k in ("ok", "changed", "failed", "unreachable", "skipped")}})
        fails = [{"host": str(f.get("host", ""))[:100], "task": str(f.get("task", ""))[:200], "msg": str(f.get("msg", ""))[:300]} for f in (d.get("failures") or [])[:30] if isinstance(f, dict)]
        check = 1 if d.get("check_mode") else 0
        status = "failed" if nums["failed"] or nums["unreachable"] else ("changed" if nums["changed"] else "ok")
        rid = self.db.x("""INSERT INTO ansible_runs(playbook,started_at,duration,status,check_mode,ok,changed,failed,unreachable,skipped,hosts,failures,source,created_at,external)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pb, float(d.get("started_at") or time.time()), float(d.get("duration") or 0), status, check, nums["ok"], nums["changed"], nums["failed"], nums["unreachable"],
                         nums["skipped"], json.dumps(clean_hosts), json.dumps(fails), actor["username"], time.time(), 1 if external else 0))
        self.db.audit(actor["username"], "ansible.execucao", pb, f"{status}{' (check)' if check else ''} ok={nums['ok']} changed={nums['changed']} failed={nums['failed']} unreachable={nums['unreachable']}")
        self.ansible_evaluate()
        return {"id": rid, "status": status}

    def _ansible_rows(self, limit=30) -> list[Any]:
        rows = self.db.q("SELECT * FROM ansible_runs ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["hosts"], r["failures"], r["check_mode"] = json.loads(r["hosts"]), json.loads(r["failures"]), bool(r["check_mode"])
        return rows

    def ansible_evaluate(self) -> None:
        last_real = self.db.one("SELECT * FROM ansible_runs WHERE check_mode=0 AND external=0 ORDER BY id DESC LIMIT 1")
        last_check = self.db.one("SELECT * FROM ansible_runs WHERE check_mode=1 AND external=0 ORDER BY id DESC LIMIT 1")
        bad = bool(last_real) and last_real["status"] == "failed"
        detail = ""
        if bad:
            fl = json.loads(last_real["failures"])
            detail = f"{last_real['playbook']}: {count(last_real['failed'], 'falha', 'falhas')}, {count(last_real['unreachable'], 'servidor sem resposta', 'servidores sem resposta')}" + (f". Primeira: {fl[0]['host']} · {fl[0]['task']} — {fl[0]['msg']}" if fl else "")
        self.p.monitoring.set_alert("ansible.failed", bad, "critical", "Última execução do Ansible falhou", detail)
        drift = bool(last_check) and last_check["changed"] > 0 and (not last_real or last_check["id"] > last_real["id"])
        self.p.monitoring.set_alert("ansible.drift", drift, "warning", "Servidores fora do estado desejado (drift)",
                       f"o modo --check de {last_check['playbook'] if last_check else ''} indicou {count(last_check['changed'] if last_check else 0, 'mudança pendente', 'mudanças pendentes')}; rode o playbook para corrigir")
        stale_days = int(self.db.setting("ansible_stale_days") or 14)
        stale = bool(last_real) and (time.time() - last_real["started_at"]) > stale_days * 86400
        self.p.monitoring.set_alert("ansible.stale", stale, "warning", "Ansible sem execução recente", f"a última execução foi há mais de {stale_days} dias; reaplique para manter patches e firewall em dia")

    def ansible_overview(self) -> dict[str, Any]:
        runs = self._ansible_rows(30)
        servers = {s["host"]: s for s in self.db.q("SELECT * FROM servers")}
        latest = {}
        for r in reversed([x for x in runs if not x["check_mode"]]):
            for h in r["hosts"]:
                latest[h["name"]] = {"name": h["name"], "run": r["id"], "at": r["started_at"], "failed": h["failed"] + h["unreachable"], "changed": h["changed"], "ok": h["ok"]}
        hosts = sorted(latest.values(), key=lambda h: h["name"])
        known = set(latest)
        unmanaged = [s["name"] for s in servers.values() if s["name"] not in known and s["host"] not in known]
        last_real = next((r for r in runs if not r["check_mode"]), None)
        return {"runs": runs, "hosts": hosts, "unmanaged_servers": unmanaged, "last": last_real,
                "stale_days": int(self.db.setting("ansible_stale_days") or 14), "alerts": [a for a in self.p.monitoring.alerts()["active"] if a["key"].startswith("ansible.")]}

    def ansible_prometheus(self) -> dict[str, Any]:
        lr = self.db.one("SELECT * FROM ansible_runs WHERE check_mode=0 AND external=0 ORDER BY id DESC LIMIT 1")
        lc = self.db.one("SELECT * FROM ansible_runs WHERE check_mode=1 AND external=0 ORDER BY id DESC LIMIT 1")
        return {"last_ts": int(lr["started_at"]) if lr else 0, "last_ok": (0 if lr["status"] == "failed" else 1) if lr else None,
                "changed": lr["changed"] if lr else 0, "drift": lc["changed"] if lc else 0, "runs": self.db.one("SELECT COUNT(*) n FROM ansible_runs")["n"]}
