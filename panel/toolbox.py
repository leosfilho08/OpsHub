"""Git, Ansible e OpenTofu em containers próprios.

Os três trabalham com código de outras pessoas: um repositório baixado, um playbook, um módulo ou um provider. Rodando direto na máquina, com o
usuário do painel, eles alcançariam o Docker, o banco do painel e as chaves. Aqui cada execução ganha um container descartável, sem privilégios,
que enxerga só as pastas de que precisa, nos mesmos caminhos da máquina (assim o comando é igual ao de antes). O Docker nunca entra nele.

- Git: baixar e abrir o código de endereços http(s). Repositório local e por SSH usam as chaves daqui e só a equipe cadastra: seguem na máquina.
- Ansible: playbooks de repositórios da pessoa. Os da própria Opsteira configuram os servidores e seguem na máquina.
- OpenTofu e Terraform: sempre, na mesma versão instalada na máquina, porque o arquivo de estado depende dela."""
import hashlib
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import halt, legacy, progress

LABEL = "opsteira.tool"
GIT_IMAGE = "alpine/git:v2.49.1"
TOFU_IMAGE, TERRAFORM_IMAGE, TOFU_VERSION = "ghcr.io/opentofu/opentofu", "hashicorp/terraform", "1.10.6"
ANSIBLE_FILE = """FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ansible openssh-client sshpass git ca-certificates python3-jmespath && rm -rf /var/lib/apt/lists/*
"""
ANSIBLE_IMAGE = "opsteira/ansible:" + hashlib.sha256(ANSIBLE_FILE.encode()).hexdigest()[:12]
NAMES = {GIT_IMAGE: "o Git", ANSIBLE_IMAGE: "o Ansible"}
IDLE_SECONDS = 120          # download parado: a publicação não espera mais que isto por tentativa
RETRY_SECONDS = 600         # uma publicação chama o Git várias vezes; sem isto, cada chamada esperaria o mesmo download que não anda
PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")       # Debian e Ubuntu; Fedora
CA_NAMES = ("SSL_CERT_FILE", "GIT_SSL_CAINFO", "REQUESTS_CA_BUNDLE")
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class ToolError(Exception):
    pass


def home():
    return os.environ.get("HOME") or "/tmp"


def proxies() -> dict[Any, Any]:
    return {k: os.environ[k] for k in PROXIES if os.environ.get(k)}


def _loopback(address) -> bool:
    return (urlsplit(address if "://" in address else f"http://{address}").hostname or "") in LOOPBACK


class Toolbox:
    def __init__(self, engine, folder, on=True, memory="2g") -> None:
        self.engine, self.folder, self.on, self.memory = engine, Path(folder), on, memory
        self._failed = {}           # imagem que não baixou -> quando

    # ------------------------------------------------------------------ imagens
    def ready(self, image, patient=True):
        """Garante a imagem aqui, baixando ou montando na primeira vez. `patient=False`: se acabou de falhar, não tenta de novo agora."""
        if self._docker(["image", "inspect", image], 30)[0] == 0:
            return image
        if not patient and time.time() - self._failed.get(image, 0) < RETRY_SECONDS:
            raise ToolError(f"a imagem {image} não baixou há pouco")
        what = NAMES.get(image, f"a imagem {image}")
        if image == ANSIBLE_IMAGE:
            ok, out = self.engine.bring(image, what, self._build_ansible, 1800)
        else:
            ok, out = self.engine.bring(image, what, lambda: self.engine.pull_said(image, what, idle=IDLE_SECONDS, attempts=2), 900)
        if not ok:
            self._failed[image] = time.time()
            raise ToolError(f"não consegui preparar a imagem {image}: {out.strip()[-300:]}")
        return image

    def _build_ansible(self) -> tuple[bool, Any]:
        lent = proxies()
        net = ["--network", "host"] if any(_loopback(v) for k, v in lent.items() if "no" not in k.lower()) else []
        rc, out = self._docker(["build", "-t", ANSIBLE_IMAGE, *net, *(x for k in lent for x in ("--build-arg", k)), "-"], 1800, ANSIBLE_FILE)
        return rc == 0, out

    def _docker(self, args, timeout, text=None):
        try:
            p = halt.run(["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout, input=text, env=self.engine._env())
        except FileNotFoundError:
            return 127, "o Docker não está instalado"
        except subprocess.TimeoutExpired:
            return 124, "o Docker demorou demais"
        return p.returncode, p.stdout + p.stderr

    @staticmethod
    def tofu_image(version_text) -> str:
        """A imagem da mesma versão que `tofu version` mostrou na máquina; sem nada instalado, a padrão."""
        m = re.search(r"\bv(\d+\.\d+\.\d+(?:-[0-9a-z.]+)?)", version_text or "")
        return f"{TERRAFORM_IMAGE if 'Terraform' in (version_text or '') else TOFU_IMAGE}:{m[1] if m else TOFU_VERSION}"

    # ------------------------------------------------------------------ montar o comando
    def _user_file(self):
        """O ssh não funciona para um usuário sem nome, e o do painel não existe dentro da imagem."""
        f, line = self.folder / "passwd", f"opsteira:x:{os.getuid()}:{os.getgid()}::{home()}:/bin/sh\n"
        if not f.is_file() or f.read_text() != line:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = f.with_name(f"passwd.{uuid.uuid4().hex[:6]}")
            part.write_text(line)
            part.replace(f)
        return f

    def command(self, image, argv, env, write=(), read=(), cwd=None, network="bridge") -> tuple[list[Any], dict[str, Any], str]:
        """(comando, variáveis, nome do container). O valor das variáveis vai pelo ambiente do Docker: na linha de comando, outro usuário o veria."""
        name, base = f"tb-ferramenta-{uuid.uuid4().hex[:12]}", home()
        ca = next((f for f in CA_FILES if os.path.isfile(f)), None)
        env = {**{k: v for k, v in env.items() if k not in ("PATH", "HOME")}, **({k: ca for k in CA_NAMES} if ca else {})}
        mounts = [(self._user_file(), "/etc/passwd", True), *((p, p, False) for p in write), *((p, p, True) for p in (*read, *([ca] if ca else [])) if os.path.exists(p))]
        args = ["docker", "run", "--rm", "--init", "--name", name, "--label", f"{LABEL}=1", "--user", f"{os.getuid()}:{os.getgid()}", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--security-opt", "label=disable", "--read-only", "--tmpfs", "/tmp:mode=1777", "--tmpfs", f"{base}:mode=0700,uid={os.getuid()},gid={os.getgid()}",
                "--memory", self.memory, "--memory-swap", self.memory, "--pids-limit", "2048", "--log-driver", "none", "--network", network, "-e", f"HOME={base}"]
        for src, dst, readonly in mounts:
            args += ["--mount", f"type=bind,src={src},dst={dst}" + (",readonly" if readonly else "")]
        for k in env:
            args += ["-e", k]
        if cwd:
            args += ["-w", str(cwd)]
        return [*args, image, *argv], {**self.engine._env(), **env}, name

    def drop(self, name) -> None:
        """Parar de esperar pelo comando não para o container."""
        self._docker(["rm", "-f", "-v", name], 60)

    def clean(self) -> None:
        """Sobras de um painel que caiu no meio."""
        found = list(dict.fromkeys(c for mark in legacy.marks("tool") for c in self._docker(["ps", "-aq", "--filter", f"label={mark}=1"], 30)[1].split())) if self.on else []
        if found:
            self._docker(["rm", "-f", "-v", *found], 120)

    # ------------------------------------------------------------------ Git
    def git(self, args, env, folder, timeout):
        """Roda o git com `folder` à vista. Devolve o resultado do processo, ou None quando este comando precisa da máquina."""
        if not self.on or self._machine_login() and not env.get("GIT_CONFIG_GLOBAL"):
            return None
        rules, network = [], "bridge"
        for line in self._network_rules():
            key, _, value = line.partition(" ")
            rules += ["-c", f"{key}={value}"]
            network = "host" if key.endswith("proxy") and _loopback(value) else network
        lent = proxies()
        if any(_loopback(v) for k, v in lent.items() if "no" not in k.lower()):
            network = "host"            # o programa que faz a ponte para a internet só atende nesta máquina
        try:
            self.ready(GIT_IMAGE, patient=False)
        except ToolError as e:
            progress.note(f"⚠ segui com o Git desta máquina: {str(e)[:200]}")
            return None                 # sem a imagem, a publicação não pode parar: valem as proteções de gitops.py
        # os hooks e os filtros da máquina não existem lá dentro, e o usuário também não
        cmd, box, name = self.command(GIT_IMAGE, [*rules, *args], {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", **lent}, write=[folder], cwd=folder, network=network)
        try:
            return halt.run(cmd, capture_output=True, text=True, timeout=timeout, env=box, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            self.drop(name)
            raise

    @staticmethod
    def _machine_login() -> bool:
        """O Git desta máquina tem login guardado? Um repositório pode depender dele, e ele não entra no container."""
        base = Path(home())
        try:
            return (base / ".netrc").exists() or (base / ".git-credentials").exists() or bool(re.search(r"^\s*(helper|insteadof)\s*=", (base / ".gitconfig").read_text(errors="replace"), re.M | re.I))
        except OSError:
            return False

    @staticmethod
    def _network_rules():
        """Do ~/.gitconfig, só o que diz como chegar à internet."""
        try:
            p = subprocess.run(["git", "config", "--global", "--get-regexp", r"^http\.(.*\.)?(proxy|proxyauthmethod|sslverify)$"], capture_output=True, text=True, timeout=5, env={"PATH": os.environ.get("PATH", ""), "HOME": home()})
        except (OSError, subprocess.TimeoutExpired):
            return []
        return p.stdout.splitlines() if p.returncode == 0 else []
