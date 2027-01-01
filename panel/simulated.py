"""Motor Docker SIMULADO (modo demonstração e testes): cada 'container' é um servidor HTTP real em uma porta, então os health checks são reais."""
import contextlib
import json
import os
import hashlib
import re
import threading
import time
from collections.abc import Iterator
from typing import Any
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import legacy, simulated_db
from .simulated_compose import SimulatedComposeMixin
from .simulated_files import SimulatedFilesMixin
from .simulated_pitr import SimulatedPitrMixin
from .simulated_tests import SimulatedTestsMixin


class SimulatedEngine(SimulatedFilesMixin, SimulatedComposeMixin, SimulatedPitrMixin, SimulatedTestsMixin):
    def __init__(self, name="local", shared=None) -> None:
        self.name = name
        self.images = {}          # imagem -> {"broken","wrong_version","sha"}
        self.containers = {}      # nome -> {"server","image","env","port"}
        self.dbs = {}
        self.docker_ok = True
        self.shared: dict[str, Any] = shared if shared is not None else {"history": [], "servers": {}, "proxy": {"running": False, "caddyfile": "", "reloads": 0}}
        self.history = self.shared["history"]   # (acao, nome/imagem), compartilhado entre os servidores simulados
        self.cstate, self.ext, self.limits = {}, {}, {}   # estado forçado, containers de terceiros, limites
        self.fail_start_names = set()
        self.trials = set()
        self.db_data, self.volumes, self.release_fail = {}, {}, set()   # dados simulados de bancos/volumes; comandos de release que falham           # testes: nomes de container que falham ao iniciar

    def for_server(self, server):
        if not server:
            return self
        if server.get("kind") == "kubernetes":
            from .kube import KubeEngine
            k = self.shared.setdefault("kubectl", FakeKubectl(self))
            self.shared.setdefault("kube_engines", {})
            if server["name"] not in self.shared["kube_engines"]:
                self.shared["kube_engines"][server["name"]] = KubeEngine(server, runner=k)
            return self.shared["kube_engines"][server["name"]]
        key = server["name"]
        if key not in self.shared["servers"]:
            self.shared["servers"][key] = SimulatedEngine(key, self.shared)
        return self.shared["servers"][key]

    def _run(self, args, timeout=0, input_=None, config=None) -> tuple[int, str]:
        self.history.append(("docker", *args))
        return 0, "ok"

    def push_image_to(self, image, dest, config=None):
        if getattr(dest, "kind", "docker") == "kubernetes":
            return dest.receive_image(image, self, config)
        if dest is self:
            return True, "mesmo servidor"
        if image not in self.images:
            return False, "imagem inexistente na origem"
        dest.images[image] = dict(self.images[image])
        self.history.append(("transfer", image, dest.name))
        return True, "ok"

    def ensure_proxy(self, caddyfile, http_port, https_port) -> tuple[bool, str]:
        self.shared["proxy"].update(running=True, path=str(caddyfile), ports=(http_port, https_port))
        self.history.append(("proxy-up",))
        return True, "ok"

    def read_proxy_log(self, path, since, limit) -> tuple[Any, tuple[int, Any]]:
        data = self.shared["proxy"].get("log", b"")
        start = since[1] if since else 0
        return data[start:], (1, start)

    def reload_proxy(self) -> tuple[bool, str]:
        from pathlib import Path
        pr = self.shared["proxy"]
        pr["caddyfile"] = Path(pr["path"]).read_text() if pr.get("path") else ""
        pr["reloads"] += 1
        return True, "ok"

    # --- infraestrutura
    def available(self):
        if self.name in self.shared.setdefault("down", set()):
            return False, "Cannot connect to the Docker daemon (simulado)"
        return self.docker_ok, "fake-1.0"

    def proxy_version(self) -> str:
        return "v2.0.0-fake" if self.docker_ok else ""

    def ensure_tunnel(self, token) -> tuple[bool, str]:
        self.ext["tb-tunel"] = {"image": "cloudflare/cloudflared:latest", "state": "running", "ports": ""}
        return True, "ok"

    def remove_tunnel(self) -> None:
        self.ext.pop("tb-tunel", None)

    def remove_proxy(self) -> None:
        self.shared["proxy"]["running"] = False

    def ensure_network(self) -> None:
        pass

    # --- imagens
    def build(self, image, context, dockerfile, build_args, config=None, cache_ref="", target="") -> tuple[bool, str]:
        from pathlib import Path
        ctx = Path(context)
        if (ctx / "FAIL_BUILD").exists():
            return False, "erro: build quebrado de propósito"
        self.shared["build_seq"] = self.shared.get("build_seq", 0) + 1
        self.images[image] = {"id": "sha256:" + hashlib.sha256(f"{image}#{self.shared['build_seq']}".encode()).hexdigest(), "broken": (ctx / "BREAK").exists(), "wrong_version": (ctx / "WRONGVERSION").exists(), "sha": build_args.get("APP_VERSION"),
                              "broken_on": (ctx / "BREAK_ON_REPLICA").read_text().split() if (ctx / "BREAK_ON_REPLICA").exists() else []}
        self.history.append(("build", image))
        if cache_ref:
            self.history.append(("cache_from", cache_ref))
        return True, f"build ok {image}"

    def trust_host(self, host, user, port) -> str:
        return "SHA256:simulado"

    def scan_ready(self) -> tuple[bool, str]:
        return True, ""

    def scan_image(self, image) -> tuple[bool, str, bool]:
        return True, "sem críticas", True

    # --- cadeia de suprimentos (simulado: os "registries" e as assinaturas são controlados por self.shared)
    def push_as(self, image, ref, config=None) -> tuple[bool, str]:
        if self.shared.get("push_fail") or image not in self.images:
            return False, "denied: requested access to the resource is denied"
        self.shared.setdefault("registry", {})[ref] = dict(self.images[image])
        self.history.append(("push", ref))
        return True, ""

    def push_cache(self, image, cache_ref, config=None) -> tuple[bool, str]:
        if self.shared.get("cache_push_fail"):
            return False, "denied: requested access to the resource is denied"
        self.history.append(("cache_push", cache_ref))
        return True, ""

    def login_registry(self, host, user, password, config) -> tuple[bool, str]:
        self.history.append(("login", host, user, config))
        self.shared.setdefault("login_inputs", []).append((host, user, password))
        cred = self.shared.get("registries", {}).get(host)
        if cred is not None and cred != (user, password):
            return False, "unauthorized: incorrect username or password"
        self.shared.setdefault("logged", {}).setdefault(config, set()).add(host)
        return True, "Login Succeeded"

    def image_available(self, ref, config=None) -> tuple[bool, str]:
        from .devsecops import parse_ref
        if ref in self.images:
            return True, "presente localmente"
        p = parse_ref(ref)
        if ref in self.shared.get("missing_images", set()) or p["name"] in self.shared.get("missing_images", set()):
            return False, "manifest unknown"
        if p["registry"] in self.shared.get("registries", {}) and p["registry"] not in self.shared.get("logged", {}).get(config, set()):
            return False, "unauthorized: authentication required"
        return True, "encontrada no registry"

    def pull(self, ref, config=None):
        from .devsecops import parse_ref
        self.shared.setdefault("pull_attempts", []).append(ref)
        flaky = self.shared.get("flaky_pulls", {})
        if flaky.get(ref, 0) > 0:
            flaky[ref] -= 1
            return False, "Error response from daemon: Get \"https://registry-1.docker.io/v2/\": net/http: TLS handshake timeout"
        if parse_ref(ref)["registry"] == "docker.io" and self.shared.get("hub_rate_limited") \
                and not ("docker.io" in self.shared.get("logged", {}).get(config, set()) and self.shared.get("hub_login_lifts_limit")):
            return False, ("toomanyrequests: You have reached your unauthenticated pull rate limit. "
                           "Sign in for a higher limit: https://www.docker.com/increase-rate-limit")
        ok, why = self.image_available(ref, config)
        if ok and ref not in self.images:
            self.images[ref] = {"id": "sha256:" + hashlib.sha256(ref.encode()).hexdigest(), "broken": False, "wrong_version": False, "sha": None, "broken_on": []}
            self.history.append(("pull", ref))
        return ok, why

    def tag(self, src, dst) -> bool:
        found = self.images.get(src) or next((m for m in self.images.values() if m.get("id") == src), None)
        if not found:
            return False
        self.images[dst] = dict(found)
        self.history.append(("tag", src, dst))
        return True

    def image_fingerprint(self, image) -> dict[str, Any] | None:
        m = self.images.get(image)
        return {"layers": [m.get("content") or m.get("id")]} if m else None

    def host_usage(self, server, root="/"):
        """Uma máquina de mentira, com medidas que mudam pouco."""
        n = len(self.containers)
        return self.shared.get("host_usage", {}).get(server["name"], {"cpu": 12.0 + n, "load1": 0.4, "uptime": 1_036_800, "cores": 4, "mem_total_mb": 7963.0, "mem_used_mb": 2100.0 + 180 * n, "disk_total_gb": 78.6, "disk_used_gb": 31.2})

    def hash_password(self, password) -> str:
        return "$2a$14$" + hashlib.sha256(password.encode()).hexdigest()[:53]

    def container_image(self, name):
        return (self.dbs.get(name) or self.containers.get(name) or {}).get("image_id") or self.image_id((self.dbs.get(name) or {}).get("image", "")) \
            or ("sha256:" + hashlib.sha256(self.dbs[name]["image"].encode()).hexdigest() if name in self.dbs else "")

    def container_digests(self, name):
        return {self.container_image(name)} - {""}

    def remote_digest(self, ref):
        """`shared["registry_now"]`: o conteúdo novo de uma imagem no registry simulado."""
        return self.shared.get("registry_now", {}).get(ref) or "sha256:" + hashlib.sha256(ref.encode()).hexdigest()

    def image_id(self, image):
        m = self.images.get(image)
        return m.get("id") if m else None

    def sbom_image(self, image) -> tuple[None, str]:
        return None, ""

    def cosign_verify(self, image, pubkey_path, config=None) -> tuple[bool, str, bool]:
        if not self.shared.get("cosign"):
            return False, "cosign não instalado", False
        ok = image in self.shared.get("cosign_signed", set())
        return ok, "assinatura válida" if ok else "no matching signatures", True

    def inspect_runtimes(self, names) -> dict[Any, Any]:
        return {n: info for n in names if (info := self.inspect_runtime(n))}

    def inspect_runtime(self, name) -> dict[str, Any] | None:
        c = self.containers.get(name) or self.dbs.get(name)
        if not c:
            return None
        rt = c.get("runtime") or {}
        base = {"image_id": (self.images.get(c.get("image")) or {}).get("id", ""), "image": c.get("image", ""), "privileged": False, "cap_add": ["NET_BIND_SERVICE"], "read_only": bool(rt.get("read_only")),
                "network_mode": rt.get("network") or "opsteira", "networks": sorted(self.container_networks(name) or ()), "pid_mode": "", "ipc_mode": "", "mounts": [], "devices": 0, "security_opt": ["no-new-privileges"], "user": rt.get("user", ""),
                "restart_count": 0, "oom_killed": False, "running": self.cstate.get(name, "running") == "running"}
        base.update(self.shared.get("drift", {}).get(name, {}))
        return base

    def daemon_info(self):
        return self.shared.get("daemon_info", {"SecurityOptions": ["name=seccomp,profile=builtin", "name=cgroupns"], "LiveRestoreEnabled": True, "LoggingDriver": "json-file", "ServerVersion": "29.0.0"})

    def ensure_net(self, name) -> tuple[bool, str]:
        self.shared.setdefault("networks", {}).setdefault(name, set())
        self.history.append(("net", name))
        return True, ""

    def _known_nets(self) -> set[Any]:
        used = set().union(*(self._nets().get((self.name, n), set()) for n in [*self.containers, *self.dbs, *self.ext])) if self.name else set()
        return {"opsteira", "bridge", *used, *self.shared.setdefault("networks", {})}

    def list_networks(self) -> list[dict[str, Any]]:
        meta = self.shared.setdefault("net_meta", {})
        return [{"name": n, "driver": "bridge", "internal": False, "subnets": [f"172.{17 + i}.0.0/16"], "project": "", "custom": False, **meta.get(n, {})} for i, n in enumerate(sorted(self._known_nets()))]

    def create_network(self, name, internal=False, subnet="") -> tuple[bool, str]:
        if self.shared.get("no_pools") and not subnet:
            return False, "Error response from daemon: all predefined address pools have been fully subnetted"
        self.shared.setdefault("networks", {})[name] = set()
        self.shared.setdefault("net_meta", {})[name] = {"internal": internal, "custom": True, **({"subnets": [subnet]} if subnet else {})}
        self.history.append(("net-create", name))
        return True, ""

    def network_members(self) -> list[Any]:
        res = []
        for i, c in enumerate(self.list_containers()):
            box = self.containers.get(c["name"]) or self.dbs.get(c["name"]) or self.ext.get(c["name"], {})
            ports = [{"ip": box.get("bind", "127.0.0.1"), "host_port": h, "container_port": t, "proto": p} for h, t, p in box.get("ports") or [] if h] if isinstance(box.get("ports"), list) else []
            if not ports and isinstance(box.get("port"), int) and box["port"]:
                ports = [{"ip": box.get("bind", "127.0.0.1"), "host_port": box["port"], "container_port": box.get("cport", 0), "proto": "tcp"}]
            for m in re.finditer(r"([0-9.]+):(\d+)->(\d+)/(\w+)", box["ports"]) if isinstance(box.get("ports"), str) else ():
                ports.append({"ip": m[1], "host_port": int(m[2]), "container_port": int(m[3]), "proto": m[4]})
            nets = {n: {"ip": f"172.20.0.{i + 2}", "aliases": []} for n in sorted(self.container_networks(c["name"]) or ())}
            res.append({"name": c["name"], "state": c["state"], "running": c["state"] in ("running", "paused"), "image": c["image"], "env": [f"{k}={v}" for k, v in (box.get("env") or {}).items()],
                        "project": box.get("project", ""), "service": box.get("service_name", ""), "mode": box.get("mode", "bridge"), "networks": nets, "ports": ports})
        return res

    def _nets(self):
        return self.shared.setdefault("attached", {})

    def container_networks(self, container) -> set[Any] | None:
        if container in self.ext:
            return set(self._nets().setdefault((self.name, container), {"bridge"}))
        known = container in self.containers or container in self.dbs or (container == "tb-proxy" and self.shared["proxy"]["running"])
        return set(self._nets().setdefault((self.name, container), {"opsteira"})) if known else None

    def disconnect_net(self, net, container) -> tuple[bool, str]:
        if (net, container) in self.shared.get("fail_disconnect", ()):
            return False, "falha simulada"
        self._nets().setdefault((self.name, container), {"opsteira"}).discard(net)
        self.history.append(("net-disconnect", net, container))
        return True, ""

    def remove_net(self, name) -> tuple[bool, str]:
        self.shared.setdefault("networks", {}).pop(name, None)
        self._nets().get((self.name, "tb-proxy"), set()).discard(name)
        return True, ""

    def connect_net(self, net, container, aliases=()) -> tuple[bool, str]:
        if (net, container) in self.shared.get("fail_connect", ()):
            return False, "falha simulada"
        self._nets().setdefault((self.name, container), {"opsteira"}).add(net)
        self.shared.setdefault("networks", {}).setdefault(net, set()).add(container)
        self.history.append(("net-connect", net, container))
        return True, ""

    join_net = connect_net

    def pull_progress(self, ref, on_update=lambda snap: None, stop=lambda: False, attempts=3, config=None, idle=600):
        """Baixa de mentira em fatias; `pull_delay` (segundos por fatia) deixa a demonstração e os testes verem o andamento."""
        delay, total = self.shared.get("pull_delay", 0), 420_000_000
        for i in range(21):
            if stop():
                return False, "cancelado"
            on_update({"fraction": i / 20, "phase": "extract" if i > 17 else "download", "bytes": total * min(i, 17) // 17, "total": total, "total_known": True, "layers": 9, "layers_done": i * 9 // 20})
            time.sleep(delay)
        return self.pull(ref)

    def copy_dir(self, base, dest, rel, image=None) -> tuple[bool, str]:
        import shutil
        if self.shared.get("fail_copy"):
            return False, "No space left on device"
        shutil.copytree(os.path.join(base, rel), os.path.join(dest, rel))
        self.history.append(("copy_dir", base, dest, rel))
        return True, ""

    def images_present(self, images) -> set[Any]:
        return {i for i in images if self.image_exists(i)}

    def image_exists(self, image) -> bool:
        return image in self.images

    def remove_image(self, image) -> None:
        self.images.pop(image, None)

    # --- containers
    def start(self, name, image, env, host_port, container_port, labels=None, memory="512m", cpus="1", hardened=True, bind="127.0.0.1", volumes=None, command=None, k8s=None, runtime=None) -> tuple[bool, str]:
        if name in self.fail_start_names:
            return False, f"falha simulada ao iniciar {name}"
        self.stop(name)
        self._nets()[(self.name, name)] = {(runtime or {}).get("network") or "opsteira", *((runtime or {}).get("extra_networks") or [])}
        self._create_volumes(volumes or [])
        meta = self.images.get(image)
        if meta is None:
            return False, f"imagem inexistente: {image}"
        # BREAK_ON_REPLICA: lista de nomes de container que nascem quebrados (simula falha em uma réplica)
        meta = dict(meta, broken=meta["broken"] or name in meta.get("broken_on", []))
        if not container_port:      # worker: sem porta; "quebrado" = encerra logo ao iniciar
            if meta["broken"]:
                self.history.append(("start", name, image, self.name)); self.containers.pop(name, None)
                return True, "ok"
            self.containers[name] = {"server": None, "image": image, "env": dict(env), "port": 0, "volumes": list(volumes or []), "bind": bind, "cport": 0, "command": command, "runtime": dict(runtime or {})}
            self.history.append(("start", name, image, self.name))
            return True, "ok"
        handler = self._handler(meta, env)
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", host_port), handler)
        except OSError as e:
            return False, f"porta indisponível: {e}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.containers[name] = {"server": srv, "image": image, "env": dict(env), "port": host_port, "volumes": list(volumes or []), "bind": bind, "cport": container_port, "runtime": dict(runtime or {})}
        self.history.append(("start", name, image, self.name))
        return True, "ok"

    def _handler(self, meta, env):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None: pass

            def do_GET(self) -> None:
                if self.path.startswith("/health"):
                    code, body = (503, {"status": "broken"}) if meta["broken"] else (200, {"status": "ok"})
                elif self.path.startswith("/version"):
                    v = "zzz" if meta["wrong_version"] else env.get("APP_VERSION", meta["sha"])
                    code, body = 200, {"version": v}
                else:
                    code, body = 404, {}
                data = json.dumps(body).encode()
                self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        return H

    def start_db(self, name, image, env, volume, mount_path, host_port, container_port, command=None, extra=()) -> tuple[bool, str]:
        for src, _ in ((volume, mount_path), *extra):
            if str(src).startswith("/") and not os.path.isdir(src):
                return False, f"invalid mount config for type \"bind\": bind source path does not exist: {src}"      # como o Docker real com --mount
        if self.shared.get("refuse_command") and command and self.shared["refuse_command"] in command:
            return False, "o PostgreSQL recusou a opção"
        self._create_volumes([(volume, mount_path), *extra])
        self.limits.pop(name, None)
        self.cstate.pop(name, None)
        self._nets()[(self.name, name)] = {"opsteira"}
        self.dbs[name] = {"image": image, "env": env, "cmd": command, "port": host_port, "cport": container_port, "bind": "127.0.0.1", "volume": volume, "mount": mount_path, "extra": list(extra)}
        return True, "ok"

    def start_service(self, name, image, env, ports, mounts, command=None, memory="1g", bind="127.0.0.1") -> tuple[bool, str]:
        for src, _ in mounts:
            if str(src).startswith("/") and not os.path.isdir(src):
                return False, f"invalid mount config for type \"bind\": bind source path does not exist: {src}"
        self._create_volumes(mounts)
        self._nets()[(self.name, name)] = {"opsteira"}
        self.cstate.pop(name, None)           # container novo nasce ligado, mesmo que o anterior estivesse parado
        p0 = ports[0] if ports else (0, 0, "tcp")
        self.dbs[name] = {"image": image, "env": env, "cmd": command, "port": p0[0], "cport": p0[1], "bind": bind, "ports": list(ports), "mounts": list(mounts), "service": True}
        self.history.append(("service", name, image))
        return True, "ok"

    def create_folder(self, path, uid, gid) -> tuple[bool, str]:
        self.history.append(("create_folder", path))
        if self.shared.get("fail_ensure_dirs"):
            return False, "permission denied"
        os.makedirs(path, exist_ok=True)
        return True, ""

    def ensure_dirs(self, base, rels, image=None) -> tuple[bool, str]:
        self.history.append(("ensure_dirs", base, tuple(rels)))
        if self.shared.get("fail_ensure_dirs"):
            return False, "permission denied"
        for r in rels:
            os.makedirs(os.path.join(base, r), exist_ok=True)
        return True, ""

    def remove_dirs(self, base, rel, image=None) -> tuple[bool, str]:
        import shutil
        if not legacy.is_data_folder(rel):
            return False, "caminho recusado"
        self.history.append(("remove_dirs", base, rel))
        shutil.rmtree(os.path.join(base, rel), ignore_errors=True)
        return True, ""

    def run_release(self, image, command, env, volumes=None, timeout=900, runtime=None, memory="") -> tuple[bool, str]:
        self.shared["release_memory"] = memory
        self.history.append(("release", image, command))
        self.shared["release_network"] = (runtime or {}).get("network") or "opsteira"
        if "exit 1" in command or command in self.release_fail:
            return False, f"$ {command}\nmigração falhou"
        return True, f"$ {command}\nmigração aplicada (DATABASE_URL={'definida' if 'DATABASE_URL' in env else 'ausente'})"

    def halt(self, name) -> tuple[bool, str]:
        self.history.append(("halt", name))
        self.cstate[name] = "exited"
        return True, "ok"

    def volume_users(self, volume) -> list[Any]:
        mine = [n for n, c in self.containers.items() if any(v == volume for v, _ in c.get("volumes") or [])]
        return mine + [s["container"] for p in self._compose_state().values() for s in p.values() if volume in s.get("volumes", ()) and s["state"] == "running"]

    def warming(self, name) -> bool:
        return False

    def resume(self, name) -> tuple[bool, str]:
        self.history.append(("resume", name))
        self.cstate.pop(name, None)
        return True, "ok"

    def restart(self, name) -> tuple[bool, str]:
        self.history.append(("restart", name))
        return True, "ok"

    def compose_container(self, workdir, service) -> str:
        return ""

    def bridge_address(self) -> str:
        return "127.0.0.1"

    def compose_refresh(self, workdir, file, services, env) -> tuple[bool, str]:
        return False, "na demonstração o Docker é simulado, e o Grafana de verdade não tem onde rodar"

    def compose_here(self, workdir) -> dict[Any, Any]:
        return {}

    def dump_to_file(self, container, args, dest, timeout=3600) -> tuple[bool, str]:
        import gzip
        with gzip.open(dest, "wb") as f:
            f.write(f"-- dump {container} {' '.join(args[:1])}\n{self.db_data.get(container, '')}".encode())
        self.history.append(("dump", container))
        return True, ""

    def restore_from_file(self, container, args, src, timeout=3600) -> tuple[bool, str]:
        import gzip
        self.db_data[container] = gzip.open(src, "rb").read().decode().split("\n", 1)[1]
        self.history.append(("restore", container))
        return True, ""

    def cp_from(self, container, path, dest) -> tuple[bool, str]:
        from pathlib import Path
        Path(dest).write_text(self.db_data.get(container, ""))
        return True, ""

    def cp_to(self, container, src, path) -> tuple[bool, str]:
        from pathlib import Path
        self.db_data[container] = Path(src).read_text()
        return True, ""

    def backup_volume(self, volume, dest_dir, filename) -> tuple[bool, str]:
        from pathlib import Path
        import gzip
        with gzip.open(Path(dest_dir) / filename, "wb") as f:
            f.write(self.volumes.get(volume, "").encode())
        self.history.append(("vol-backup", volume))
        return True, ""

    # as pastas dos serviços existem de verdade (ensure_dirs), então a cópia também é de verdade
    def folder_sizes(self, mounts, timeout=120) -> dict[Any, Any]:
        from pathlib import Path
        return {dst: self.shared.get("folder_size") or sum(f.stat().st_size for f in Path(src).rglob("*") if f.is_file()) for src, dst in mounts}

    def backup_folders(self, container, mounts, path) -> tuple[bool, str]:
        import io
        import json
        import tarfile
        from .enginecopies import LIST, inside
        names = json.dumps([dst for _, dst in mounts]).encode()
        with tarfile.open(path, "w:gz") as tar:
            info = tarfile.TarInfo(LIST)
            info.size = len(names)
            tar.addfile(info, io.BytesIO(names))
            for src, dst in mounts:
                tar.add(src, inside(dst))
        self.history.append(("folders-backup", container))
        return True, ""

    def restore_folders(self, mounts, path) -> tuple[bool, str]:
        import shutil
        import tarfile
        from pathlib import Path
        from .enginecopies import inside
        with tarfile.open(path) as tar:
            for src, dst in mounts:
                for old in Path(src).iterdir():
                    shutil.rmtree(old) if old.is_dir() else old.unlink()
                folder = inside(dst) + "/"
                for m in tar.getmembers():
                    if m.name.startswith(folder):
                        m.name = m.name[len(folder):]
                        tar.extract(m, src)
        self.history.append(("folders-restore", len(mounts)))
        return True, ""

    def start_trial(self, name, image, env, command=None) -> tuple[bool, str]:
        if self.shared.get("fail_trial"):
            return False, "no space left on device"
        self.trials.add(name)
        self.history.append(("trial", name, image))
        return True, "ok"

    def drop_trial(self, name="") -> None:
        self.trials.discard(name)
        self.db_data.pop(name, None)

    def _create_volumes(self, mounts) -> None:
        """Como o Docker: o volume nomeado que ainda não existe nasce vazio."""
        for src, _ in mounts:
            if not str(src).startswith("/"):
                self.volumes.setdefault(src, "")

    def volumes_with(self, prefix) -> list[Any]:
        return [v for v in self.volumes if v.startswith(prefix)]

    def remove_volume(self, volume) -> None:
        self.volumes.pop(volume, None)
        self.history.append(("vol-remove", volume))

    def restore_volume(self, volume, src_dir, filename) -> tuple[bool, str]:
        from pathlib import Path
        import gzip
        self.volumes[volume] = gzip.open(Path(src_dir) / filename, "rb").read().decode()
        self.history.append(("vol-restore", volume))
        return True, ""

    def exec(self, name, args, timeout=600, input_=None):
        if args[:2] == ["redis-cli", "SAVE"]:
            return True, "OK"
        known = simulated_db.answer(args, input_)
        if known:
            return known
        return True, f"-- dump de {name} ({args[0]})\nCREATE TABLE t();\n"

    def terminal_command(self, name) -> tuple[list[Any], None]:
        """Shell FALSO para demonstração/testes: nunca executa o que o usuário digita."""
        import sys
        code = ("import sys\n"
                "print('terminal simulado de ' + sys.argv[1]); sys.stdout.write('$ '); sys.stdout.flush()\n"
                "for line in sys.stdin:\n"
                "    line = line.strip()\n"
                "    if line == 'exit': break\n"
                "    print('simulado: recebi ' + repr(line)); sys.stdout.write('$ '); sys.stdout.flush()\n")
        return [sys.executable, "-I", "-c", code, name], None

    def stop(self, name) -> None:
        c = self.containers.pop(name, None)
        self.cstate.pop(name, None)
        self.shared.get("logs", {}).pop(name, None)        # como no Docker: o log vai embora com o container
        if c:
            if c["server"]:
                c["server"].shutdown(); c["server"].server_close()
            self.history.append(("stop", name))
        self.dbs.pop(name, None)

    def status(self, name):
        if name == "tb-tunel":
            return self.ext.get(name, {}).get("state", "absent")
        if name == "tb-proxy":
            return "running" if self.shared["proxy"]["running"] else "missing"
        return self.cstate.get(name, "running") if name in self.containers or name in self.dbs else "absent"

    def statuses(self) -> dict[Any, Any]:
        return {n: self.status(n) for n in (*self.containers, *self.dbs)}

    def fate(self, name) -> dict[str, Any]:
        """`shared["fate"]`: o que um teste quer que o container conte."""
        status = self.status(name)
        return {"status": status, "exit": 0, "oom": False, "restarts": 0, "up": 3600 if status == "running" else 0, **self.shared.get("fate", {}).get(name, {})}

    def no_avx(self) -> bool:
        return bool(self.shared.get("no_avx"))

    def data_names(self, volume, image):
        return self.shared.get("data_names", {}).get(volume, [])

    def logs(self, name, tail=200) -> str:
        rows = self.shared.get("logs", {}).get(name, [])
        return "\n".join(self._log_rows(rows[-tail:])) or f"logs de {name}"

    def write_log(self, name, text, at=None) -> None:
        """Escreve uma linha no log do container simulado."""
        self.shared.setdefault("logs", {}).setdefault(name, []).append((at or time.time(), text))

    @staticmethod
    def _log_rows(rows) -> list[str]:
        return [f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(at))}.{int(at % 1 * 1e9):09d}Z {text}" for at, text in rows]

    @contextlib.contextmanager
    def log_lines(self, name, since=None, until=None, tail=None, seconds=15) -> Iterator[tuple[Any, dict[str, Any]]]:
        rows = [r for r in sorted(self.shared.get("logs", {}).get(name, [])) if (not since or r[0] >= since) and (not until or r[0] <= until)]
        yield iter(self._log_rows(rows[-tail:] if tail else rows)), {"cut": False, "error": "" if self.status(name) != "absent" or self._compose_owns(name) else f"Error: No such container: {name}"}

    def published_ports(self) -> list[Any]:
        res = [{"name": n, "ip": c["bind"], "host_port": c["port"], "container_port": c["cport"]} for n, c in self.containers.items() if c["port"]]
        res += [{"name": n, "ip": d["bind"], "host_port": d["port"], "container_port": d["cport"]} for n, d in self.dbs.items() if d.get("port")]
        return res

    def stats(self) -> dict[Any, Any]:
        return {n: (1.5, 42.0) for n in self.containers}

    # --- gerenciador de containers da máquina
    def list_containers(self) -> list[Any]:
        res = []
        for n, c in list(self.containers.items()) + list(self.dbs.items()):
            st = self.cstate.get(n, "running")
            res.append({"name": n, "id": f"{abs(hash(n)) % 10**12:012d}", "image": c.get("image", "?"), "state": st, "status": "Up 5 minutes" if st == "running" else st,
                        "ports": f"{c.get('bind', '127.0.0.1')}:{c.get('port')}->{c.get('cport', c.get('port'))}/tcp" if c.get("port") else "", "created": "2026-12-13 10:00:00", "labels": {}})
        for n, c in self.ext.items():
            res.append({"name": n, "id": f"{abs(hash(n)) % 10**12:012d}", "image": c["image"], "state": c["state"], "status": "Up 2 hours" if c["state"] == "running" else c["state"], "ports": c.get("ports", ""), "created": "2026-12-12 09:00:00", "labels": {}})
        return res

    def container_action(self, name, action):
        known = {c["name"] for c in self.list_containers()}
        if name not in known:
            return False, f"Error: No such container: {name}"
        new = {"start": "running", "restart": "running", "unpause": "running", "stop": "exited", "pause": "paused"}.get(action)
        if action == "remove":
            self.ext.pop(name, None)
            self.cstate.pop(name, None)
            self.containers.pop(name, None)
            self.dbs.pop(name, None)
        elif name in self.ext:
            self.ext[name]["state"] = new
        else:
            self.cstate[name] = new
        self.history.append((action, name))
        return True, name

    def container_update(self, name, memory=None, cpus=None, restart=None) -> tuple[bool, Any]:
        self.limits[name] = {"memory_mb": int(memory.rstrip("m")) if memory else self.limits.get(name, {}).get("memory_mb", 0), "cpus": float(cpus) if cpus else self.limits.get(name, {}).get("cpus", 0),
                             "restart": restart or self.limits.get(name, {}).get("restart", "no")}
        return True, name

    def container_limits(self, name):
        return self.limits.get(name, {"memory_mb": 0, "cpus": 0, "restart": "no"})

    def shutdown(self) -> None:
        for n in list(self.containers):
            self.stop(n)
        if self.name == "local":
            for e in list(self.shared["servers"].values()):
                e.shutdown()


class SimulatedTofu:
    """OpenTofu falso para o modo demonstração: não cria nada de verdade, só permite conhecer o fluxo plan → apply."""
    PLAN = {"resource_changes": [{"address": "aws_vpc.main", "type": "aws_vpc", "change": {"actions": ["create"]}},
                                 {"address": "aws_subnet.public[0]", "type": "aws_subnet", "change": {"actions": ["create"]}},
                                 {"address": "aws_security_group.panel", "type": "aws_security_group", "change": {"actions": ["create"]}},
                                 {"address": "aws_instance.control", "type": "aws_instance", "change": {"actions": ["create"]}},
                                 {"address": "aws_instance.worker[0]", "type": "aws_instance", "change": {"actions": ["create"]}},
                                 {"address": "aws_s3_bucket.backups", "type": "aws_s3_bucket", "change": {"actions": ["create"]}}]}

    def __call__(self, cmd, cwd, env, timeout, on_line) -> int:
        import json as _j
        from pathlib import Path as _P
        args = [a for a in cmd[2:]] if len(cmd) > 2 and cmd[1].startswith("-chdir") else cmd[1:]
        verb = args[0] if args else "version"
        if verb == "version":
            on_line("OpenTofu v1.8.0 (SIMULADO — modo demonstração)")
        elif verb == "init":
            _P(env["TF_DATA_DIR"]).mkdir(parents=True, exist_ok=True)
            on_line("Initializing the backend...\nInitializing provider plugins...\n(simulado) OpenTofu has been successfully initialized!")
        elif verb == "validate":
            on_line("Success! The configuration is valid. (simulado)")
        elif verb == "plan":
            out = [a for a in args if a.startswith("-out=")][0][5:]
            _P(out).write_text("simulated-plan-" + ("destroy" if "-destroy" in args else "apply"))
            on_line("Plan: 6 to add, 0 to change, 0 to destroy. (simulado)")
            return 2
        elif verb == "show":
            plan = _j.loads(_j.dumps(self.PLAN))
            if any("destroy" in _P(a).read_text() for a in args if a.endswith(".tfplan")):
                for r in plan["resource_changes"]:
                    r["change"]["actions"] = ["delete"]
            on_line(_j.dumps(plan))
        elif verb == "apply":
            st = [a for a in args if a.startswith("-state=")][0][7:]
            destroy = "destroy" in _P(args[-1]).read_text()
            _P(st).write_text("" if destroy else '{"version":4,"resources":[{"type":"aws_vpc"}],"note":"' + "simulado " * 40 + '"}')
            on_line("Apply complete! (simulado — nada foi criado de verdade)")
        elif verb == "output":
            on_line(_j.dumps({"worker_public_ips": {"value": ["203.0.113.11"], "type": ["list", "string"]}, "control_public_ip": {"value": "203.0.113.10", "type": "string"}, "alb_dns_name": {"value": "opsteira-apps.simulado.example", "type": "string"}}))
        elif verb == "state":
            on_line("aws_vpc.main\naws_instance.control\naws_instance.worker[0]")
        return 0


class FakeKubectl:
    """kubectl SIMULADO (demo e testes): guarda os manifestos aplicados e responde como um cluster saudável.
    A saúde da versão vem do cadastro de imagens do motor simulado (broken / wrong_version / sha), como no Docker simulado."""

    def __init__(self, sim) -> None:
        self.sim = sim
        self.deploys, self.secrets, self.services, self.ingresses, self.pvcs, self.pdbs, self.jobs = {}, {}, {}, {}, {}, {}, {}
        self.namespaces, self.calls, self.history = set(), [], {}
        self.can_i = True
        self.fail_rollout = False

    def _meta(self, image):
        for k, v in self.sim.images.items():
            if image == k or image.endswith("/" + k):
                return v
        return {"broken": False, "wrong_version": False, "sha": "0000000"}

    def __call__(self, argv, input_) -> tuple[int, str]:
        a = list(argv[1:])
        ns = "opsteira"
        for flag in ("--context", "-n"):
            if flag in a:
                i = a.index(flag)
                if flag == "-n":
                    ns = a[i + 1]
                del a[i:i + 2]
        self.calls.append((a, ns))
        verb = a[0] if a else ""
        if verb == "auth":
            return (0, "yes") if self.can_i else (1, "no - sem permissão")
        if verb == "apply":
            doc = json.loads(input_)
            for it in (doc["items"] if doc.get("kind") == "List" else [doc]):
                self._apply(it)
            return 0, "configured"
        if verb == "rollout":
            kind, name = a[1], a[2].split("/")[-1]
            d = self.deploys.get(name)
            if not d:
                return 1, f'Error from server (NotFound): deployments.apps "{name}" not found'
            if kind == "status":
                return (1, f'error: deployment "{name}" exceeded its progress deadline') if (self._meta(d["image"])["broken"] or self.fail_rollout) else (0, f'deployment "{name}" successfully rolled out')
            if kind == "restart":
                d["restarts"] += 1
                return 0, "restarted"
            if kind == "undo":
                if len(self.history.get(name, [])) < 2:
                    return 1, "error: no rollout history"
                self.history[name].pop()
                d["image"] = self.history[name][-1]
                return 0, "rolled back"
        if verb == "scale":
            name = a[1].split("/")[-1]
            n = int(a[2].split("=")[1])
            if name not in self.deploys:
                return 1, "NotFound"
            self.deploys[name]["replicas"] = n
            return 0, "scaled"
        if verb == "delete":
            if "-l" in a:
                sel = a[a.index("-l") + 1].split("=", 1)[1]
                for store in (self.deploys, self.services, self.ingresses, self.pdbs):
                    store.pop(sel, None)
                self.secrets.pop(sel + "-env", None)
                self.jobs.pop(sel, None)
                self.secrets.pop(sel, None)
            return 0, "deleted"
        if verb == "get" and a[1] == "--raw":
            m = re.match(r"/api/v1/namespaces/[^/]+/services/([^:]+):(\d+)/proxy(/.*)", a[2])
            name, path = m.group(1), m.group(3)      # type: ignore[union-attr]
            d = self.deploys.get(name)
            if not d or d["replicas"] == 0 or self._meta(d["image"])["broken"]:
                return 1, "Error from server (ServiceUnavailable): no endpoints available"
            if path.startswith("/health"):
                return 0, '{"status":"ok"}'
            meta = self._meta(d["image"])
            return 0, json.dumps({"version": "zzz" if meta["wrong_version"] else meta["sha"]})
        if verb == "get" and a[1] in ("deployment", "deployments"):
            if a[1] == "deployment":
                d = self.deploys.get(a[2])
                return (0, json.dumps(self._view(a[2], d))) if d else (1, f'Error from server (NotFound): deployments.apps "{a[2]}" not found')
            return 0, json.dumps({"items": [self._view(n, d) for n, d in self.deploys.items()]})
        if verb == "logs":
            return 0, "[pod/app-1] servidor iniciado\n[pod/app-1] GET /health 200"
        if verb == "top":
            return 0, "\n".join(f"{n}-5d8f7c9b6d-abcde 12m 34Mi" for n in self.deploys)
        if verb == "wait":
            return 0, "condition met"
        return 0, ""

    def _apply(self, it) -> None:
        k, name = it["kind"], it["metadata"]["name"]
        if k == "Namespace":
            self.namespaces.add(name)
        elif k == "Secret":
            self.secrets[name] = dict(it.get("stringData", {}))
        elif k == "Deployment":
            c = it["spec"]["template"]["spec"]["containers"][0]
            self.deploys[name] = {"image": c["image"], "replicas": it["spec"]["replicas"], "manifest": it, "restarts": 0, "env_hash": it["spec"]["template"]["metadata"]["annotations"]["opsteira/env-hash"]}
            self.history.setdefault(name, []).append(c["image"])
        elif k == "Service":
            self.services[name] = it
        elif k == "Ingress":
            self.ingresses[name] = it
        elif k == "PersistentVolumeClaim":
            self.pvcs[name] = it
        elif k == "PodDisruptionBudget":
            self.pdbs[name] = it
        elif k == "Job":
            self.jobs[name] = it

    def _view(self, name, d) -> dict[str, Any]:
        m = d["manifest"]
        want = d["replicas"]
        ok = not self._meta(d["image"])["broken"]
        return {"metadata": {"name": name, "uid": "abcdef123456789", "labels": m["metadata"]["labels"], "annotations": m["metadata"]["annotations"], "creationTimestamp": "2026-12-13T12:00:00Z"},
                "spec": {"replicas": want, "template": m["spec"]["template"]}, "status": {"availableReplicas": want if ok else 0}}
