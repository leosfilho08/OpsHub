"""Execução do Ansible pelo painel: inicia, acompanha, cancela, lê o relatório e confere desvios agendados.

Serve tanto os playbooks da Opsteira (site e update) quanto os de repositórios da pessoa (ansiblerepos.py)."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import diagnose, toolbox
from .area import Area
from .ansiblerepos import groups_needed, NOT_GROUPS
from .ansiblespec import GROUPS, TAGS
from .errors import whole


PROJECT_ANSIBLE = Path(__file__).resolve().parent.parent / "ansible"
LOG_CAP = 240_000
RUN_FILES = ("secrets.json", "vars.json", "inventory.yml", "vault.txt")      # nunca ficam em disco depois da execução
BUSY = "o Ansible está ocupado com outra execução ou atualização; aguarde terminar"


def default_runner(argv, env, cwd, on_line, timeout, holder):
    """Roda o processo, entrega cada linha de saída e devolve o código de saída. holder['proc'] permite cancelar."""
    p: Any = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", stdin=subprocess.DEVNULL, start_new_session=True)
    holder["proc"] = p
    timer = threading.Timer(timeout, lambda: holder.get("kill") and holder["kill"]())
    timer.start()
    try:
        for line in p.stdout:
            on_line(line.rstrip("\n"))
        return p.wait()
    finally:
        timer.cancel()


def typed(v):
    """Variável escrita na tela como o Ansible espera: true, 8080 e ["a"] não são texto. Versões (1.10) e zeros à esquerda continuam texto."""
    if v in ("true", "false"):
        return v == "true"
    if re.fullmatch(r"0|-?[1-9]\d{0,15}", v):
        return int(v)
    if v[:1] in ("[", "{"):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


class AnsibleJobsMixin(Area):
    _ans_lock = threading.Lock()
    _ans_current = None
    ansible_runner = staticmethod(default_runner)

    # ------------------------------------------------------------------ execução
    def _ans_scrub(self, line, secret_values):
        for sv in secret_values:
            if sv and len(sv) >= 4:
                line = line.replace(sv, "***")
        for rx, rep in diagnose._SECRET_RX:
            line = rx.sub(rep, line)
        return line

    @contextlib.contextmanager
    def _ans_busy(self) -> Iterator[None]:
        """Nada roda enquanto o código de um repositório muda, e nada muda enquanto roda."""
        if not self._ans_lock.acquire(blocking=False):
            raise self.Error(BUSY, 409)
        try:
            yield
        finally:
            self._ans_lock.release()

    def ansible_recover(self) -> None:
        """Ao ligar: o que estava rodando quando o painel parou não vai terminar, e os arquivos dessa execução têm segredos."""
        if AnsibleJobsMixin._ans_current or not self.p.owns_work:
            return
        self.db.x("UPDATE ansible_jobs SET status='failed', finished_at=?, log=COALESCE(log,'')||? WHERE status='running'", (time.time(), "\nInterrompida: o painel reiniciou durante a execução."))
        runs = Path(self.cfg.data_dir) / "ansible" / "runs"
        for d in runs.iterdir() if runs.is_dir() else ():
            for f in RUN_FILES:
                (d / f).unlink(missing_ok=True)

    def ansible_start(self, actor, d, task=None) -> dict[str, Any]:
        """`task`: modelo salvo por um administrador (ansibletasks.py). Só ele leva variáveis próprias, por isso não vem no pedido da tela."""
        mode = str(d.get("mode", "check"))
        if mode not in ("syntax", "ping", "check", "apply"):
            raise self.Error("modo inválido")
        # num playbook de fora a simulação também pode executar tarefas (check_mode: false): sem um modelo aprovado, só administrador
        self.require(actor, "admin" if mode == "apply" or (d.get("repo") and mode == "check" and not task) else "dev")
        run = self._ans_plan(mode, d, task or {})
        if not shutil.which("ansible-playbook") and not (run["repo"] and self.p.tools.on):
            raise self.Error("O Ansible não está instalado no servidor do painel. Um administrador instala com um botão em Diagnóstico", 501)
        if not self._ans_lock.acquire(blocking=False):
            raise self.Error("já existe uma execução em andamento; aguarde terminar ou cancele", 409)
        try:
            repo, t = run["repo"], task or {}
            jid = self.db.x("INSERT INTO ansible_jobs(status,mode,playbook,tags,limit_hosts,actor,started_at,log,task_id,task_name,repo_name,sha,trigger) VALUES('running',?,?,?,?,?,?,'',?,?,?,?,?)",
                            (mode, run["playbook"], ",".join(run["tags"]), ",".join(run["limit"]), actor["username"], time.time(), t.get("id"), t.get("name", ""),
                             repo["name"] if repo else "", repo["sha"] if repo else "", t.get("trigger", "manual")))
            self.db.audit(actor["username"], "ansible.executar", f"{repo['name'] + '/' if repo else ''}{run['playbook']}:{mode}",
                          (f"modelo={t['name']} " if t else "") + f"tags={','.join(run['tags']) or 'todas'} limite={','.join(run['limit']) or 'todos'}" + (f" commit={repo['sha'][:7]}" if repo else ""))
            threading.Thread(target=self._ans_job, args=(jid, run, actor["username"]), daemon=True).start()
        except Exception:
            self._ans_lock.release()
            raise
        return {"id": jid}

    def _ans_plan(self, mode, d, task):
        """Confere o pedido e devolve o que vai rodar. Não muda nada: os modelos usam isto para validar antes de salvar."""
        playbook, inv, values = str(d.get("playbook", "site")), self._ans_inventory(), self._ans_values()
        limit = list(d.get("limit") or [])
        if any(x not in {h["name"] for h in inv} for x in limit):
            raise self.Error("servidor desconhecido em “limitar a”")
        run = {"mode": mode, "playbook": playbook, "limit": limit, "tags": [str(t) for t in (d.get("tags") or [])], "repo": None, "groups": {}, "extra": {}, "secret_vars": {}, "task": task}
        if d.get("repo"):
            return self._ans_plan_external(run, d, inv)
        if playbook not in ("site", "update"):
            raise self.Error("playbook inválido")
        if any(t not in TAGS for t in run["tags"]):
            raise self.Error("tag inválida")
        if playbook == "update":
            ver = str(d.get("version") or values.get("panel_repo_version", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", ver):
                raise self.Error("versão inválida (tag, branch ou commit)")
            run["extra"]["panel_repo_version"] = ver
            if d.get("restore_db"):
                run["extra"]["restore_db"] = True
        errs = [f for f in self.ansible_findings(values, inv, self._ans_secrets()) if f["level"] == "error"]
        if mode == "syntax":
            errs = []
        elif mode == "ping" or playbook == "update":
            errs = [f for f in errs if f["key"] == "inventory"]
        if errs:
            raise self.Error("resolva antes de continuar: " + " ".join(f["msg"] for f in errs[:3]), 400)
        return run

    def _ans_plan_external(self, run, d, inv):
        if run["mode"] == "ping":
            raise self.Error("o teste de conexão não usa playbook")
        repo = run["repo"] = self._ans_repo(whole(d["repo"], "repositório"))
        play = next((p for p in repo["playbooks"] if p["path"] == run["playbook"]), None)
        if not play:
            raise self.Error(f"o playbook {run['playbook'][:80]} não existe no commit em uso de {repo['name']}", 404)
        if len(run["tags"]) > 30 or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,60}", t) for t in run["tags"]):
            raise self.Error("tag inválida")
        names, asked = {h["name"] for h in inv}, d.get("groups") or {}
        if not isinstance(asked, dict):
            raise self.Error("grupos inválidos")
        needs = groups_needed(play)
        for g, hosts in asked.items():
            if g in needs and g not in names and hosts:
                if not isinstance(hosts, list) or any(x not in names for x in hosts):
                    raise self.Error(f"servidor desconhecido no grupo {g}")
                run["groups"][g] = hosts
        if run["mode"] != "syntax" and play["hosts"]:
            have = names | set(run["groups"]) | {h["group"] for h in inv} | (NOT_GROUPS if inv else {"localhost", "127.0.0.1"})
            known = {g for g, _ in GROUPS} | NOT_GROUPS | set(needs)
            if all(h in known for h in play["hosts"]) and not have & set(play["hosts"]):
                raise self.Error(f"o playbook pede servidores de {', '.join(play['hosts'][:5])}, e nenhum foi escolhido para esse papel", 400)
        for v in run["task"].get("vars") or []:
            run["secret_vars" if v["secret"] else "extra"][v["name"]] = v["value"] if v["secret"] else typed(v["value"])
        return run

    def _ans_job(self, jid, run, user) -> None:
        mode, playbook, tags, limit, extra, repo = (run[k] for k in ("mode", "playbook", "tags", "limit", "extra", "repo"))
        values, inv = self._ans_values(), self._ans_inventory()
        secrets = run["secret_vars"] if repo else self._ans_secrets()      # um playbook de fora só recebe o que o modelo dele define
        run_dir = Path(self.cfg.data_dir) / "ansible" / "runs" / str(jid)
        run_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(run_dir, 0o700)
        holder, buf, last_flush = {}, [], [0.0]
        state: dict[str, Any] = {"cancel": False, "size": 0}
        AnsibleJobsMixin._ans_current = (jid, holder, state)
        secret_values = [v for v in secrets.values() if v] + [values.get("ssh_key_path") or ""] + ([repo["vault_password"], repo["token"]] if repo else [])
        secret_values = [s for s in secret_values if s and not s.startswith("/")]

        def flush(force=False) -> None:
            if force or time.time() - last_flush[0] > 0.8:
                self.db.x("UPDATE ansible_jobs SET log=? WHERE id=?", ("\n".join(buf)[-LOG_CAP:], jid))
                last_flush[0] = time.time()

        def on_line(line) -> None:
            line = self._ans_scrub(line, secret_values)
            buf.append(line)
            state["size"] += len(line) + 1
            while state["size"] > LOG_CAP * 1.5 and len(buf) > 50:
                state["size"] -= len(buf.pop(0)) + 1
            flush()
        rc, status, box = 1, "failed", ""
        try:
            inv_path, vars_path, sec_path = run_dir / "inventory.yml", run_dir / "vars.json", run_dir / "secrets.json"
            doc = self._ans_inventory_doc(inv, values)
            for g, names in run["groups"].items():
                doc["all"]["children"][g] = {"hosts": {n: {} for n in names}}
            inv_path.write_text(json.dumps(doc))
            ev = extra if repo else {**self._ans_extra_vars(values), **extra}
            vars_path.write_text(json.dumps(ev))
            fd = os.open(sec_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({k: v for k, v in secrets.items() if v}, f)
            base = ["-i", str(inv_path), "-e", f"@{vars_path}", "-e", f"@{sec_path}"]
            if limit:
                base += ["--limit", ",".join(limit)]
            if mode == "ping":
                cwd = PROJECT_ANSIBLE
                argv = ["ansible", "all", "-m", "ansible.builtin.ping", *base]
            else:
                cwd = PROJECT_ANSIBLE
                if repo:
                    on_line(f"Código: {repo['name']}, {'commit' if repo['url'] else 'versão'} {repo['sha'][:7]} ({repo['commit_msg'][:80]})")
                    cwd = self._ans_repo_tree(repo)
                    if repo["deps_error"]:
                        on_line(f"Aviso: {repo['deps_error']}")
                    target = (cwd / playbook).resolve()
                    if not target.is_relative_to(cwd.resolve()) or not target.is_file():
                        raise ValueError("o playbook não está dentro do repositório")
                    if repo["vault_password"]:
                        fd = os.open(run_dir / "vault.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                        with os.fdopen(fd, "w") as f:
                            f.write(repo["vault_password"])
                        base += ["--vault-password-file", str(run_dir / "vault.txt")]
                else:
                    target = PROJECT_ANSIBLE / "playbooks" / f"{playbook}.yml"
                argv = ["ansible-playbook", str(target), *base]
                if mode == "syntax":
                    argv.append("--syntax-check")
                elif mode == "check":
                    argv += ["--check", "--diff"]
                if tags and (repo or playbook == "site"):
                    argv += ["--tags", ",".join(tags)]
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", str(run_dir)), "LANG": "C.UTF-8", "ANSIBLE_CONFIG": str(PROJECT_ANSIBLE / "ansible.cfg"),
                   "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0", "ANSIBLE_DEPRECATION_WARNINGS": "False", "ANSIBLE_CALLBACKS_ENABLED": "opsteira_report",
                   "TB_REPORT_FILE": str(run_dir / "report.json"), "ANSIBLE_LOCAL_TEMP": str(run_dir / "tmp"), "ANSIBLE_HOME": str(run_dir / "home"),
                   **(self._ans_repo_env(repo["id"]) if repo else {})}
            timeout = int(values.get("run_timeout_minutes", 45)) * 60

            def kill() -> None:
                state["cancel"] = state.get("cancel") or "timeout"
                p = holder.get("proc")
                if p and p.poll() is None:
                    try:
                        os.killpg(p.pid, 15)
                    except OSError:
                        p.terminate()
            holder["kill"] = kill
            on_line(f"$ {argv[0]} {playbook if repo else argv[1]} … ({mode})")
            if repo and self.p.tools.on:
                on_line("Playbook de fora da Opsteira: roda em um container próprio, sem acesso ao painel nem ao Docker desta máquina. Na primeira vez, a imagem dele leva alguns minutos.")
                argv, env, box = self._ans_boxed(argv, env, cwd, run_dir, repo["id"])
            rc = self.ansible_runner(argv, env, str(cwd), on_line, timeout, holder)
            if state["cancel"]:
                status = "cancelled" if state["cancel"] is True else "timeout"
            else:
                status = "success" if rc == 0 else "failed"
            report = self._ans_read_report(run_dir / "report.json")
            if report and mode in ("check", "apply"):
                try:
                    self.ansible_report({"username": f"painel:{user}", "role": "admin"}, {**report, **({"playbook": f"{repo['name']}: {playbook}"} if repo else {}), "check_mode": mode == "check"}, external=bool(repo))
                except Exception as e:  # noqa: BLE001
                    on_line(f"(não foi possível registrar o resultado no histórico: {e})")
            summary = {k: report.get(k, 0) for k in ("ok", "changed", "failed", "unreachable", "skipped")} if report else {}
            if status == "success" and mode == "check" and summary.get("changed"):
                status = "drift"
            if repo and status == "success" and mode != "syntax" and not (report or {}).get("hosts"):
                status = "nohosts"
                on_line("Nenhum servidor foi atingido: confira os grupos que o playbook pede e a lista de servidores.")
            self.db.x("UPDATE ansible_jobs SET status=?, rc=?, finished_at=?, summary=? WHERE id=?", (status, rc, time.time(), json.dumps({**summary, "hosts": (report or {}).get("hosts", [])}), jid))
        except Exception as e:  # noqa: BLE001
            on_line(f"ERRO: {self._ans_scrub(str(e), secret_values)}")
            self.db.x("UPDATE ansible_jobs SET status='failed', rc=?, finished_at=? WHERE id=?", (rc, time.time(), jid))
        finally:
            flush(True)
            if box:
                self.p.tools.drop(box)
            for name in RUN_FILES:
                (run_dir / name).unlink(missing_ok=True)
            shutil.rmtree(run_dir / "tmp", ignore_errors=True)
            shutil.rmtree(run_dir / "home", ignore_errors=True)
            AnsibleJobsMixin._ans_current = None
            self._ans_lock.release()
            # mantém só as 30 últimas pastas de execução
            runs = sorted((p for p in run_dir.parent.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
            for old in runs[:-30]:
                shutil.rmtree(old, ignore_errors=True)
            what = run["task"].get("name") or (f"{repo['name']}: {playbook}" if repo else playbook)
            if status in ("failed", "timeout", "nohosts") and (mode == "apply" or run["task"].get("trigger", "manual") != "manual"):
                self.p.notifier.send("ansible.failed", "Execução do Ansible falhou", f"{what} ({mode}) iniciada por {user}; veja o log na tela Ansible.", link="#/ansible/executar", about=f"ansible:{what}")
            elif status in ("success", "drift"):
                self.p.notifier.settled(f"ansible:{what}")
            self.ansible_after(run["task"], status, user)

    def _ans_boxed(self, argv, env, cwd, run_dir, rid) -> tuple[list[Any], dict[str, Any], str]:
        """O mesmo comando, no container do Ansible. Entram a pasta do repositório, a desta execução e a chave que abre os servidores."""
        base, ssh = self._ans_repo_dir(rid), Path(toolbox.home()) / ".ssh"
        base.mkdir(parents=True, exist_ok=True)
        inventory = run_dir / "inventory.yml"
        doc = json.loads(inventory.read_text())
        # um servidor novo é lembrado na pasta deste repositório; os que a máquina já conhece continuam conferidos
        doc["all"]["vars"]["ansible_ssh_common_args"] += f" -o UserKnownHostsFile={base}/known_hosts -o GlobalKnownHostsFile={ssh}/known_hosts"
        inventory.write_text(json.dumps(doc))
        read = [PROJECT_ANSIBLE, ssh / "known_hosts", ssh / "config", Path(toolbox.home()) / ".ansible" / "collections", doc["all"]["vars"]["ansible_ssh_private_key_file"]]
        # a rede é a da máquina: o servidor a configurar pode ser ela mesma, ou estar atrás da VPN dela
        return self.p.tools.command(self.p.tools.ready(toolbox.ANSIBLE_IMAGE), argv, {**env, **toolbox.proxies()}, write=[base, run_dir.resolve()], read=read, cwd=cwd, network="host")

    @staticmethod
    def _ans_read_report(path):
        try:
            d = json.loads(Path(path).read_text())
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    def ansible_cancel(self, actor, jid) -> dict[str, Any]:
        self.require(actor, "dev")
        cur = AnsibleJobsMixin._ans_current
        if not cur or cur[0] != jid:
            raise self.Error("esta execução não está rodando", 404)
        cur[2]["cancel"] = True
        k = cur[1].get("kill")
        if k:
            k()
        self.db.audit(actor["username"], "ansible.cancelar", f"#{jid}")
        return {"ok": True}

    def ansible_jobs(self, actor, jid=None, offset=0) -> dict[str, Any]:
        self.require(actor, "viewer")
        if jid:
            r = self.db.one("SELECT * FROM ansible_jobs WHERE id=?", (jid,))
            if not r:
                raise self.Error("execução não encontrada", 404)
            log = r["log"] or ""
            return {**self._ans_job_row(r), "log": log[offset:], "size": len(log)}
        return {"jobs": [self._ans_job_row(r) for r in self.db.q("SELECT * FROM ansible_jobs ORDER BY id DESC LIMIT 30")], "running": bool(AnsibleJobsMixin._ans_current)}

    @staticmethod
    def _ans_job_row(r) -> dict[str, Any]:
        return {"id": r["id"], "status": r["status"], "mode": r["mode"], "playbook": r["playbook"], "tags": [t for t in (r["tags"] or "").split(",") if t], "limit": [t for t in (r["limit_hosts"] or "").split(",") if t],
                "actor": r["actor"], "started_at": r["started_at"], "finished_at": r["finished_at"], "rc": r["rc"], "task_id": r["task_id"], "task": r["task_name"] or "", "repo": r["repo_name"] or "", "sha": r["sha"] or "", "trigger": r["trigger"] or "manual", "summary": json.loads(r["summary"] or "{}")}

    # ------------------------------------------------------------------ desvio automático (--check agendado)
    def ansible_drift_tick(self) -> None:
        values = self._ans_values()
        days = int(values.get("drift_every_days") or 0)
        if days <= 0 or AnsibleJobsMixin._ans_current or not shutil.which("ansible-playbook"):
            return
        last = self.db.one("SELECT started_at FROM ansible_jobs WHERE mode='check' AND actor='agendador' ORDER BY id DESC LIMIT 1")
        if last and time.time() - last["started_at"] < days * 86400:
            return
        if any(f["level"] == "error" for f in self.ansible_findings(values, self._ans_inventory(), self._ans_secrets())):
            return
        try:
            self.ansible_start({"username": "agendador", "role": "admin"}, {"mode": "check", "playbook": "site"})
        except Exception:  # noqa: BLE001
            pass
