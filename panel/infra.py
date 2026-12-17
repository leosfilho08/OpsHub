"""Infraestrutura como código no painel: workspaces OpenTofu/Terraform sobre `infra/tofu`.
Fluxo seguro: init → validar → PLAN (lista de recursos) → revisão → APPLY somente desse plan, por admin.
Valores sensíveis vão por variável de ambiente (TF_VAR_*), nunca em arquivo nem em log."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
VARNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
SECRET_HINT = re.compile(r"(password|passwd|secret|token|private)", re.I)
MAX_FILE = 200_000
PLAN_TTL = 6 * 3600
PROJECT_INFRA = Path(__file__).resolve().parent.parent / "infra"
INSTALL_HINT = "Instale o OpenTofu: `sudo snap install opentofu --classic` (Ubuntu) ou veja https://opentofu.org/docs/intro/install/. O Terraform também funciona."


# ------------------------------------------------------------------ leitura dos arquivos .tf
def _blocks(text, kind):
    """Extrai blocos `kind "nome" { ... }` respeitando chaves aninhadas e strings."""
    out = []
    for m in re.finditer(rf'^\s*{kind}\s+"([^"]+)"\s*\{{', text, re.M):
        i, depth, instr, esc = m.end(), 1, False, False
        while i < len(text) and depth:
            ch = text[i]
            if instr:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    instr = False
            elif ch == '"':
                instr = True
            elif ch == "#":
                i = text.find("\n", i) - 1 if text.find("\n", i) != -1 else len(text)
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        out.append((m.group(1), text[m.end():i - 1]))
    return out


def _attr(body, name):
    m = re.search(rf'^\s*{name}\s*=\s*(.+?)\s*$', body, re.M)
    return m.group(1).strip() if m else None


def parse_variables(text):
    out = []
    for name, body in _blocks(text, "variable"):
        top = re.sub(r"\n\s*validation\s*\{.*?\n\s*\}", "", body, flags=re.S)
        desc = _attr(top, "description")
        typ = _attr(top, "type") or "string"
        default = _attr(top, "default")
        out.append({"name": name, "description": desc.strip('"') if desc else "", "type": typ, "default": default, "required": default is None,
                    "sensitive": (_attr(top, "sensitive") or "") == "true" or bool(SECRET_HINT.search(name)), "validation": "validation" in body,
                    "validation_msg": (re.search(r'error_message\s*=\s*"([^"]+)"', body) or [None, ""])[1]})
    return out


def parse_outputs(text):
    return [{"name": n, "description": (_attr(b, "description") or "").strip('"'), "sensitive": (_attr(b, "sensitive") or "") == "true"} for n, b in _blocks(text, "output")]


def parse_resources(text):
    return [{"type": b[0], "name": n} for n, b in [(m.group(2), (m.group(1),)) for m in re.finditer(r'^\s*resource\s+"([^"]+)"\s+"([^"]+)"', text, re.M)]]


def coerce(value, typ):
    """Converte o texto digitado para o tipo HCL declarado (string/number/bool/list/map)."""
    t = typ.strip()
    if t == "number":
        try:
            f = float(value)
        except (TypeError, ValueError):
            raise ValueError("informe um número") from None
        return int(f) if f == int(f) else f
    if t == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "sim"):
            return True
        if str(value).lower() in ("false", "0", "não", "nao"):
            return False
        raise ValueError("informe verdadeiro ou falso")
    if t.startswith(("list", "set", "map", "object", "tuple")):
        v = json.loads(value) if isinstance(value, str) else value
        if t.startswith(("list", "set", "tuple")) and not isinstance(v, list):
            raise ValueError("informe uma lista JSON, ex.: [\"a\",\"b\"]")
        if t.startswith(("map", "object")) and not isinstance(v, dict):
            raise ValueError("informe um objeto JSON, ex.: {\"chave\":\"valor\"}")
        return v
    s = str(value)
    if "\n" in s or "\r" in s or len(s) > 4000:
        raise ValueError("texto inválido (quebra de linha ou muito longo)")
    return s


# ------------------------------------------------------------------ execução
def default_runner(cmd, cwd, env, timeout, on_line):
    """Executa o comando e envia cada linha de saída para on_line. Devolve o código de saída."""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        for line in p.stdout:
            on_line(line.rstrip("\n"))
        return p.wait()
    finally:
        timer.cancel()


class InfraMixin:
    infra_runner = staticmethod(default_runner)
    infra_bin_override = None

    # ---- binário
    def infra_status(self):
        b = self._infra_bin()
        ver = ""
        if b:
            out = []
            try:
                self.infra_runner([b, "version"], None, self._infra_env(), 15, out.append)
            except Exception:  # noqa: BLE001
                pass
            ver = out[0] if out else ""
        return {"binary": b, "version": ver, "ready": bool(b), "hint": "" if b else INSTALL_HINT, "roots": [str(r) for r in self._infra_roots()],
                "workspaces": self.db.one("SELECT COUNT(*) n FROM infra_workspaces")["n"]}

    def _infra_bin(self):
        if self.infra_bin_override is not None:
            return self.infra_bin_override or None
        pref = self.db.setting("infra_bin")
        for c in ([pref] if pref else []) + ["tofu", "terraform"]:
            p = shutil.which(c)
            if p:
                return p
        return None

    def _infra_roots(self):
        extra = os.environ.get("PANEL_INFRA_DIR", "")
        roots = [PROJECT_INFRA.resolve(), (self.cfg.data_dir / "infra-workspaces").resolve()]
        if extra:
            roots.append(Path(extra).resolve())
        return roots

    def _infra_env(self, secrets=None):
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", str(self.cfg.data_dir)), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1"}
        for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_REGION"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        for k, v in (secrets or {}).items():
            env[f"TF_VAR_{k}"] = str(v)
        return env

    # ---- descoberta e cadastro
    def infra_discover(self, actor):
        self.require(actor, "dev")
        found = []
        for root in self._infra_roots():
            if not root.is_dir():
                continue
            for d in [root] + [p for p in root.rglob("*") if p.is_dir() and len(p.relative_to(root).parts) <= 2 and ".terraform" not in p.parts]:
                if any(d.glob("*.tf")):
                    used = self.db.one("SELECT id FROM infra_workspaces WHERE path=?", (str(d),))
                    found.append({"path": str(d), "label": str(d.relative_to(root.parent)) if root.parent in d.parents else str(d), "files": sorted(f.name for f in d.glob("*.tf")), "registered": bool(used)})
        return found

    def _ws(self, wid):
        w = self.db.one("SELECT * FROM infra_workspaces WHERE id=?", (wid,))
        if not w:
            raise self.Error("workspace não encontrado", 404)
        return w

    def _ws_dir(self, w):
        p = Path(w["path"]).resolve()
        if not any(r == p or r in p.parents for r in self._infra_roots()):
            raise self.Error("o diretório do workspace está fora das pastas de infraestrutura permitidas", 403)
        if not p.is_dir():
            raise self.Error("a pasta do workspace não existe mais", 410)
        return p

    def _ws_state_dir(self, w):
        d = self.cfg.data_dir / "infra" / str(w["id"])
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
        return d

    def infra_create(self, actor, d):
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not NAME.match(name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if self.db.one("SELECT id FROM infra_workspaces WHERE name=?", (name,)):
            raise self.Error("já existe um workspace com esse nome", 409)
        path = Path(str(d.get("path", ""))).resolve() if d.get("path") else None
        if d.get("copy_from"):  # cópia editável fora do repositório
            src = Path(str(d["copy_from"])).resolve()
            if not any(r == src or r in src.parents for r in self._infra_roots()) or not any(src.glob("*.tf")):
                raise self.Error("origem inválida")
            path = (self.cfg.data_dir / "infra-workspaces" / name).resolve()
            if path.exists():
                raise self.Error("a pasta de destino já existe", 409)
            shutil.copytree(src, path, ignore=shutil.ignore_patterns(".terraform", "*.tfstate*", "*.tfplan", ".terraform.lock.hcl.bak"))
        if not path:
            raise self.Error("informe a pasta do código (path) ou uma origem para copiar")
        if not any(r == path or r in path.parents for r in self._infra_roots()):
            raise self.Error("a pasta precisa estar dentro de infra/ do projeto ou de data/infra-workspaces", 403)
        if not path.is_dir() or not any(path.glob("*.tf")):
            raise self.Error("a pasta não tem arquivos .tf")
        vf = str(d.get("var_file", "") or "")
        if vf:
            self._check_var_file(path, vf)
        wid = self.db.x("INSERT INTO infra_workspaces(name,path,vars,secret_vars,var_file,backend,created_at) VALUES(?,?,?,?,?,?,?)",
                        (name, str(path), self.db.seal("{}"), "[]", vf, "local", time.time()))
        self.db.audit(actor["username"], "infra.workspace_criado", name, str(path))
        return self.infra_view(wid)

    def _check_var_file(self, base, rel):
        f = (base / rel).resolve()
        if not (base == f or base in f.parents) or f.suffix not in (".tfvars", ".json") or not f.is_file():
            raise self.Error("arquivo de variáveis inválido (use um .tfvars dentro da pasta do workspace)")
        return f

    def infra_delete(self, actor, wid):
        self.require(actor, "admin")
        w = self._ws(wid)
        if self._infra_busy(wid):
            raise self.Error("há uma execução em andamento", 409)
        st = self._ws_state_dir(w) / "terraform.tfstate"
        if st.exists() and st.stat().st_size > 200 and '"resources": []' not in st.read_text(errors="ignore"):
            raise self.Error("este workspace ainda gerencia recursos. Rode 'Destruir' antes de remover", 409)
        self.db.x("DELETE FROM infra_runs WHERE workspace_id=?", (wid,))
        self.db.x("DELETE FROM infra_workspaces WHERE id=?", (wid,))
        shutil.rmtree(self.cfg.data_dir / "infra" / str(wid), ignore_errors=True)
        self.db.audit(actor["username"], "infra.workspace_removido", w["name"])
        return {"ok": True}

    # ---- variáveis
    def _ws_vars(self, w):
        d = self._ws_dir(w)
        vs = []
        for f in sorted(d.glob("*.tf")):
            vs += parse_variables(f.read_text(errors="ignore"))
        return vs

    def infra_var_files(self, w):
        d = self._ws_dir(w)
        out = []
        for f in sorted(d.rglob("*.tfvars")) + sorted(d.rglob("*.tfvars.json")):
            if ".terraform" in f.parts:
                continue
            out.append(str(f.relative_to(d)))
        return out

    def infra_view(self, wid):
        w = self._ws(wid)
        d = self._ws_dir(w)
        decl = self._ws_vars(w)
        vals, secrets = json.loads(w["vars"] or "{}"), set(json.loads(w["secret_vars"] or "[]"))
        outs, res = [], []
        for f in sorted(d.glob("*.tf")):
            t = f.read_text(errors="ignore")
            outs += parse_outputs(t)
            res += parse_resources(t)
        vars_out = []
        for v in decl:
            is_secret = v["sensitive"] or v["name"] in secrets
            vars_out.append({**v, "value": ("" if is_secret else vals.get(v["name"], "")), "set": v["name"] in vals, "secret": is_secret,
                             "value_hint": "definido" if v["name"] in vals and is_secret else ""})
        last = self.db.one("SELECT id,action,status,started_at,finished_at,summary FROM infra_runs WHERE workspace_id=? ORDER BY id DESC LIMIT 1", (wid,))
        lastplan = self.db.one("SELECT id,status,started_at,summary,applied_by FROM infra_runs WHERE workspace_id=? AND action IN ('plan','plan-destroy') AND status='success' ORDER BY id DESC LIMIT 1", (wid,))
        st = self._ws_state_dir(w) / "terraform.tfstate"
        return {"id": w["id"], "name": w["name"], "path": w["path"], "var_file": w["var_file"], "var_files": self.infra_var_files(w), "variables": vars_out,
                "outputs_declared": outs, "resources_declared": res, "files": sorted(f.name for f in d.glob("*.tf")), "initialized": (self._ws_state_dir(w) / ".terraform").exists(),
                "has_state": st.exists() and st.stat().st_size > 0, "busy": self._infra_busy(wid),
                "last_run": _run_view(last), "last_plan": _run_view(lastplan) if lastplan else None, "plan_ready": self._plan_ready(w, lastplan)}

    def infra_list(self, actor):
        self.require(actor, "dev")
        out = []
        for w in self.db.q("SELECT id FROM infra_workspaces ORDER BY name"):
            try:
                out.append(self.infra_view(w["id"]))
            except Exception as e:  # noqa: BLE001
                out.append({"id": w["id"], "error": str(e)})
        return out

    def infra_set_vars(self, actor, wid, d):
        self.require(actor, "admin")
        w = self._ws(wid)
        decl = {v["name"]: v for v in self._ws_vars(w)}
        vals, secrets = json.loads(w["vars"] or "{}"), set(json.loads(w["secret_vars"] or "[]"))
        for k, raw in (d.get("values") or {}).items():
            if k not in decl:
                raise self.Error(f"variável desconhecida: {k}")
            if raw in (None, ""):
                vals.pop(k, None)
                continue
            try:
                vals[k] = coerce(raw, decl[k]["type"])
            except (ValueError, json.JSONDecodeError) as e:
                raise self.Error(f"{k}: {e}") from None
            if decl[k]["sensitive"]:
                secrets.add(k)
        if "var_file" in d:
            vf = str(d["var_file"] or "")
            if vf:
                self._check_var_file(self._ws_dir(w), vf)
            self.db.x("UPDATE infra_workspaces SET var_file=? WHERE id=?", (vf, wid))
        self.db.x("UPDATE infra_workspaces SET vars=?, secret_vars=? WHERE id=?", (self.db.seal(json.dumps(vals)), json.dumps(sorted(secrets)), wid))
        self.db.audit(actor["username"], "infra.variaveis", w["name"], ", ".join(sorted((d.get("values") or {}).keys())))
        return self.infra_view(wid)

    def infra_file(self, actor, wid, name):
        self.require(actor, "dev")
        d = self._ws_dir(self._ws(wid))
        f = (d / name).resolve()
        if d not in f.parents or f.suffix not in (".tf", ".tfvars", ".tftpl", ".example") or not f.is_file():
            raise self.Error("arquivo não encontrado", 404)
        txt = f.read_text(errors="ignore")[:MAX_FILE]
        # valores de variáveis sensíveis em .tfvars não são mostrados
        txt = re.sub(r'(?im)^(\s*\w*(password|secret|token|private)\w*\s*=\s*).+$', r'\1"••••"', txt)
        return {"name": name, "content": txt}

    # ---- execução
    def _infra_busy(self, wid):
        return ("infra", wid) in self._running

    def _build_inputs(self, w):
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

    def _var_in_file(self, w, name):
        if not w["var_file"]:
            return False
        try:
            f = self._check_var_file(self._ws_dir(w), w["var_file"])
            return re.search(rf"^\s*{re.escape(name)}\s*=", f.read_text(errors="ignore"), re.M) is not None
        except Exception:  # noqa: BLE001
            return False

    def _plan_ready(self, w, lastplan):
        if not lastplan or lastplan["applied_by"]:
            return None
        if time.time() - lastplan["started_at"] > PLAN_TTL:
            return None
        s = _summary(lastplan["summary"])
        return {"id": lastplan["id"], "changes": s.get("add", 0) + s.get("change", 0) + s.get("destroy", 0), "destroy": s.get("destroy", 0), "mode": s.get("mode", "apply")}

    def infra_action(self, actor, wid, action, d=None):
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
        with self._mu:
            if ("infra", wid) in self._running:
                raise self.Error("já existe uma execução em andamento neste workspace", 409)
            self._running.add(("infra", wid))
        try:
            plan_ref = None
            if action == "apply":
                plan_ref = self._validate_apply(w, d)
            if action in ("plan", "plan-destroy", "apply"):
                plain, secret, h, missing = self._build_inputs(w)
                if missing and action != "apply":
                    raise self.Error("faltam variáveis obrigatórias: " + ", ".join(missing))
            if action == "apply" and plan_ref["inputs_hash"] != self._build_inputs(w)[2]:
                raise self.Error("as variáveis mudaram depois do plan. Gere um novo plan para revisar", 409)
            if action == "init" and False:
                pass
            rid = self.db.x("INSERT INTO infra_runs(workspace_id,action,status,started_at,created_by,summary,log) VALUES(?,?,?,?,?,?,?)",
                            (wid, action, "running", time.time(), actor["username"], "{}", ""))
        except Exception:
            self._running.discard(("infra", wid))
            raise
        threading.Thread(target=self._infra_run, args=(w, wdir, sdir, b, action, rid, actor["username"], plan_ref), daemon=True).start()
        self.db.audit(actor["username"], f"infra.{action}", w["name"], f"execução #{rid}")
        if d.get("wait"):
            for _ in range(6000):
                if ("infra", wid) not in self._running:
                    break
                time.sleep(0.05)
        return {"run_id": rid}

    def _validate_apply(self, w, d):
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

    def _infra_run(self, w, wdir, sdir, b, action, rid, user, plan_ref):
        wid = w["id"]
        lines, secret_vals = [], []
        w = self._ws(wid)
        plain, secret, ihash, _ = self._build_inputs(w)
        secret_vals = [str(v) for v in secret.values() if len(str(v)) >= 4]

        def on_line(s):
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
                return self.infra_runner(base + args, None, env, timeout, on_line)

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
                    jrc = self.infra_runner(base + ["show", "-json", str(out)], None, env, 120, js.append)
                    summary = _plan_summary("\n".join(js)) if jrc == 0 else {}
                    summary["mode"] = "destroy" if action == "plan-destroy" else "apply"
                    summary["inputs_hash"] = ihash
                    self.db.x("UPDATE infra_runs SET plan_hash=? WHERE id=?", (hashlib.sha256(out.read_bytes()).hexdigest(), rid))
                elif rc == 0:
                    summary = {"add": 0, "change": 0, "destroy": 0, "changes": [], "mode": "apply", "inputs_hash": ihash, "no_changes": True}
                self._prune_plans(sdir, rid)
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
            self._running.discard(("infra", wid))
        if action in ("apply",) or status == "failed":
            try:
                self.notifier.send("infra.apply" if status == "success" else "infra.failed", f"Infraestrutura {w['name']}: {action} {'concluído' if status == 'success' else 'falhou'}", (lines[-1] if lines else "")[:300], link="#/infra")
            except Exception:  # noqa: BLE001
                pass
        if action == "apply" and status == "success":
            self.db.x("DELETE FROM settings WHERE key=?", (f"infra_out:{wid}",))

    def _prune_plans(self, sdir, keep_id):
        plans = sorted(sdir.glob("plan-*.tfplan"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in plans[5:]:
            p.unlink(missing_ok=True)

    # ---- resultados
    def infra_runs(self, actor, wid, limit=20):
        self.require(actor, "dev")
        self._ws(wid)
        return [_run_view(r) for r in self.db.q("SELECT id,action,status,started_at,finished_at,created_by,summary,applied_by FROM infra_runs WHERE workspace_id=? ORDER BY id DESC LIMIT ?", (wid, limit))]

    def infra_run(self, actor, run_id):
        self.require(actor, "dev")
        r = self.db.one("SELECT * FROM infra_runs WHERE id=?", (run_id,))
        if not r:
            raise self.Error("execução não encontrada", 404)
        v = _run_view(r)
        v["log"] = r["log"]
        return v

    def infra_outputs(self, wid):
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
        rc = self.infra_runner([b, f"-chdir={self._ws_dir(w)}", "output", "-json", f"-state={sdir / 'terraform.tfstate'}"], None, env, 60, buf.append)
        if rc != 0:
            raise self.Error("não foi possível ler os outputs: " + " ".join(buf)[:200], 502)
        try:
            data = json.loads("\n".join(buf) or "{}")
        except ValueError:
            raise self.Error("saída inesperada do OpenTofu", 502) from None
        return {"outputs": [{"name": k, "sensitive": bool(v.get("sensitive")), "value": None if v.get("sensitive") else v.get("value"), "type": v.get("type")} for k, v in sorted(data.items())]}

    def infra_resources(self, actor, wid):
        self.require(actor, "dev")
        w = self._ws(wid)
        b = self._infra_bin()
        sdir = self._ws_state_dir(w)
        if not b or not (sdir / "terraform.tfstate").exists():
            return {"resources": []}
        buf = []
        env = self._infra_env()
        env["TF_DATA_DIR"] = str(sdir / ".terraform")
        rc = self.infra_runner([b, f"-chdir={self._ws_dir(w)}", "state", "list", f"-state={sdir / 'terraform.tfstate'}"], None, env, 60, buf.append)
        return {"resources": [l.strip() for l in buf if l.strip()] if rc == 0 else []}

    def infra_register_servers(self, actor, wid, d):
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
            self.add_server(actor, name, ip, user, int(d.get("ssh_port") or 22))
            added.append({"name": name, "host": ip})
        self.db.audit(actor["username"], "infra.servidores_registrados", w["name"], f"{len(added)} novo(s)")
        return {"added": added, "skipped": skipped}


def _summary(text):
    try:
        return json.loads(text or "{}")
    except ValueError:
        return {}


def _run_view(r):
    if not r:
        return None
    v = {k: r[k] for k in ("id", "action", "status", "started_at", "finished_at") if k in r.keys()}
    s = _summary(r["summary"]) if "summary" in r.keys() else {}
    v["summary"] = {k: s[k] for k in ("add", "change", "destroy", "changes", "mode", "no_changes") if k in s}
    for k in ("created_by", "applied_by"):
        if k in r.keys():
            v[k] = r[k]
    return v


def _plan_summary(js):
    """Lê `show -json` do plan: contagem de recursos a criar/alterar/destruir e a lista com o endereço de cada um."""
    try:
        d = json.loads(js)
    except ValueError:
        return {}
    add = change = destroy = 0
    items = []
    for rc in d.get("resource_changes", []):
        acts = rc.get("change", {}).get("actions", [])
        if acts in (["no-op"], ["read"]):
            continue
        if acts == ["create"]:
            add += 1
            kind = "create"
        elif acts == ["delete"]:
            destroy += 1
            kind = "delete"
        elif acts == ["update"]:
            change += 1
            kind = "update"
        elif "delete" in acts and "create" in acts:
            add += 1
            destroy += 1
            kind = "replace"
        else:
            continue
        items.append({"address": rc.get("address"), "type": rc.get("type"), "action": kind})
    return {"add": add, "change": change, "destroy": destroy, "changes": items[:300]}
