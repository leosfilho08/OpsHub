"""Execução do OpenTofu/Terraform: plan, apply só do plan revisado, histórico e resultados."""
import hashlib
import json
import os
import re
import threading
import time
from typing import Any

from .area import Area
from .errors import whole
from .hcl import _plan_summary, _summary

PLAN_TTL = 6 * 3600
INSTALL_HINT = "Um administrador instala o OpenTofu com um botão em Diagnóstico. O Terraform também funciona."


def _run_view(r) -> dict[Any, Any] | None:
    if not r:
        return None
    v = {k: r[k] for k in ("id", "action", "status", "started_at", "finished_at") if k in r.keys()}
    s = _summary(r["summary"]) if "summary" in r.keys() else {}
    v["summary"] = {k: s[k] for k in ("add", "change", "destroy", "changes", "mode", "no_changes") if k in s}
    for k in ("created_by", "applied_by"):
        if k in r.keys():
            v[k] = r[k]
    return v


class InfraRunMixin(Area):
    # ---- execução
    def _infra_busy(self, wid) -> bool:
        return ("infra", wid) in self.p._running

    def _build_inputs(self, w) -> tuple[dict[Any, Any], dict[Any, Any], str, list[Any]]:
        """Devolve (variáveis comuns em JSON, segredos em env, hash das entradas)."""
        decl = {v["name"]: v for v in self._ws_vars(w)}
        vals, secrets_names = json.loads(w["vars"] or "{}"), set(json.loads(w["secret_vars"] or "[]"))
        plain, secret = {}, {}
        for k, v in vals.items():
            if k not in decl:
                continue
            (secret if (decl[k]["sensitive"] or k in secrets_names) else plain)[k] = v
        missing = [k for k, v in decl.items() if v["required"] and k not in vals and not os.environ.get(f"TF_VAR_{k}") and not self._var_in_file(w, k)]
        h = hashlib.sha256(json.dumps([plain, sorted(secret.items())], sort_keys=True, default=str).encode()).hexdigest()
        return plain, secret, h, missing

    def _var_in_file(self, w, name) -> bool:
        if not w["var_file"]:
            return False
        try:
            f = self._check_var_file(self._ws_dir(w), w["var_file"])
            return re.search(rf"^\s*{re.escape(name)}\s*=", f.read_text(errors="ignore"), re.M) is not None
        except Exception:  # noqa: BLE001
            return False

    def _plan_ready(self, w, lastplan) -> dict[str, Any] | None:
        if not lastplan or lastplan["applied_by"]:
            return None
        if time.time() - lastplan["started_at"] > PLAN_TTL:
            return None
        s = _summary(lastplan["summary"])
        return {"id": lastplan["id"], "changes": s.get("add", 0) + s.get("change", 0) + s.get("destroy", 0), "destroy": s.get("destroy", 0), "mode": s.get("mode", "apply")}

    def infra_action(self, actor, wid, action, d=None) -> dict[str, Any]:
        """action: init | validate | plan | plan-destroy | apply | outputs | register-servers"""
        d = d or {}
        w = self._ws(wid)
        if action in ("init", "validate", "plan", "outputs"):
            self.require(actor, "dev")
        elif action in ("apply", "plan-destroy", "register-servers"):
            self.require(actor, "admin")
        else:
            raise self.Error("ação desconhecida")
        if action == "outputs":
            return self.infra_outputs(wid)
        if action == "register-servers":
            return self.infra_register_servers(actor, wid, d)
        b = self._infra_bin()
        if not b:
            raise self.Error("OpenTofu/Terraform não está instalado nesta máquina. " + INSTALL_HINT, 412)
        wdir = self._ws_dir(w)
        sdir = self._ws_state_dir(w)
        with self.p._mu:
            if ("infra", wid) in self.p._running:
                raise self.Error("já existe uma execução em andamento neste workspace", 409)
            self.p._running.add(("infra", wid))
        try:
            plan_ref: Any = None
            if action == "apply":
                plan_ref = self._validate_apply(w, d)
            if action in ("plan", "plan-destroy", "apply"):
                plain, secret, h, missing = self._build_inputs(w)
                if missing and action != "apply":
                    raise self.Error("faltam variáveis obrigatórias: " + ", ".join(missing))
            if action == "apply" and plan_ref["inputs_hash"] != self._build_inputs(w)[2]:
                raise self.Error("as variáveis mudaram depois do plan. Gere um novo plan para revisar", 409)
            rid = self.db.x("INSERT INTO infra_runs(workspace_id,action,status,started_at,created_by,summary,log) VALUES(?,?,?,?,?,?,?)",
                            (wid, action, "running", time.time(), actor["username"], "{}", ""))
        except Exception:
            self.p._running.discard(("infra", wid))
            raise
        threading.Thread(target=self._infra_run, args=(w, wdir, sdir, b, action, rid, actor["username"], plan_ref), daemon=True).start()
        self.db.audit(actor["username"], f"infra.{action}", w["name"], f"execução #{rid}")
        if d.get("wait"):
            for _ in range(6000):
                if ("infra", wid) not in self.p._running:
                    break
                time.sleep(0.05)
        return {"run_id": rid}

    def _validate_apply(self, w, d) -> dict[str, Any]:
        pid = d.get("plan_id")
        if not pid:
            raise self.Error("informe o plan que foi revisado (plan_id)")
        p = self.db.one("SELECT * FROM infra_runs WHERE id=? AND workspace_id=? AND action IN ('plan','plan-destroy')", (int(pid), w["id"]))
        if not p or p["status"] != "success":
            raise self.Error("o plan não existe ou não terminou com sucesso", 409)
        if p["applied_by"]:
            raise self.Error("este plan já foi aplicado. Gere outro", 409)
        if time.time() - p["started_at"] > PLAN_TTL:
            raise self.Error("o plan expirou (mais de 6 h). Gere outro para revisar", 409)
        newer = self.db.one("SELECT id FROM infra_runs WHERE workspace_id=? AND action IN ('plan','plan-destroy','apply') AND id>? AND status='success'", (w["id"], p["id"]))
        if newer:
            raise self.Error("há uma execução mais nova que este plan. Revise o plan mais recente", 409)
        s = _summary(p["summary"])
        f = self._ws_state_dir(w) / f"plan-{p['id']}.tfplan"
        if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != p["plan_hash"]:
            raise self.Error("o arquivo do plan mudou ou sumiu. Gere outro", 409)
        if s.get("mode") == "destroy" and str(d.get("confirm", "")) != w["name"]:
            raise self.Error(f"para destruir, digite o nome do workspace ({w['name']}) para confirmar", 400)
        return {"id": p["id"], "file": str(f), "inputs_hash": s.get("inputs_hash", ""), "mode": s.get("mode", "apply")}

    def _infra_run(self, w, wdir, sdir, b, action, rid, user, plan_ref) -> None:
        wid = w["id"]
        lines, secret_vals = [], []
        w = self._ws(wid)
        plain, secret, ihash, _ = self._build_inputs(w)
        secret_vals = [str(v) for v in secret.values() if len(str(v)) >= 4]

        def on_line(s) -> None:
            for sv in secret_vals:
                s = s.replace(sv, "••••")
            lines.append(s)
            if len(lines) % 20 == 0:
                self.db.x("UPDATE infra_runs SET log=? WHERE id=?", ("\n".join(lines)[-60000:], rid))

        env = self._infra_env(secret)
        env["TF_DATA_DIR"] = str(sdir / ".terraform")
        state = f"-state={sdir / 'terraform.tfstate'}"
        varfile = sdir / "terraform.tfvars.json"
        varfile.write_text(json.dumps(plain))
        base = [b, f"-chdir={wdir}"]
        vf = ["-var-file=" + str(self._check_var_file(wdir, w["var_file"]))] if w["var_file"] else []
        common = ["-input=false", "-no-color"]
        summary = {}
        status = "success"
        try:
            def run(args, timeout=1800):
                return self._infra_call(w, base + args, env, timeout, on_line)

            if action == "init":
                rc = run(["init", "-input=false", "-no-color", "-upgrade=false"])
            elif action == "validate":
                rc = run(["init", "-input=false", "-no-color", "-backend=false"])
                rc = rc or run(["validate", "-no-color"])
            elif action in ("plan", "plan-destroy"):
                out = sdir / f"plan-{rid}.tfplan"
                args = ["plan", *common, "-detailed-exitcode", state, *vf, f"-var-file={varfile}", f"-out={out}"] + (["-destroy"] if action == "plan-destroy" else [])
                rc = run(args)
                if rc == 2:  # há mudanças
                    rc = 0
                if rc == 0 and out.exists():
                    js = []
                    jrc = self._infra_call(w, base + ["show", "-json", str(out)], env, 120, js.append)
                    summary = _plan_summary("\n".join(js)) if jrc == 0 else {}
                    summary["mode"] = "destroy" if action == "plan-destroy" else "apply"
                    summary["inputs_hash"] = ihash
                    self.db.x("UPDATE infra_runs SET plan_hash=? WHERE id=?", (hashlib.sha256(out.read_bytes()).hexdigest(), rid))
                elif rc == 0:
                    summary = {"add": 0, "change": 0, "destroy": 0, "changes": [], "mode": "apply", "inputs_hash": ihash, "no_changes": True}
                self._prune_plans(sdir)
            elif action == "apply":
                rc = run(["apply", "-input=false", "-no-color", "-auto-approve", state, plan_ref["file"]])
                if rc == 0:
                    self.db.x("UPDATE infra_runs SET applied_by=? WHERE id=?", (user, plan_ref["id"]))
                    summary = {"plan_id": plan_ref["id"], "mode": plan_ref["mode"]}
            else:
                rc = 1
            status = "success" if rc == 0 else "failed"
        except FileNotFoundError:
            status = "failed"
            lines.append("programa não encontrado (OpenTofu/Terraform)")
        except Exception as e:  # noqa: BLE001
            status = "failed"
            lines.append(f"erro: {type(e).__name__}: {e}")
        finally:
            self.db.x("UPDATE infra_runs SET status=?, finished_at=?, summary=?, log=? WHERE id=?", (status, time.time(), json.dumps(summary), "\n".join(lines)[-60000:], rid))
            self.p._running.discard(("infra", wid))
        if action in ("apply",) or status == "failed":
            try:
                self.p.notifier.settled(f"infra:{wid}")
                self.p.notifier.send("infra.apply" if status == "success" else "infra.failed", f"Infraestrutura {w['name']}: {action} {'concluído' if status == 'success' else 'falhou'}", (lines[-1] if lines else "")[:300], link="#/infra", about=f"infra:{wid}")
            except Exception:  # noqa: BLE001
                pass
        if action == "apply" and status == "success":
            self.db.x("DELETE FROM settings WHERE key=?", (f"infra_out:{wid}",))

    def _prune_plans(self, sdir) -> None:
        plans = sorted(sdir.glob("plan-*.tfplan"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in plans[5:]:
            p.unlink(missing_ok=True)

    # ---- resultados
    def infra_runs(self, actor, wid, limit=20) -> list[dict[Any, Any] | None]:
        self.require(actor, "dev")
        self._ws(wid)
        return [_run_view(r) for r in self.db.q("SELECT id,action,status,started_at,finished_at,created_by,summary,applied_by FROM infra_runs WHERE workspace_id=? ORDER BY id DESC LIMIT ?", (wid, limit))]

    def infra_run(self, actor, run_id) -> dict[Any, Any] | None:
        self.require(actor, "dev")
        r = self.db.one("SELECT * FROM infra_runs WHERE id=?", (run_id,))
        if not r:
            raise self.Error("execução não encontrada", 404)
        v = _run_view(r)
        v["log"] = r["log"]      # type: ignore[index]
        return v

    def infra_outputs(self, wid) -> dict[str, Any]:
        w = self._ws(wid)
        b = self._infra_bin()
        if not b:
            raise self.Error("OpenTofu/Terraform não está instalado. " + INSTALL_HINT, 412)
        sdir = self._ws_state_dir(w)
        if not (sdir / "terraform.tfstate").exists():
            return {"outputs": [], "note": "ainda não há recursos criados (rode plan e apply)"}
        buf = []
        env = self._infra_env()
        env["TF_DATA_DIR"] = str(sdir / ".terraform")
        rc = self._infra_call(w, [b, f"-chdir={self._ws_dir(w)}", "output", "-json", f"-state={sdir / 'terraform.tfstate'}"], env, 60, buf.append)
        if rc != 0:
            raise self.Error("não foi possível ler os outputs: " + " ".join(buf)[:200], 502)
        try:
            data = json.loads("\n".join(buf) or "{}")
        except ValueError:
            raise self.Error("saída inesperada do OpenTofu", 502) from None
        return {"outputs": [{"name": k, "sensitive": bool(v.get("sensitive")), "value": None if v.get("sensitive") else v.get("value"), "type": v.get("type")} for k, v in sorted(data.items())]}

    def infra_resources(self, actor, wid) -> dict[str, Any]:
        self.require(actor, "dev")
        w = self._ws(wid)
        b = self._infra_bin()
        sdir = self._ws_state_dir(w)
        if not b or not (sdir / "terraform.tfstate").exists():
            return {"resources": []}
        buf = []
        env = self._infra_env()
        env["TF_DATA_DIR"] = str(sdir / ".terraform")
        rc = self._infra_call(w, [b, f"-chdir={self._ws_dir(w)}", "state", "list", f"-state={sdir / 'terraform.tfstate'}"], env, 60, buf.append)
        return {"resources": [l.strip() for l in buf if l.strip()] if rc == 0 else []}

    def infra_register_servers(self, actor, wid, d) -> dict[str, Any]:
        """Cadastra no painel os IPs `worker_public_ips` criados pelo OpenTofu (sem duplicar)."""
        self.require(actor, "admin")
        outs = {o["name"]: o["value"] for o in self.infra_outputs(wid)["outputs"]}
        ips = outs.get("worker_public_ips") or []
        if not isinstance(ips, list) or not ips:
            raise self.Error("o workspace não tem o output worker_public_ips com IPs", 409)
        user = str(d.get("ssh_user") or "ubuntu")
        w = self._ws(wid)
        added, skipped = [], []
        have = {s["host"] for s in self.db.q("SELECT host FROM servers")}
        for i, ip in enumerate(ips, 1):
            if not ip or ip in have:
                skipped.append(ip)
                continue
            name = f"{w['name']}-worker-{i}"[:40]
            self.p.machines.add_server(actor, name, ip, user, whole(d.get("ssh_port") or 22, "porta SSH", "ssh_port"))
            added.append({"name": name, "host": ip})
        self.db.audit(actor["username"], "infra.servidores_registrados", w["name"], f"{len(added)} novo(s)")
        return {"added": added, "skipped": skipped}
