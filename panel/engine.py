"""Motor de containers. DockerEngine usa a CLI do Docker; os testes usam um motor simulado com a mesma interface."""
import calendar
import contextlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from . import halt, legacy, pkgcache, progress
from .errors import PanelError
from .imagescan import ImageScanMixin, OFFLINE, TRIVY_IMAGE
from .composecli import ComposeCliMixin
from .dockersock import ContainerStats
from .engine_env import env_file
from .enginecopies import CopiesMixin
from .enginepitr import PitrEngineMixin
from .enginelogs import DockerLogsMixin
from .enginenet import NetworksCliMixin
from .enginetests import TestRunsMixin
from .enginefiles import FilesMixin
from .hostusage import parse_usage, read_command
from .imagepull import ImagePullMixin


OWN_INIT = re.compile(r'["\s/](?:init|my_init|tini(?:-static)?|dumb-init|catatonit|s6-svscan|systemd)["\s]')


def port_free(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0

RUNS_AS = ("Entrypoint", "Cmd", "Env", "User", "WorkingDir", "ExposedPorts", "Volumes", "Healthcheck", "Shell")     # o que muda o comportamento da imagem
COSIGN_ERRORS = (("no signatures found", "a imagem não foi assinada"), ("no matching signatures", "a imagem foi assinada com outra chave, diferente da que está em data/cosign.pub"),
                 ("UNAUTHORIZED", "o registry recusou o login; cadastre o acesso em Integrações, Docker Hub e registries"))


class DockerEngine(CopiesMixin, FilesMixin, PitrEngineMixin, DockerLogsMixin, ComposeCliMixin, NetworksCliMixin, ImageScanMixin, ImagePullMixin, TestRunsMixin):
    def __init__(self, network=legacy.NAME, host=None, name="local") -> None:
        self.network = network
        self.host = host          # ex.: ssh://usuario@servidor:22 (None = Docker local)
        self.name = name
        self._views = {}
        self._stats: Any = None        # ContainerStats, descoberto no primeiro uso

    def for_server(self, server):
        """Motor apontado para outro servidor (Docker via SSH). server=None devolve o local."""
        if not server:
            return self
        if server.get("kind") == "kubernetes":
            from .kube import KubeEngine
            key = "k8s:" + server["name"]
            if key not in self._views:
                self._views[key] = KubeEngine(server)
            return self._views[key]
        host = f"ssh://{server['ssh_user']}@{server['host']}:{server['ssh_port']}"
        if host not in self._views:
            self._views[host] = DockerEngine(self.network, host=host, name=server["name"])
        return self._views[host]

    def _env(self) -> dict[str, Any]:
        env = dict(os.environ)
        if self.host:
            env["DOCKER_HOST"] = self.host
        else:
            env.pop("DOCKER_HOST", None)
        return env

    def push_image_to(self, image, dest, config=None):
        """Copia a imagem para outro servidor sem precisar de registry: docker save | docker load."""
        if getattr(dest, "kind", "docker") == "kubernetes":
            return dest.receive_image(image, self, config)
        if dest is self or dest.host == self.host:
            return True, "mesmo servidor"
        try:
            save: Any = subprocess.Popen(["docker", "save", image], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self._env())
            load = subprocess.run(["docker", "load"], stdin=save.stdout, capture_output=True, text=True, env=dest._env(), timeout=1800)
            save.stdout.close()
            err = save.stderr.read().decode(errors="ignore")
            save.wait()
        except FileNotFoundError:
            return False, "docker não encontrado no PATH"
        except subprocess.TimeoutExpired:
            return False, "tempo esgotado ao enviar a imagem"
        ok = save.returncode == 0 and load.returncode == 0
        return ok, (err + load.stdout + load.stderr)[-800:]

    # --- proxy (Caddy): domínios, HTTPS automático e balanceamento
    def ensure_proxy(self, caddyfile, http_port, https_port):
        if self.status("tb-proxy") == "running":
            return True, "já em execução"
        self._run(["rm", "-f", "tb-proxy"], timeout=30)
        rc, out = self._run(["run", "-d", "--name", "tb-proxy", "--network", self.network, "--restart", "unless-stopped", *self._log_args(),
                             "-p", f"{http_port}:80", "-p", f"{https_port}:443",
                             "-v", f"{caddyfile}:/etc/caddy/Caddyfile:z", "-v", "tb-caddy-data:/data", "-v", "tb-caddy-config:/config",
                             "caddy:2-alpine"], timeout=300)
        return rc == 0, out.strip()[-800:]

    def hash_password(self, password):
        """O resumo (bcrypt) que o proxy usa para conferir uma senha. A senha vai pela entrada, nunca na linha de comando."""
        rc, out = self._run(["run", "--rm", "-i", "--network", "none", "caddy:2-alpine", "caddy", "hash-password"], timeout=300, input_=password + "\n")
        found = re.search(r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}", out)
        return found[0] if rc == 0 and found else ""

    def remove_proxy(self) -> None:
        self._run(["rm", "-f", "tb-proxy"], timeout=30)

    def ensure_tunnel(self, token) -> tuple[bool, Any]:
        """O programa que liga este computador à Cloudflare. Só conversa com o proxy, pela rede do Docker; nenhuma porta é aberta."""
        self._run(["rm", "-f", "tb-tunel"], timeout=30)
        with env_file({"TUNNEL_TOKEN": token}) as ef:
            rc, out = self._run(["run", "-d", "--name", "tb-tunel", "--network", self.network, "--restart", "unless-stopped", *self._log_args(), "--memory", "256m", "--cap-drop", "ALL",
                                 "--security-opt", "no-new-privileges", "--read-only", "--env-file", ef, "cloudflare/cloudflared:latest", "tunnel", "--no-autoupdate", "run"], timeout=300)
        return rc == 0, out.strip()[-800:]

    def remove_tunnel(self) -> None:
        self._run(["rm", "-f", "tb-tunel"], timeout=30)

    def reload_proxy(self) -> tuple[bool, Any]:
        rc, out = self._run(["exec", "tb-proxy", "caddy", "reload", "--config", "/etc/caddy/Caddyfile", "--force"], timeout=60)
        return rc == 0, out.strip()[-800:]

    def read_proxy_log(self, path, since, limit):
        """O que o proxy escreveu desde `since` = (arquivo, posição). Devolve (bytes, (arquivo, início da leitura)); (b"", None) se não há o que ler."""
        rc, out = self._run(["exec", "tb-proxy", "stat", "-c", "%i %s", path], timeout=20)
        if rc != 0:
            return b"", None
        file, size = (int(x) for x in out.split()[:2])
        start = since[1] if since and since[0] == file and since[1] <= size else 0
        start = max(start, size - limit)
        if start == size:
            return b"", (file, start)
        try:
            p = subprocess.run(["docker", "exec", "tb-proxy", "sh", "-c", f'tail -c +{start + 1} "$0" | head -c {size - start}', path], capture_output=True, timeout=60, env=self._env())
        except (OSError, subprocess.TimeoutExpired):
            return b"", None
        return (p.stdout, (file, start)) if p.returncode == 0 else (b"", None)

    # ------------------------------------------------------------- utilidades
    def _run(self, args, timeout=900, input_=None, config=None):
        """`config`: pasta DOCKER_CONFIG isolada (credenciais de registry só durante um pipeline; nunca o ~/.docker do usuário)."""
        try:
            p = halt.run(["docker", *(["--config", config] if config else []), *args], capture_output=True, text=True, timeout=timeout, input=input_, env=self._env())
        except FileNotFoundError:
            return 127, "docker não encontrado no PATH"
        except subprocess.TimeoutExpired:
            return 124, f"tempo esgotado ({timeout}s): docker {' '.join(args[:2])}"
        return p.returncode, (p.stdout + p.stderr)

    def available(self) -> tuple[bool, str]:
        rc, out = self._run(["info", "--format", "{{.ServerVersion}}"], timeout=15)
        return rc == 0, out.strip()

    def proxy_version(self):
        """A versão do Caddy que está rodando ("" se o proxy está desligado)."""
        rc, out = self._run(["exec", "tb-proxy", "caddy", "version"], timeout=6)
        return out.strip() if rc == 0 else ""

    def ensure_network(self) -> None:
        rc, _ = self._run(["network", "inspect", self.network], timeout=15)
        if rc != 0:
            self._run(["network", "create", self.network], timeout=30)

    # ------------------------------------------------------------- imagens
    def build(self, image, context, dockerfile, build_args, config=None, cache_ref="", target="") -> tuple[bool, Any]:
        cached = self._with_packages(dockerfile, image)
        args = ["build", "-t", image, "-f", str(cached or dockerfile), *(["--target", target] if target else [])]
        if cache_ref:       # reaproveita camadas de builds anteriores (cache inline publicado no registry)
            args += ["--cache-from", cache_ref, "--build-arg", "BUILDKIT_INLINE_CACHE=1"]
        for k, v in build_args.items():
            args += ["--build-arg", f"{k}={v}"]
        args.append(str(context))
        try:
            rc, out = self._run(args, timeout=1800, config=config)
        finally:
            if cached:
                shutil.rmtree(cached.parent, ignore_errors=True)
        return rc == 0, out[-6000:]

    def _with_packages(self, dockerfile, image):
        """Cópia do Dockerfile gerado, com o cache de pacotes; None se não muda nada. Só o BuildKit entende: sem ele, vale o arquivo como está."""
        try:
            text = Path(dockerfile).read_text()
        except (OSError, ValueError):
            return None
        new = pkgcache.with_mounts(text, pkgcache.slug_of(image))
        if new == text or os.environ.get("DOCKER_BUILDKIT") == "0" or self._run(["buildx", "version"], timeout=15)[0] != 0:
            return None
        folder = Path(tempfile.mkdtemp(prefix="opsteira-build-"))
        copy = folder / "Dockerfile"
        copy.write_text(new)
        ignore = Path(f"{dockerfile}.dockerignore")         # o Docker procura esta lista ao lado do Dockerfile que recebe
        if ignore.is_file() and not ignore.is_symlink():
            shutil.copyfile(ignore, f"{copy}.dockerignore")
        return copy

    def push_as(self, image, ref, config=None) -> tuple[bool, Any]:
        """Envia a imagem com o nome que ela tem no registry, sem deixar uma etiqueta a mais no computador."""
        rc, out = self._run(["tag", image, ref], timeout=30)
        if rc == 0:
            rc, out = self._run(["push", "--quiet", ref], timeout=1800, config=config)
            self._run(["rmi", ref], timeout=30)
        return rc == 0, out.strip()[-300:]

    def push_cache(self, image, cache_ref, config=None) -> tuple[bool, Any]:
        """Publica a imagem recém-construída como cache (tag buildcache) para os próximos builds."""
        rc, out = self._run(["tag", image, cache_ref], timeout=30)
        if rc != 0:
            return False, out.strip()[-200:]
        rc, out = self._run(["push", "--quiet", cache_ref], timeout=900, config=config)
        return rc == 0, out.strip()[-200:]

    # ------------------------------------------------------------- cadeia de suprimentos
    def login_registry(self, host, user, password, config) -> tuple[bool, Any]:
        """docker login com a senha pela entrada padrão (nunca na linha de comando) em uma pasta de configuração isolada."""
        rc, out = self._run(["login", host, "-u", user, "--password-stdin"], timeout=60, input_=password, config=config)
        return rc == 0, out.strip()[-300:].replace(password, "***")

    def image_available(self, ref, config=None):
        """A imagem existe aqui ou no registry (e as credenciais servem)? Falhar cedo evita descobrir isso no meio do build/deploy."""
        rc, _ = self._run(["image", "inspect", ref], timeout=15)
        if rc == 0:
            return True, "presente localmente"
        rc, out = self._run(["manifest", "inspect", ref], timeout=60, config=config)
        return rc == 0, "encontrada no registry" if rc == 0 else out.strip()[-300:]

    def pull(self, ref, config=None):
        if progress.listening():
            ok, out = self.pull_said(ref, config=config)
            return ok, out.strip()[-300:]
        rc, out = self._run(["pull", "--quiet", ref], timeout=900, config=config)
        return rc == 0, out.strip()[-300:]

    def tag(self, src, dst) -> bool:
        rc, _ = self._run(["tag", src, dst], timeout=30)
        return rc == 0

    def image_fingerprint(self, image) -> dict[str, Any] | None:
        """O que a imagem é por dentro: camadas (hash do conteúdo) e como ela roda. O Id muda conforme o Docker guarda as imagens; isto não."""
        rc, out = self._run(["image", "inspect", image], timeout=20)
        try:
            d = json.loads(out)[0] if rc == 0 else None
        except (ValueError, IndexError):
            d = None
        layers = ((d or {}).get("RootFS") or {}).get("Layers")
        if not d or not layers:
            return None
        c = d.get("Config") or {}
        return {"layers": layers, **{k: c[k] for k in RUNS_AS if c.get(k)}}

    def image_id(self, image):
        rc, out = self._run(["image", "inspect", "-f", "{{.Id}}", image], timeout=20)
        return out.strip() if rc == 0 and out.strip().startswith("sha256:") else None

    def container_image(self, name):
        """O Id da imagem com que o container foi criado; "" se ele não existe."""
        rc, out = self._run(["inspect", "-f", "{{.Image}}", name], timeout=20)
        return out.strip() if rc == 0 and out.strip().startswith("sha256:") else ""

    def container_digests(self, name) -> set[Any]:
        """Os resumos, no registry, da imagem que o container usa. No Docker atual, o próprio Id já é um deles."""
        ident = self.container_image(name)
        rc, out = self._run(["image", "inspect", "-f", "{{range .RepoDigests}}{{println .}}{{end}}", ident or "-"], timeout=20)
        return {ident, *(x.rpartition("@")[2] for x in out.split() if "@sha256:" in x)} if rc == 0 else set()

    def remote_digest(self, ref):
        """O resumo atual de uma imagem no registry, sem baixar nada; "" se não deu para perguntar."""
        rc, out = self._run(["buildx", "imagetools", "inspect", ref, "--format", "{{.Manifest.Digest}}"], timeout=40)
        m = re.search(r"^sha256:[0-9a-f]{64}$", out.strip(), re.M)
        return m[0] if rc == 0 and m else ""

    def sbom_image(self, image):
        """SBOM CycloneDX da imagem com Syft ou Trivy, se instalados. → (texto JSON | None, ferramenta)."""
        for tool, cmd in (("syft", ["syft", image, "-o", "cyclonedx-json", "-q"]), ("trivy", ["trivy", "image", "--quiet", "--format", "cyclonedx", image])):
            if shutil.which(tool):
                rc, out = self._run_raw(cmd)
                if rc == 0 and out.lstrip().startswith("{"):
                    return out, tool
        if self.image_exists(TRIVY_IMAGE):        # já foi baixado para a varredura
            with self._scan_turn():
                rc, out = self._trivy(["image", "--quiet", "--format", "cyclonedx", *OFFLINE, image])
            if rc == 0 and "{" in out:
                return out[out.index("{"):], "trivy"
        return None, ""

    def signed_ref(self, image):
        """A cópia que está nesta máquina, pelo conteúdo (nome@sha256). Conferir só a tag olharia o que está no registry agora, que pode ser outra imagem."""
        if "@sha256:" in image:
            return image
        rc, out = self._run(["image", "inspect", "-f", "{{range .RepoDigests}}{{println .}}{{end}}", image], timeout=20)
        known = [ln for ln in out.split() if "@sha256:" in ln] if rc == 0 else []
        if not known:
            return None
        head, _, last = image.rpartition("/")
        name = f"{head}/{last.split(':')[0]}" if head else last.split(":")[0]
        return next((d for d in known if d.split("@")[0] == name), f"{name}@{known[0].split('@', 1)[1]}")

    def cosign_verify(self, image, pubkey_path, config=None):
        """→ (ok, detalhe, executou). Só verifica assinaturas com chave pública (cosign); sem o binário, não executa."""
        if not shutil.which("cosign"):
            return False, "cosign não instalado", False
        ref = self.signed_ref(image)
        if not ref:
            return False, "esta imagem só existe nesta máquina, então não há assinatura no registry para conferir", True
        cmd = ["cosign", "verify", "--key", str(pubkey_path)]
        rc, out = self._run_raw([*cmd, ref], timeout=180, config=config)
        if rc == 0:
            return True, f"conteúdo {ref.rsplit(':', 1)[1][:12]}, com registro público (Rekor)", True
        # assinar sem publicar no registro de transparência é comum em projeto privado; a assinatura com a chave continua sendo conferida
        rc, again = self._run_raw([*cmd, "--insecure-ignore-tlog=true", ref], timeout=180, config=config)
        if rc == 0:
            return True, f"conteúdo {ref.rsplit(':', 1)[1][:12]}, sem registro público (Rekor)", True
        errors = [ln for ln in again.splitlines() if ln.strip() and not ln.startswith("WARNING")]
        why = (errors or ["sem detalhes"])[-1].split("error during command execution: ")[-1].strip()[-300:]
        return False, next((text for mark, text in COSIGN_ERRORS if mark in why), why), True

    def inspect_runtime(self, name):
        """Configuração REAL de um container em execução (para detectar desvios): privilégios, capacidades, montagens, imagem."""
        return self.inspect_runtimes([name]).get(name)

    def inspect_runtimes(self, names) -> dict[Any, Any]:
        """{container: a configuração dele} em um pedido só; quem não existe fica de fora."""
        if not names:
            return {}
        _, out = self._run(["inspect", "--type", "container", *names], timeout=20 + len(names) // 10)
        try:
            found = json.JSONDecoder().raw_decode(out.lstrip())[0]          # depois da lista vêm os avisos dos que faltam
        except ValueError:
            return {}
        return {c.get("Name", "").lstrip("/"): self._runtime_of(c) for c in found} if isinstance(found, list) else {}

    @staticmethod
    def _runtime_of(c) -> dict[str, Any]:
        hc, st = c.get("HostConfig") or {}, c.get("State") or {}
        return {"image_id": c.get("Image", ""), "image": (c.get("Config") or {}).get("Image", ""), "privileged": bool(hc.get("Privileged")), "cap_add": hc.get("CapAdd") or [],
                "read_only": bool(hc.get("ReadonlyRootfs")), "network_mode": hc.get("NetworkMode", ""), "networks": sorted((c.get("NetworkSettings") or {}).get("Networks") or {}), "pid_mode": hc.get("PidMode", ""), "ipc_mode": hc.get("IpcMode", ""),
                "mounts": [m.get("Source", "") for m in (c.get("Mounts") or [])], "devices": len(hc.get("Devices") or []), "security_opt": hc.get("SecurityOpt") or [],
                "user": (c.get("Config") or {}).get("User", ""), "restart_count": c.get("RestartCount", 0), "oom_killed": bool(st.get("OOMKilled")), "running": bool(st.get("Running"))}

    def daemon_info(self):
        rc, out = self._run(["info", "--format", "{{json .}}"], timeout=20)
        try:
            return json.loads(out) if rc == 0 else None
        except ValueError:
            return None

    def trust_host(self, host, user, port):
        """Primeira conexão a um servidor: guarda a chave dele em known_hosts. Se a chave mudar depois, o SSH recusa. → impressão digital ou ""."""
        self._run_raw(["ssh", "-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-p", str(port), "-l", user, "--", host, "true"], timeout=20)
        rc, out = self._run_raw(["ssh-keygen", "-l", "-F", host if int(port) == 22 else f"[{host}]:{port}"], timeout=10)
        m = re.search(r"SHA256:\S+", out)
        return m[0] if rc == 0 and m else ""

    def host_usage(self, server, root="/") -> dict[str, Any] | None:
        """Processador, memória e disco da outra máquina, por SSH (serverpage.py). None se ela não respondeu no formato esperado."""
        rc, out = self._run_raw(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-p", str(server["ssh_port"]), "-l", server["ssh_user"], "--", server["host"], read_command(root)], timeout=20)
        return parse_usage(out) if rc == 0 else None

    def ensure_net(self, name):
        rc, _ = self._run(["network", "inspect", name], timeout=15)
        if rc != 0:
            rc, out = self._run(["network", "create", "--label", f"{legacy.NAME}=1", name], timeout=30)
            return rc == 0, out.strip()[-200:]
        return True, ""

    def connect_net(self, net, container, aliases=()) -> tuple[bool, Any]:
        rc, out = self._run(["network", "connect", *[x for a in aliases for x in ("--alias", a)], net, container], timeout=20)
        return rc == 0 or "already exists" in out, out.strip()[-200:]

    def disconnect_net(self, net, container) -> tuple[bool, Any]:
        rc, out = self._run(["network", "disconnect", net, container], timeout=30)
        return rc == 0 or "is not connected" in out, out.strip()[-200:]

    def container_networks(self, container) -> set[Any] | None:
        """Redes a que o container está ligado, ou None se ele não existe."""
        rc, out = self._run(["inspect", "-f", "{{json .NetworkSettings.Networks}}", container], timeout=15)
        try:
            return set(json.loads(out.strip()) or {}) if rc == 0 else None
        except ValueError:
            return None

    def remove_net(self, name) -> tuple[bool, Any]:
        """Apaga a rede se só o proxy ainda estiver nela. Com qualquer outro container, o Docker recusa e ela fica."""
        self._run(["network", "disconnect", name, "tb-proxy"], timeout=30)
        rc, out = self._run(["network", "rm", name], timeout=30)
        return rc == 0, out.strip()[-200:]

    def _run_raw(self, cmd, timeout=900, config=None):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, env={**os.environ, "DOCKER_CONFIG": config} if config else None)
            return p.returncode, p.stdout + p.stderr
        except Exception as e:  # noqa: BLE001
            return 1, str(e)

    def remove_image(self, image) -> None:
        self._run(["rmi", image], timeout=60)

    # ------------------------------------------------------------- containers
    @staticmethod
    def _runtime_args(rt) -> list[Any]:
        """Endurecimento opcional por aplicação: rootfs somente leitura, tmpfs, seccomp/AppArmor, usuário e limite de processos."""
        a = []
        if rt.get("read_only"):
            a += ["--read-only"]
        for t in sorted(set((rt.get("tmpfs") or []) + (["/tmp"] if rt.get("read_only") else []))):
            a += ["--tmpfs", f"{t}:rw,nosuid,noexec,size=64m"]
        if rt.get("seccomp_path"):
            a += ["--security-opt", f"seccomp={rt['seccomp_path']}"]
        if rt.get("apparmor"):
            a += ["--security-opt", f"apparmor={rt['apparmor']}"]
        if rt.get("user"):
            a += ["--user", rt["user"]]
        a += ["--pids-limit", str(rt.get("pids_limit") or 512)]
        return a

    def _init_args(self, image) -> list[Any]:
        """Um processo 1 que repassa o pedido para encerrar. Sem ele, Node e Python sem tratamento próprio nunca o recebem, e cada troca de versão
        esperava 10 s até o corte. A imagem que já traz o seu (s6, tini, systemd) exige ser a primeira e continua como está."""
        rc, out = self._run(["image", "inspect", "-f", "{{json .Config.Entrypoint}} {{json .Config.Cmd}}", image], timeout=15)
        return ["--init"] if rc == 0 and not OWN_INIT.search(out) else []

    def start(self, name, image, env, host_port, container_port, labels=None, memory="512m", cpus="1", hardened=True, bind="127.0.0.1", volumes=None, command=None, k8s=None, runtime=None):
        self.stop(name)
        rt = runtime or {}
        args = ["run", "-d", "--name", name, "--network", rt.get("network") or self.network, "--restart", "unless-stopped", *self._init_args(image),
                "--memory", memory, "--cpus", cpus, *self._log_args(), *self._runtime_args(rt)]
        if container_port:
            args += ["-p", f"{bind}:{host_port}:{container_port}"]
        for vol, path in (volumes or []):
            args += ["-v", f"{vol}:{path}"]
        if hardened:
            args += ["--security-opt", "no-new-privileges", "--cap-drop", "ALL", "--cap-add", "NET_BIND_SERVICE"]
        for k, v in (labels or {}).items():
            args += ["--label", f"{k}={v}"]
        with env_file(env) as ef:
            args += ["--env-file", ef, image, *(__import__("shlex").split(command) if command else [])]
            extra = rt.get("extra_networks") or []
            if not extra:
                rc, out = self._run(args, timeout=120)
                return rc == 0, out.strip()[-1500:]
            args[:2] = ["create"]           # entra nas redes escolhidas em Rede antes de ligar: a aplicação já nasce alcançando tudo
            rc, out = self._run(args, timeout=120)
        lost = [net for net in extra if not self.join_net(net, name)[0]] if rc == 0 else []
        if rc == 0:
            rc, out = self._run(["start", name], timeout=120)
        return rc == 0, (out.strip() + (f"\nnão consegui ligar à rede {', '.join(lost)}" if lost else ""))[-1500:]

    def run_release(self, image, command, env, volumes=None, timeout=900, runtime=None, memory="") -> tuple[bool, Any]:
        """Comando único (ex.: migração de banco) na imagem nova, na mesma rede dos bancos, antes de trocar a produção."""
        rt = runtime or {}
        args = ["run", "--rm", *[x for net in [rt.get("network") or self.network, *(rt.get("extra_networks") or [])] for x in ("--network", net)], "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "--pids-limit", str(rt.get("pids_limit") or 512),
                *(["--memory", memory, "--memory-swap", memory] if memory else [])]
        for vol, path in (volumes or []):
            args += ["-v", f"{vol}:{path}"]
        with env_file(env) as ef:
            args += ["--env-file", ef, "--entrypoint", "sh", image, "-c", command]
            rc, out = self._run(args, timeout=timeout)
        if rc == 137 and memory:
            out += f"\n✘ o comando foi encerrado: passou do limite de {memory} de memória. Aumente a memória da aplicação ou PANEL_RELEASE_MEMORY, no painel"
        return rc == 0, out[-4000:]

    def halt(self, name) -> tuple[bool, Any]:
        rc, out = self._run(["stop", "-t", "30", name], timeout=90)
        return rc == 0, out.strip()[-300:]

    def volume_users(self, volume):
        """Quem está com o volume aberto agora, mesmo pausado ou reiniciando."""
        rc, out = self._run(["ps", "--filter", f"volume={volume}", "--format", "{{.Names}}"], timeout=30)
        if rc:
            raise PanelError(f"não consegui saber quem usa o volume {volume}: {out.strip()[-200:]}", 502)
        return out.split()

    def warming(self, name) -> bool:
        """O container ligou, mas o teste de saúde dele ainda não passou."""
        rc, out = self._run(["inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{end}}", name], timeout=15)
        return rc == 0 and out.strip() == "starting"

    def resume(self, name) -> tuple[bool, Any]:
        rc, out = self._run(["start", name], timeout=60)
        return rc == 0, out.strip()[-300:]

    def restart(self, name) -> tuple[bool, Any]:
        rc, out = self._run(["restart", name], timeout=120)
        return rc == 0, out.strip()[-500:]

    def compose_container(self, workdir, service):
        """Nome do container de um serviço do Compose criado a partir desta pasta; '' se não houver."""
        rc, out = self._run(["ps", "--filter", f"label=com.docker.compose.project.working_dir={workdir}", "--filter", f"label=com.docker.compose.service={service}", "--format", "{{.Names}}"], timeout=15)
        return out.split()[0] if rc == 0 and out.strip() else ""

    def dump_to_file(self, container, args, dest, timeout=3600) -> tuple[bool, str]:
        """Executa o comando no container e grava a saída compactada (gzip) em dest, sem carregar tudo na memória."""
        import gzip
        import shutil
        import tempfile
        with tempfile.TemporaryFile() as errors:      # num arquivo: um programa que fala muito encheria um pipe que ninguém está lendo e travaria a cópia
            p: Any = subprocess.Popen(["docker", "exec", container, *args], stdout=subprocess.PIPE, stderr=errors, env=self._env())
            try:
                with gzip.open(dest, "wb") as f:
                    shutil.copyfileobj(p.stdout, f, 1 << 20)
                p.wait(timeout=timeout)
            except Exception as e:  # noqa: BLE001
                p.kill()
                return False, str(e)
            errors.seek(0)
            return p.returncode == 0, errors.read().decode(errors="ignore")[-800:]

    def restore_from_file(self, container, args, src, timeout=3600) -> tuple[bool, str]:
        import gzip
        import shutil
        p: Any = subprocess.Popen(["docker", "exec", "-i", container, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self._env())
        try:
            with gzip.open(src, "rb") as f:
                shutil.copyfileobj(f, p.stdin, 1 << 20)
            p.stdin.close()
            out = p.stdout.read().decode(errors="ignore")
            p.wait(timeout=timeout)
        except Exception as e:  # noqa: BLE001
            p.kill()
            return False, str(e)
        return p.returncode == 0, out[-800:]

    def cp_from(self, container, path, dest) -> tuple[bool, Any]:
        rc, out = self._run(["cp", f"{container}:{path}", str(dest)], timeout=600)
        return rc == 0, out.strip()[-500:]

    def cp_to(self, container, src, path) -> tuple[bool, Any]:
        rc, out = self._run(["cp", str(src), f"{container}:{path}"], timeout=600)
        return rc == 0, out.strip()[-500:]

    def image_exists(self, image) -> bool:
        rc, _ = self._run(["image", "inspect", image], timeout=15)
        return rc == 0

    def images_present(self, images) -> set[Any]:
        """Quais destas imagens existem aqui, em um pedido só. A que o Docker não disser com todas as letras é perguntada sozinha."""
        images = list(dict.fromkeys(images))
        if not images:
            return set()
        rc, out = self._run(["image", "inspect", "-f", "{{json .RepoTags}}", *images], timeout=15 + len(images) // 10)
        if rc == 0:
            return set(images)
        tags = {t for line in out.splitlines() if line.startswith("[") for t in json.loads(line)}
        gone = set(re.findall(r"No such image: (\S+)", out, re.I))
        return {i for i in images if i in tags or i not in gone and self.image_exists(i)}

    @staticmethod
    def _mount_args(src, dst, readonly=False) -> list[str]:
        """Caminho absoluto = bind mount com --mount (falha se a pasta não existir, em vez de criá-la no disco errado); senão volume nomeado."""
        if str(src).startswith("/"):
            return ["--mount", f"type=bind,source={src},target={dst}" + (",readonly" if readonly else "")]
        return ["-v", f"{src}:{dst}" + (":ro" if readonly else "")]

    def start_db(self, name, image, env, volume, mount_path, host_port, container_port, command=None, extra=()) -> tuple[bool, Any]:
        """`extra`: outras pastas do banco, além da de dados (origem, destino)."""
        self._run(["rm", "-f", name], timeout=60)
        args = ["run", "-d", "--name", name, "--network", self.network, "--restart", "unless-stopped",
                *[a for src, dst in ((volume, mount_path), *extra) for a in self._mount_args(src, dst)], "-p", f"127.0.0.1:{host_port}:{container_port}", "--memory", "1g", *self._log_args()]
        with env_file(env) as ef:
            args += ["--env-file", ef, image, *list(command or [])]
            rc, out = self._run(args, timeout=300)
        return rc == 0, out.strip()[-1500:]

    def start_service(self, name, image, env, ports, mounts, command=None, memory="1g", bind="127.0.0.1") -> tuple[bool, Any]:
        """Serviço do catálogo: várias portas (host, container, proto) e várias pastas (origem absoluta, destino). Sem privilégios extras."""
        self._run(["rm", "-f", name], timeout=60)
        args = ["run", "-d", "--name", name, "--network", self.network, "--restart", "unless-stopped", "--memory", memory, "--pids-limit", "1024", *self._log_args(),
                "--security-opt", "no-new-privileges", "--label", "opsteira.service=" + name]
        for hp, cp, proto in ports:
            args += ["-p", f"{bind}:{hp}:{cp}/{proto}"]
        for src, dst in mounts:
            args += self._mount_args(src, dst)
        with env_file(env) as ef:
            args += ["--env-file", ef, image, *list(command or [])]
            rc, out = self._run(args, timeout=600)
        return rc == 0, out.strip()[-1500:]

    def _helper(self, base, image, cmd, timeout=120):
        """Roda um comando curto (mkdir/rm) dentro de um container, com a pasta-base montada. Assim o painel não precisa de root no servidor."""
        for img, entry in ((image, True), ("alpine:3", True)):
            if not img:
                continue
            rc, out = self._run(["run", "--rm", "--entrypoint", cmd[0], "--mount", f"type=bind,source={base},target=/b", img, *cmd[1:]], timeout=timeout)
            if rc == 0:
                return True, ""
        return False, out.strip()[-400:]

    def create_folder(self, path, uid, gid) -> tuple[bool, Any]:
        """Cria `path` onde o usuário do painel não pode gravar. Com `-v`, o próprio Docker (root) cria a pasta que falta, e o container só enxerga
        ela, nunca a pasta de cima. Se alguém a criou antes e já há algo dentro, ou ela não é do root, o dono não muda."""
        if not self.image_exists("alpine:3.20"):
            rc, out = self._run(["pull", "-q", "alpine:3.20"], timeout=300)
            if rc != 0:
                return False, out.strip()[-400:]
        script = '[ "$(stat -c %u /b)" = 0 ] && [ -z "$(ls -A /b)" ] || exit 0; chown "$1" /b && chmod 755 /b'
        rc, out = self._run(["run", "--rm", "--network", "none", "--cap-drop", "ALL", "--cap-add", "CHOWN", "--cap-add", "FOWNER", "--security-opt", "no-new-privileges",
                             "--user", "0", "--entrypoint", "sh", "-v", f"{path}:/b", "alpine:3.20", "-c", script, "sh", f"{uid}:{gid}"], timeout=120)
        return rc == 0, out.strip()[-400:]

    def ensure_dirs(self, base, rels, image=None):
        rc, user = self._run(["image", "inspect", "--format", "{{.Config.User}}", image], timeout=15) if image else (1, "")
        user = user.strip()
        if rc == 0 and re.fullmatch(r"[A-Za-z0-9_.-]+(:[A-Za-z0-9_.-]+)?", user) and user.split(":")[0] not in ("0", "root"):
            # a imagem não roda como root: as pastas novas precisam ser do usuário dela, senão o serviço não consegue gravar
            script = 'u=$1; shift; for d; do [ -d "$d" ] || { mkdir -p "$d" && chown "$u" "$d"; } || exit 1; done'
            rc, _ = self._run(["run", "--rm", "--user", "0", "--entrypoint", "sh", "--mount", f"type=bind,source={base},target=/b", image, "-c", script, "sh", user, *[f"/b/{r}" for r in rels]], timeout=120)
            if rc == 0:
                return True, ""
        return self._helper(base, image, ["mkdir", "-p", *[f"/b/{r}" for r in rels]])

    def remove_dirs(self, base, rel, image=None):
        if not legacy.is_data_folder(rel):
            return False, "caminho recusado"
        return self._helper(base, image, ["rm", "-rf", f"/b/{rel}"])

    def copy_dir(self, base, dest, rel, image=None):
        """Copia <base>/<rel> para <dest>/<rel> com donos e permissões. Só aparece com o nome final quando a cópia terminou inteira."""
        if not legacy.is_data_folder(rel, "svc-"):
            return False, "caminho recusado"
        script = ('set -e; [ ! -e "/b/$1" ] || { echo "já existe uma pasta $1 no local novo" >&2; exit 9; }; mkdir -p "$(dirname "/b/$1")"; rm -rf "/b/$1.copiando"; '
                  'cp -a "/a/$1" "/b/$1.copiando" || { rm -rf "/b/$1.copiando"; exit 1; }; mv "/b/$1.copiando" "/b/$1"')
        out = ""
        for img in (image, "alpine:3"):
            rc, out = self._run(["run", "--rm", "--user", "0", "--entrypoint", "sh", "--mount", f"type=bind,source={base},target=/a,readonly", "--mount", f"type=bind,source={dest},target=/b", img, "-c", script, "sh", rel],
                                timeout=6 * 3600)
            if rc not in (126, 127):         # estes dois querem dizer que a imagem não tem um shell: tenta com a outra
                break
        return rc == 0, out.strip()[-400:]

    def exec(self, name, args, timeout=600, input_=None) -> tuple[bool, Any]:
        rc, out = self._run(["exec", *(["-i"] if input_ is not None else []), name, *args], timeout=timeout, input_=input_)
        return rc == 0, out

    def terminal_command(self, name) -> tuple[list[Any], dict[str, Any]]:
        """Comando (argv, env) que abre um shell interativo dentro do container; roda sob um pty do painel."""
        script = "if command -v bash >/dev/null 2>&1; then exec bash; else exec sh; fi"
        return ["docker", "exec", "-it", "-e", "TERM=xterm-256color", name, "sh", "-c", script], self._env()

    def stop(self, name) -> None:
        """Pede para o programa encerrar (SIGTERM, até 10 s) antes de remover, para os pedidos em andamento terminarem."""
        self._run(["stop", "-t", "10", name], timeout=60)
        self._run(["rm", "-f", name], timeout=60)

    def status(self, name):
        rc, out = self._run(["inspect", "-f", "{{.State.Status}}", name], timeout=15)
        return out.strip() if rc == 0 else "absent"

    def statuses(self) -> dict[str, Any] | None:
        """{container: situação} de todos os desta máquina, inclusive os parados. None se o Docker não respondeu."""
        rc, out = self._run(["ps", "-a", "--format", "{{.Names}}\t{{.State}}"], timeout=30)
        return dict(line.split("\t", 1) for line in out.splitlines() if "\t" in line) if rc == 0 else None

    def fate(self, name) -> dict[str, Any]:
        """O que o Docker sabe de um container que não fica no ar: situação, código de saída, falta de memória, reinícios e segundos no ar."""
        rc, out = self._run(["inspect", "-f", "{{.State.Status}}|{{.State.ExitCode}}|{{.State.OOMKilled}}|{{.RestartCount}}|{{.State.StartedAt}}", name], timeout=15)
        if rc != 0:
            return {"status": "absent", "exit": 0, "oom": False, "restarts": 0, "up": 0}
        status, code, oom, restarts, since = out.strip().split("|")
        try:
            up = time.time() - calendar.timegm(time.strptime(since[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            up = 0
        return {"status": status, "exit": int(code), "oom": oom == "true", "restarts": int(restarts), "up": max(0, up) if status == "running" else 0}

    def no_avx(self) -> bool:
        """True só quando dá para ter certeza: Docker neste computador, x86, e o processador não oferece AVX."""
        if self.host:
            return False
        try:
            flags = next((x.split() for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("flags")), None)
        except OSError:
            return False
        return flags is not None and "avx" not in flags

    def data_names(self, volume, image):
        """Os nomes na pasta de dados de um banco, ou None se não deu para olhar."""
        rc, out = self._run(["run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "ls", *self._mount_args(volume, "/dados"), image, "-A", "/dados"], timeout=60)
        return out.split("\n")[:-1] if rc == 0 else None

    def logs(self, name, tail=200):
        rc, out = self._run(["logs", "--tail", str(tail), "--timestamps", name], timeout=30)
        return out if rc == 0 else f"(sem logs: {out.strip()})"

    def published_ports(self) -> list[Any]:
        """Portas publicadas por containers: [{name, ip, host_port, container_port}] (docker ps)."""
        rc, out = self._run(["ps", "--format", "{{.Names}}\t{{.Ports}}"], timeout=30)
        res = []
        if rc != 0:
            return res
        for line in out.splitlines():
            name, _, ports = line.partition("\t")
            for m in re.finditer(r"(?:(?P<ip>[0-9.]+|\[[0-9a-f:]+\]|::):)?(?P<hp>\d+)->(?P<cp>\d+)/tcp", ports):
                res.append({"name": name, "ip": (m.group("ip") or "0.0.0.0").strip("[]"), "host_port": int(m.group("hp")), "container_port": int(m.group("cp"))})
        return res

    def list_containers(self) -> list[Any]:
        """Todos os containers da máquina (inclusive parados): [{name,id,image,state,status,ports,labels,created}]."""
        rc, out = self._run(["ps", "-a", "--no-trunc", "--format", "{{json .}}"], timeout=30)
        res = []
        if rc != 0:
            return res
        for line in out.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            res.append({"name": d.get("Names", "").split(",")[0], "id": d.get("ID", "")[:12], "image": d.get("Image", ""), "state": d.get("State", ""),
                        "status": d.get("Status", ""), "ports": d.get("Ports", ""), "created": d.get("CreatedAt", ""),
                        "labels": dict(kv.split("=", 1) for kv in d.get("Labels", "").split(",") if "=" in kv)})
        return res

    def container_action(self, name, action) -> tuple[bool, Any]:
        verbs = {"start": ["start", name], "stop": ["stop", "-t", "20", name], "restart": ["restart", name], "pause": ["pause", name], "unpause": ["unpause", name], "remove": ["rm", "-f", name]}
        rc, out = self._run(verbs[action], timeout=90)
        return rc == 0, out.strip()[-400:]

    def container_update(self, name, memory=None, cpus=None, restart=None) -> tuple[bool, Any]:
        args = ["update"]
        if memory:
            args += ["--memory", memory, "--memory-swap", memory]
        if cpus:
            args += ["--cpus", str(cpus)]
        if restart:
            args += ["--restart", restart]
        rc, out = self._run([*args, name], timeout=30)
        return rc == 0, out.strip()[-400:]

    def container_limits(self, name) -> dict[str, Any]:
        rc, out = self._run(["inspect", "-f", "{{.HostConfig.Memory}}|{{.HostConfig.NanoCpus}}|{{.HostConfig.RestartPolicy.Name}}", name], timeout=15)
        if rc != 0:
            return {"memory_mb": 0, "cpus": 0, "restart": ""}
        m, c, r = (out.strip().split("|") + ["", "", ""])[:3]
        return {"memory_mb": round(int(m or 0) / 1048576), "cpus": round(int(c or 0) / 1e9, 2), "restart": r}

    def _direct_stats(self):
        """Leitura pelo socket do Docker local, ou None quando ele não está ao alcance (outro contexto, sem permissão, Docker antigo)."""
        if self.host:
            return None
        if self._stats is None:
            rc, out = self._run(["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=15)
            path = out.strip().removeprefix("unix://") if rc == 0 and out.startswith("unix://") else ""
            self._stats = ContainerStats(path) if path else False
        try:
            return self._stats.read() if self._stats else None
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            return None

    def stats(self):
        """{container: (CPU em % de um núcleo, memória em MB)} do que está rodando."""
        direct = self._direct_stats()
        if direct is not None:
            return direct
        rc, out = self._run(["stats", "--no-stream", "--format", "{{json .}}"], timeout=30)
        res = {}
        if rc != 0:
            return res
        for line in out.splitlines():
            try:
                d = json.loads(line)
                cpu = float(d["CPUPerc"].strip("%") or 0)
                mem = d["MemUsage"].split("/")[0].strip()
                res[d["Name"]] = (cpu, _to_mb(mem))
            except Exception:  # noqa: BLE001
                continue
        return res


def _to_mb(s: str) -> float:
    s = s.strip()
    for unit, f in (("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("B", 1 / 1048576)):
        if s.endswith(unit):
            try:
                return round(float(s[: -len(unit)]) * f, 1)
            except ValueError:
                return 0.0
    return 0.0
