"""Parte do motor Docker que fala com o `docker compose`. O documento aplicado já vem pronto de compose.py."""
import json
import os
import re
import subprocess
from typing import Any

from . import halt
from .engine_env import quoted_env_file
from .part import Part


class ComposeCliMixin(Part):
    def _compose_env(self) -> dict[str, Any]:
        """Ambiente mínimo: sem isso, um compose com ${PANEL_ADMIN_PASSWORD} leria os segredos do próprio painel."""
        full = self._env()
        keep = {k: full[k] for k in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY") if k in full}
        return {**keep, "COMPOSE_DISABLE_ENV_FILE": "1", "COMPOSE_EXPERIMENTAL_GIT_REMOTE": "0", "COMPOSE_EXPERIMENTAL_OCI_REMOTE": "0", "COMPOSE_MENU": "0", "COMPOSE_ANSI": "never"}

    def _compose(self, args, timeout, input_=None, env=None):
        """→ (código, stdout, stderr)"""
        try:
            p = halt.run(["docker", "compose", *args], capture_output=True, text=True, timeout=timeout, input=input_, env={**self._compose_env(), **(env or {})})
        except FileNotFoundError:
            return 127, "", "docker não encontrado no PATH"
        except subprocess.TimeoutExpired:
            return 124, "", f"tempo esgotado ({timeout}s): docker compose"
        return p.returncode, p.stdout, p.stderr

    def compose_version(self):
        rc, out, _ = self._compose(["version", "--short"], 15)
        return out.strip().lstrip("v") if rc == 0 else ""

    def compose_config(self, project, workdir, file, env, env_files=(), resolve=True):
        """Resolve o arquivo do repositório. → (documento | None, avisos ou erro)."""
        with quoted_env_file(env) as ef:
            args = ["--project-directory", str(workdir), "-p", project, "-f", str(file)]
            for f in [*env_files, ef]:      # o último vence: as variáveis do painel valem mais que as do repositório
                args += ["--env-file", str(f)]
            rc, out, err = self._compose([*args, "config", "--format", "json", *([] if resolve else ["--no-env-resolution"])], 60)
        warns = sorted({m.replace('\\"', '"') for m in re.findall(r'level=warning msg="((?:[^"\\]|\\.)*)"', err)})
        if rc != 0:
            text = "\n".join(line for line in err.splitlines() if "level=warning" not in line)
            return None, text.replace(str(workdir) + os.sep, "").strip()[-1500:]
        return json.loads(out), "\n".join(warns)

    def compose_up(self, project, workdir, doc, network="", main="", env=None, timeout=900):
        """Cria, liga o serviço principal à rede do painel (bancos e proxy) e só então inicia. Serviços sem mudança continuam no ar."""
        base = ["--project-directory", str(workdir), "-p", project, "-f", "-"]
        text = json.dumps({**doc, "services": self._with_log_limit(doc["services"])})
        rc, out, err = self._compose([*base, "up", "-d", "--no-start", "--no-build", "--remove-orphans"], timeout, text, env)
        if rc == 0:
            for net, name in ([(network, main)] if network and main else []):
                ok, why = self.connect_net(net, name)
                if not ok:
                    return False, f"não foi possível ligar {name} à rede {net}: {why}"
            rc, out, err = self._compose([*base, "up", "-d", "--no-build"], timeout, text, env)
        return rc == 0, (out + err).strip()[-3000:]

    def compose_ps(self, project) -> list[Any]:
        rc, out, _ = self._compose(["-p", project, "ps", "-a", "--format", "json"], 30)
        rows = []
        for line in out.splitlines() if rc == 0 else []:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            rows += [{"service": x.get("Service", ""), "name": x.get("Name", ""), "state": x.get("State", ""), "health": x.get("Health", ""), "exit_code": x.get("ExitCode", 0)} for x in (d if isinstance(d, list) else [d])]
        return rows

    def compose_down(self, project) -> tuple[bool, Any]:
        """Remove containers e redes; os volumes (dados) ficam."""
        rc, out, err = self._compose(["-p", project, "down", "--remove-orphans", "-t", "20"], 180)
        return rc == 0, (out + err).strip()[-800:]

    def compose_here(self, workdir) -> dict[Any, Any]:
        """{serviço: {"name", "image"}} dos containers que estão no ar e foram criados a partir desta pasta."""
        rc, out = self._run(["ps", "--filter", f"label=com.docker.compose.project.working_dir={workdir}", "--format", '{{.Label "com.docker.compose.service"}}|{{.Names}}|{{.Image}}'], timeout=15)
        rows = [line.split("|") for line in out.splitlines() if line.count("|") == 2] if rc == 0 else []
        return {service: {"name": name, "image": image} for service, name, image in rows}

    def compose_refresh(self, workdir, file, services, env) -> tuple[bool, Any]:
        """Baixa as imagens do arquivo e recria só o que mudou. Se não conseguir baixar, os containers atuais continuam no ar."""
        base = ["--project-directory", str(workdir), "-f", str(workdir / file)]
        rc, out, err = self._compose([*base, "pull", "--quiet", *services], 1800, env=env)
        if rc == 0:
            rc, out, err = self._compose([*base, "up", "-d", "--no-deps", *services], 300, env=env)
        return rc == 0, (out + err).strip()

    def compose_remove(self, workdir, file, env) -> tuple[bool, Any]:
        """Para e remove os containers do arquivo; os volumes (dados) ficam."""
        rc, out, err = self._compose(["--project-directory", str(workdir), "-f", str(workdir / file), "down", "-t", "20"], 180, env=env)
        return rc == 0, (out + err).strip()

    def bridge_address(self):
        """O endereço desta máquina visto pelos containers (host.docker.internal)."""
        rc, out = self._run(["network", "inspect", "bridge", "-f", "{{range .IPAM.Config}}{{println .Gateway}}{{end}}"], timeout=15)
        return next((x for x in out.split() if "." in x), "") if rc == 0 else ""

    def container_env(self, name, key):
        rc, out = self._run(["inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", name], timeout=15)
        return next((line[len(key) + 1:] for line in out.splitlines() if line.startswith(key + "=")), "") if rc == 0 else ""

    def container_started(self, name):
        rc, out = self._run(["inspect", "-f", "{{.State.StartedAt}}", name], timeout=15)
        return out.strip() if rc == 0 else ""
