"""Modelos de tarefa do Ansible: uma execução pronta para rodar com um clique, num horário marcado ou depois que outra termina bem.

- só administrador cria e muda um modelo; desenvolvedor roda os que não aplicam nada (nem na sequência);
- a agenda e a sequência passam por uma fila no banco: se o Ansible estiver ocupado, a tarefa espera a vez, mesmo que o painel reinicie;
- variáveis secretas ficam cifradas, nunca voltam para a tela e são mascaradas no log.
"""
import json
import re
import threading
import time
from datetime import datetime
from typing import Any

from .area import Area
from .ansiblejobs import AnsibleJobsMixin
from .errors import whole
from .jobs import CronError, describe, matches, next_runs, parse

VAR_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
QUEUE_MAX_WAIT = 6 * 3600
GOOD = ("success", "drift")            # uma simulação que achou mudanças também terminou bem
MODES = ("syntax", "check", "apply")


class AnsibleTasksMixin(Area):
    _ans_queue_mu = threading.Lock()

    # ------------------------------------------------------------------ leitura
    def _ans_task(self, tid):
        t = self.db.one("SELECT * FROM ansible_tasks WHERE id=?", (tid,))
        if not t:
            raise self.Error("modelo não encontrado", 404)
        for k in ("tags", "limit_hosts", "groups_map", "vars", "options"):
            t[k] = json.loads(t[k])
        return t

    def _ans_task_request(self, t) -> dict[str, Any]:
        """O pedido de execução que o modelo representa."""
        return {"mode": t["mode"], "repo": t["repo_id"], "playbook": t["playbook"], "tags": t["tags"], "limit": t["limit_hosts"], "groups": t["groups_map"], **t["options"]}

    def _ans_sequence(self, tid) -> list[Any]:
        """O modelo e os que vêm depois dele, na ordem."""
        out, seen = [], set()
        while tid and tid not in seen:
            seen.add(tid)
            t = self._ans_task(tid)
            out.append(t)
            tid = t["next_id"]
        return out

    def ansible_tasks(self, actor) -> dict[str, Any]:
        self.require(actor, "viewer")
        now, tz, out = datetime.now(self.p.testing._tz()), self.p.testing._tz(), []
        repos = {r["id"]: r["name"] for r in self.db.q("SELECT id, name FROM ansible_repos")}
        queued = {q["task_id"] for q in self.db.q("SELECT task_id FROM ansible_queue")}
        for row in self.db.q("SELECT id FROM ansible_tasks ORDER BY name"):
            t = self._ans_task(row["id"])
            seq = self._ans_sequence(t["id"])
            last = self.db.one("SELECT * FROM ansible_jobs WHERE task_id=? ORDER BY id DESC LIMIT 1", (t["id"],))
            problem = ""
            try:
                self._ans_plan(t["mode"], self._ans_task_request(t), {"vars": t["vars"]})
            except self.Error as e:
                problem = str(e)
            nxt = next_runs(t["schedule"], now, 1, tz) if t["schedule"] and t["schedule_on"] else []
            out.append({**{k: t[k] for k in ("id", "name", "description", "playbook", "mode", "tags", "schedule", "next_id", "created_by")}, "repo": t["repo_id"], "repo_name": repos.get(t["repo_id"], ""),
                        "limit": t["limit_hosts"], "groups": t["groups_map"], "options": t["options"], "schedule_on": bool(t["schedule_on"]),
                        "vars": [{"name": v["name"], "secret": v["secret"], "value": "" if v["secret"] or actor["role"] != "admin" else v["value"]} for v in t["vars"]],
                        "schedule_text": describe(t["schedule"]) if t["schedule"] else "", "next_run": nxt[0].timestamp() if nxt else None, "next_run_text": nxt[0].strftime("%d/%m/%Y %H:%M") if nxt else "",
                        "sequence": [x["name"] for x in seq[1:]], "applies": any(x["mode"] == "apply" for x in seq), "queued": t["id"] in queued, "problem": problem, "last": self._ans_job_row(last) if last else None})
        return {"tasks": out, "running": bool(AnsibleJobsMixin._ans_current)}

    # ------------------------------------------------------------------ gravação
    def _ans_task_vars(self, items, old) -> list[Any]:
        kept = {v["name"]: v["value"] for v in old if v["secret"]}
        if not isinstance(items, list) or len(items) > 50:
            raise self.Error("variáveis inválidas")
        out = []
        for v in items:
            name = str(v.get("name", "")).strip() if isinstance(v, dict) else ""
            if not VAR_RX.fullmatch(name):
                raise self.Error(f"nome de variável inválido: “{name[:40]}” (letras, números e _)")
            if name in {x["name"] for x in out}:
                raise self.Error(f"variável repetida: {name}")
            secret = v.get("secret") is True
            value = str(v.get("value") or "")
            if secret and not value:
                value = kept.get(name, "")
                if not value:
                    raise self.Error(f"informe o valor de {name}")
            if len(value) > 4000 or re.search(r"[\x00-\x1f]", value) or "{{" in value or "{%" in value:
                raise self.Error(f"valor inválido em {name}: use uma linha só, sem {{{{ }}}}")
            if secret and len(value) < 4:
                raise self.Error(f"{name}: um segredo precisa de 4 caracteres ou mais para ser escondido no log")
            out.append({"name": name, "value": value, "secret": secret})
        return out

    def ansible_task_save(self, actor, tid, d) -> dict[str, Any]:
        self.require(actor, "admin")
        old = self._ans_task(tid) if tid else {"id": 0, "vars": []}
        name, desc, mode = str(d.get("name", "")).strip(), str(d.get("description", "")).strip()[:300], str(d.get("mode", "check"))
        if not 1 <= len(name) <= 80 or re.search(r"[\x00-\x1f]", name):
            raise self.Error("dê um nome de até 80 caracteres ao modelo")
        if self.db.one("SELECT 1 FROM ansible_tasks WHERE name=? AND id<>?", (name, old["id"])):
            raise self.Error("já existe um modelo com esse nome", 409)
        if mode not in MODES:
            raise self.Error("modo inválido")
        repo = whole(d["repo"], "repositório") if d.get("repo") else None
        variables = self._ans_task_vars(d.get("vars") or [], old["vars"]) if repo else []
        update = not repo and d.get("playbook") == "update"
        opts = d.get("options") or {}
        options = {"version": str(opts.get("version") or ""), "restore_db": bool(opts.get("restore_db"))} if update else {}
        req = {"repo": repo, "playbook": d.get("playbook", "site"), "tags": [] if update else d.get("tags"), "limit": [] if update else d.get("limit"), "groups": d.get("groups"), **options}
        run = self._ans_plan(mode, req, {"vars": variables})       # se não rodaria agora, não deixa salvar
        sched = self.p.testing.validate_schedule(d["schedule"]) if str(d.get("schedule") or "").strip() else ""
        if sched and not next_runs(sched, datetime.now(self.p.testing._tz()), 1, self.p.testing._tz()):
            raise self.Error("esse agendamento nunca acontece")
        nxt = whole(d["next_id"], "próximo modelo") if d.get("next_id") else None
        if nxt and (nxt == tid or tid in [t["id"] for t in self._ans_sequence(nxt)]):
            raise self.Error("a sequência voltaria para este mesmo modelo e nunca terminaria")
        row = (name, desc, repo, run["playbook"], mode, json.dumps(run["tags"]), json.dumps(run["limit"]), json.dumps(run["groups"]), self.db.seal(json.dumps(variables)), json.dumps(options),
               sched, 1 if sched and d.get("schedule_on", True) else 0, nxt, time.time())
        if tid:
            self.db.x("UPDATE ansible_tasks SET name=?,description=?,repo_id=?,playbook=?,mode=?,tags=?,limit_hosts=?,groups_map=?,vars=?,options=?,schedule=?,schedule_on=?,next_id=?,updated_at=? WHERE id=?", (*row, tid))
        else:
            tid = self.db.x("INSERT INTO ansible_tasks(name,description,repo_id,playbook,mode,tags,limit_hosts,groups_map,vars,options,schedule,schedule_on,next_id,updated_at,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (*row, actor["username"], time.time()))
        self.db.audit(actor["username"], "ansible.modelo.alterado" if old["id"] else "ansible.modelo.criado", name, f"{run['playbook']}:{mode}" + (f" agenda={sched}" if sched else "") + (f" depois=#{nxt}" if nxt else ""))
        return {"id": tid}

    def ansible_task_delete(self, actor, tid) -> dict[str, Any]:
        self.require(actor, "admin")
        t = self._ans_task(tid)
        self.db.x("UPDATE ansible_tasks SET next_id=NULL WHERE next_id=?", (tid,))
        self.db.x("DELETE FROM ansible_queue WHERE task_id=?", (tid,))
        self.db.x("DELETE FROM ansible_tasks WHERE id=?", (tid,))
        self.db.audit(actor["username"], "ansible.modelo.removido", t["name"])
        return {"ok": True}

    def ansible_task_schedule(self, actor, tid, on) -> dict[str, Any]:
        self.require(actor, "admin")
        t = self._ans_task(tid)
        if on and not t["schedule"]:
            raise self.Error("este modelo não tem horário definido")
        self.db.x("UPDATE ansible_tasks SET schedule_on=? WHERE id=?", (1 if on else 0, tid))
        if not on:
            self.db.x("DELETE FROM ansible_queue WHERE task_id=? AND trigger='agenda'", (tid,))
        self.db.audit(actor["username"], "ansible.modelo.agenda", t["name"], "ligada" if on else "pausada")
        return {"ok": True}

    # ------------------------------------------------------------------ execução
    def _ans_task_start(self, actor, t, trigger) -> dict[str, Any]:
        return self.ansible_start(actor, self._ans_task_request(t), task={"id": t["id"], "name": t["name"], "vars": t["vars"], "trigger": trigger})

    def ansible_task_run(self, actor, tid) -> dict[str, Any]:
        self.require(actor, "admin" if any(t["mode"] == "apply" for t in self._ans_sequence(tid)) else "dev")
        return self._ans_task_start(actor, self._ans_task(tid), "manual")

    def _ans_enqueue(self, tid, actor, trigger) -> None:
        if not self.db.one("SELECT 1 FROM ansible_queue WHERE task_id=?", (tid,)):
            self.db.x("INSERT INTO ansible_queue(task_id,actor,trigger,created_at) VALUES(?,?,?,?)", (tid, actor, trigger, time.time()))

    def ansible_after(self, task, status, user) -> None:
        """Fim de uma execução: põe a próxima da sequência na fila e chama quem estiver esperando."""
        if task.get("id") and status in GOOD:
            t = self.db.one("SELECT next_id FROM ansible_tasks WHERE id=?", (task["id"],))
            if t and t["next_id"]:
                self._ans_enqueue(t["next_id"], user, "sequencia")
        self.ansible_queue_run()

    def ansible_queue_run(self) -> None:
        """Inicia a primeira tarefa da fila. Se o Ansible estiver ocupado, ela continua esperando."""
        with self._ans_queue_mu:
            for q in self.db.q("SELECT * FROM ansible_queue ORDER BY id"):
                if AnsibleJobsMixin._ans_current:
                    return
                try:
                    if time.time() - q["created_at"] > QUEUE_MAX_WAIT:
                        raise self.Error("esperou mais de 6 horas para começar e foi descartada")
                    # quem pôs na fila já tinha permissão: a agenda e a sequência são definidas por administrador e conferidas no início
                    self._ans_task_start({"username": q["actor"], "role": "admin"}, self._ans_task(q["task_id"]), q["trigger"])
                except self.Error as e:
                    if e.status == 409:
                        return
                    self._ans_refused(q, str(e))
                self.db.x("DELETE FROM ansible_queue WHERE id=?", (q["id"],))

    def _ans_refused(self, q, why) -> None:
        """Uma tarefa automática que nem começou também aparece no histórico e avisa."""
        t = self.db.one("SELECT * FROM ansible_tasks WHERE id=?", (q["task_id"],))
        if not t:
            return
        now = time.time()
        self.db.x("INSERT INTO ansible_jobs(status,mode,playbook,actor,started_at,finished_at,log,task_id,task_name,trigger) VALUES('failed',?,?,?,?,?,?,?,?,?)",
                  (t["mode"], t["playbook"], q["actor"], now, now, "Não começou: " + why, t["id"], t["name"], q["trigger"]))
        self.p.notifier.send("ansible.failed", "Tarefa do Ansible não começou", f"{t['name']}: {why}", link="#/ansible/modelos", about=f"ansible:{t['name']}")

    def ansible_schedule_tick(self, now=None) -> None:
        """A cada 20 s: põe na fila o que chegou na hora (uma vez por minuto, mesmo se o painel reiniciar) e tenta iniciar."""
        at = (now or datetime.now(self.p.testing._tz())).replace(second=0, microsecond=0)
        stamp = at.strftime("%Y-%m-%d %H:%M")
        for t in self.db.q("SELECT id, schedule FROM ansible_tasks WHERE schedule_on=1 AND schedule<>'' AND last_fire<>?", (stamp,)):
            try:
                due = matches(parse(t["schedule"]), at)
            except CronError:
                continue
            if due:
                self.db.x("UPDATE ansible_tasks SET last_fire=? WHERE id=?", (stamp, t["id"]))
                self._ans_enqueue(t["id"], "agenda", "agenda")
        self.ansible_queue_run()
