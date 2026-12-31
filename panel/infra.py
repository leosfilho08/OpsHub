"""Infraestrutura como código no painel: workspaces OpenTofu/Terraform sobre `infra/tofu`.
Fluxo seguro: init → validar → PLAN (lista de recursos) → revisão → APPLY somente desse plan, por admin.
Valores sensíveis vão por variável de ambiente (TF_VAR_*), nunca em arquivo nem em log."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import snapbin, toolbox
from .hcl import coerce, parse_outputs, parse_resources, parse_variables
from .infrarun import _run_view, INSTALL_HINT, InfraRunMixin

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
MAX_FILE = 200_000
PROJECT_INFRA = Path(__file__).resolve().parent.parent / "infra"


# ------------------------------------------------------------------ execução
def default_runner(cmd, cwd, env, timeout, on_line):
    """Executa o comando e envia cada linha de saída para on_line. Devolve o código de saída."""
    p: Any = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        for line in p.stdout:
            on_line(line.rstrip("\n"))
        return p.wait()
    finally:
        timer.cancel()


class InfraMixin(InfraRunMixin):
    infra_runner = staticmethod(default_runner)
    infra_bin_override: str | None = None

    # ---- binário
    def infra_status(self) -> dict[str, Any]:
        b, ver = self._infra_bin(), ""
        if b:
            ver = self._infra_version(b) or (f"OpenTofu v{toolbox.TOFU_VERSION}, em container" if self.p.tools.on else "")
        return {"binary": b, "version": ver, "ready": bool(b), "hint": "" if b else INSTALL_HINT, "roots": [str(r) for r in self._infra_roots()],
                "workspaces": self.db.one("SELECT COUNT(*) n FROM infra_workspaces")["n"]}

    def _infra_bin(self):
        if self.infra_bin_override is not None:
            return self.infra_bin_override or None
        snapbin.refresh(("tofu", "terraform"))
        pref = self.db.setting("infra_bin")
        for c in ([pref] if pref else []) + ["tofu", "terraform"]:
            p = shutil.which(c)
            if p:
                return p
        return "tofu" if self.p.tools.on else None        # sem nada instalado, vem na imagem

    def _infra_version(self, b):
        """A primeira linha de `tofu version` na máquina, ou "" se ele não estiver instalado nela."""
        out = []
        try:
            rc = self.infra_runner([b, "version"], None, self._infra_env(), 15, out.append)
        except Exception:  # noqa: BLE001
            return ""
        return out[0] if out and rc == 0 else ""         # a mensagem de um programa que não abriu não é uma versão

    def _infra_call(self, w, cmd, env, timeout, on_line):
        """Roda o OpenTofu, no container dele quando dá. Módulos e providers são programas de outras pessoas (toolbox.py)."""
        if not self.p.tools.on:
            return self.infra_runner(cmd, None, env, timeout, on_line)
        path = self._ws_dir(w)
        root = next(r for r in self._infra_roots() if r == path or r in path.parents)
        try:
            image = self.p.tools.ready(self.p.tools.tofu_image(self._infra_version(cmd[0])))
        except toolbox.ToolError as e:
            raise self.Error(f"{e}. Para rodar com o programa instalado nesta máquina, use PANEL_TOOLS_ISOLATED=0", 502) from None
        # a rede é a da máquina: o emulador de AWS e um proxy costumam atender só nela
        argv, box, name = self.p.tools.command(image, cmd[1:], {**env, **toolbox.proxies()}, write=[root, self._ws_state_dir(w).resolve()], read=[Path(toolbox.home()) / ".aws"], cwd=path, network="host")
        try:
            return self.infra_runner(argv, None, box, timeout, on_line)
        finally:
            self.p.tools.drop(name)

    def _infra_roots(self) -> list[Any]:
        extra = os.environ.get("PANEL_INFRA_DIR", "")
        roots = [PROJECT_INFRA.resolve(), (self.cfg.data_dir / "infra-workspaces").resolve()]
        if extra:
            roots.append(Path(extra).resolve())
        return roots

    def _infra_env(self, secrets=None) -> dict[str, Any]:
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", str(self.cfg.data_dir)), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1"}
        for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_REGION"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        for k, v in (secrets or {}).items():
            env[f"TF_VAR_{k}"] = str(v)
        return env

    # ---- descoberta e cadastro
    def infra_discover(self, actor) -> list[Any]:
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

    def infra_create(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not NAME.match(name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        if self.db.one("SELECT id FROM infra_workspaces WHERE name=?", (name,)):
            raise self.Error("já existe um workspace com esse nome", 409, {"field": "name"})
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

    def infra_delete(self, actor, wid) -> dict[str, Any]:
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
    def _ws_vars(self, w) -> list[Any]:
        d = self._ws_dir(w)
        vs = []
        for f in sorted(d.glob("*.tf")):
            vs += parse_variables(f.read_text(errors="ignore"))
        return vs

    def infra_var_files(self, w) -> list[Any]:
        d = self._ws_dir(w)
        out = []
        for f in sorted(d.rglob("*.tfvars")) + sorted(d.rglob("*.tfvars.json")):
            if ".terraform" in f.parts:
                continue
            out.append(str(f.relative_to(d)))
        return out

    def infra_view(self, wid) -> dict[str, Any]:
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

    def infra_list(self, actor) -> list[Any]:
        self.require(actor, "dev")
        out = []
        for w in self.db.q("SELECT id FROM infra_workspaces ORDER BY name"):
            try:
                out.append(self.infra_view(w["id"]))
            except Exception as e:  # noqa: BLE001
                out.append({"id": w["id"], "error": str(e)})
        return out

    def infra_set_vars(self, actor, wid, d) -> dict[str, Any]:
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

    def infra_file(self, actor, wid, name) -> dict[str, Any]:
        self.require(actor, "dev")
        d = self._ws_dir(self._ws(wid))
        f = (d / name).resolve()
        if d not in f.parents or f.suffix not in (".tf", ".tfvars", ".tftpl", ".example") or not f.is_file():
            raise self.Error("arquivo não encontrado", 404)
        txt = f.read_text(errors="ignore")[:MAX_FILE]
        # valores de variáveis sensíveis em .tfvars não são mostrados
        txt = re.sub(r'(?im)^(\s*\w*(password|secret|token|private)\w*\s*=\s*).+$', r'\1"••••"', txt)
        return {"name": name, "content": txt}
