"""Motor Docker SIMULADO (modo demonstração e testes): cada 'container' é um servidor HTTP real em uma porta, então os health checks são reais."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class SimulatedEngine:
    def __init__(self, name="local", shared=None):
        self.name = name
        self.images = {}          # imagem -> {"broken","wrong_version","sha"}
        self.containers = {}      # nome -> {"server","image","env","port"}
        self.dbs = {}
        self.docker_ok = True
        self.shared = shared if shared is not None else {"history": [], "servers": {}, "proxy": {"running": False, "caddyfile": "", "reloads": 0}}
        self.history = self.shared["history"]   # (acao, nome/imagem), compartilhado entre os servidores simulados
        self.cstate, self.ext, self.limits = {}, {}, {}   # estado forçado, containers de terceiros, limites
        self.fail_start_names = set()
        self.db_data, self.volumes, self.release_fail = {}, {}, set()   # dados simulados de bancos/volumes; comandos de release que falham           # testes: nomes de container que falham ao iniciar

    def for_server(self, server):
        if not server:
            return self
        key = server["name"]
        if key not in self.shared["servers"]:
            self.shared["servers"][key] = SimulatedEngine(key, self.shared)
        return self.shared["servers"][key]

    def push_image_to(self, image, dest):
        if dest is self:
            return True, "mesmo servidor"
        if image not in self.images:
            return False, "imagem inexistente na origem"
        dest.images[image] = dict(self.images[image])
        self.history.append(("transfer", image, dest.name))
        return True, "ok"

    def ensure_proxy(self, caddyfile, http_port, https_port):
        self.shared["proxy"].update(running=True, path=str(caddyfile), ports=(http_port, https_port))
        self.history.append(("proxy-up",))
        return True, "ok"

    def reload_proxy(self):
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

    def remove_proxy(self):
        self.shared["proxy"]["running"] = False

    def ensure_network(self):
        pass

    # --- imagens
    def build(self, image, context, dockerfile, build_args):
        from pathlib import Path
        ctx = Path(context)
        if (ctx / "FAIL_BUILD").exists():
            return False, "erro: build quebrado de propósito"
        self.images[image] = {"broken": (ctx / "BREAK").exists(), "wrong_version": (ctx / "WRONGVERSION").exists(), "sha": build_args.get("APP_VERSION"),
                              "broken_on": (ctx / "BREAK_ON_REPLICA").read_text().split() if (ctx / "BREAK_ON_REPLICA").exists() else []}
        self.history.append(("build", image))
        return True, f"build ok {image}"

    def run_tests(self, image, command, mount, workdir):
        from pathlib import Path
        base = Path(mount) / (workdir if workdir != "." else "")
        self.history.append(("run", image, command))
        if "exit 1" in command:
            return False, f"$ {command}\nsaiu com código 1"
        if (base / "TESTFAIL").exists():
            return False, "1 teste falhou"
        return True, "todos os testes passaram"

    def scan_image(self, image):
        return True, "sem críticas", True

    def image_exists(self, image):
        return image in self.images

    def remove_image(self, image):
        self.images.pop(image, None)

    # --- containers
    def start(self, name, image, env, host_port, container_port, labels=None, memory="512m", cpus="1", hardened=True, bind="127.0.0.1", volumes=None, command=None):
        if name in self.fail_start_names:
            return False, f"falha simulada ao iniciar {name}"
        self.stop(name)
        meta = self.images.get(image)
        if meta is None:
            return False, f"imagem inexistente: {image}"
        # BREAK_ON_REPLICA: lista de nomes de container que nascem quebrados (simula falha em uma réplica)
        meta = dict(meta, broken=meta["broken"] or name in meta.get("broken_on", []))
        if not container_port:      # worker: sem porta; "quebrado" = encerra logo ao iniciar
            if meta["broken"]:
                self.history.append(("start", name, image, self.name)); self.containers.pop(name, None)
                return True, "ok"
            self.containers[name] = {"server": None, "image": image, "env": dict(env), "port": 0, "volumes": list(volumes or []), "bind": bind, "cport": 0, "command": command}
            self.history.append(("start", name, image, self.name))
            return True, "ok"
        handler = self._handler(meta, env)
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", host_port), handler)
        except OSError as e:
            return False, f"porta indisponível: {e}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.containers[name] = {"server": srv, "image": image, "env": dict(env), "port": host_port, "volumes": list(volumes or []), "bind": bind, "cport": container_port}
        self.history.append(("start", name, image, self.name))
        return True, "ok"

    def _handler(self, meta, env):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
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

    def start_db(self, name, image, env, volume, mount_path, host_port, container_port, command=None):
        self.dbs[name] = {"image": image, "env": env, "cmd": command, "port": host_port, "cport": container_port, "bind": "127.0.0.1"}
        return True, "ok"

    def run_release(self, image, command, env, volumes=None, timeout=900):
        self.history.append(("release", image, command))
        if "exit 1" in command or command in self.release_fail:
            return False, f"$ {command}\nmigração falhou"
        return True, f"$ {command}\nmigração aplicada (DATABASE_URL={'definida' if 'DATABASE_URL' in env else 'ausente'})"

    def halt(self, name):
        self.history.append(("halt", name))
        return True, "ok"

    def resume(self, name):
        self.history.append(("resume", name))
        return True, "ok"

    def restart(self, name):
        self.history.append(("restart", name))
        return True, "ok"

    def dump_to_file(self, container, args, dest, timeout=3600):
        import gzip
        with gzip.open(dest, "wb") as f:
            f.write(f"-- dump {container} {' '.join(args[:1])}\n{self.db_data.get(container, '')}".encode())
        self.history.append(("dump", container))
        return True, ""

    def restore_from_file(self, container, args, src, timeout=3600):
        import gzip
        self.db_data[container] = gzip.open(src, "rb").read().decode().split("\n", 1)[1]
        self.history.append(("restore", container))
        return True, ""

    def cp_from(self, container, path, dest):
        from pathlib import Path
        Path(dest).write_text(self.db_data.get(container, ""))
        return True, ""

    def cp_to(self, container, src, path):
        from pathlib import Path
        self.db_data[container] = Path(src).read_text()
        return True, ""

    def backup_volume(self, volume, dest_dir, filename):
        from pathlib import Path
        import gzip
        with gzip.open(Path(dest_dir) / filename, "wb") as f:
            f.write(self.volumes.get(volume, "").encode())
        self.history.append(("vol-backup", volume))
        return True, ""

    def restore_volume(self, volume, src_dir, filename):
        from pathlib import Path
        import gzip
        self.volumes[volume] = gzip.open(Path(src_dir) / filename, "rb").read().decode()
        self.history.append(("vol-restore", volume))
        return True, ""

    def exec(self, name, args, timeout=600, input_=None):
        if args[:2] == ["redis-cli", "SAVE"]:
            return True, "OK"
        return True, f"-- dump de {name} ({args[0]})\nCREATE TABLE t();\n"

    def stop(self, name):
        c = self.containers.pop(name, None)
        if c:
            if c["server"]:
                c["server"].shutdown(); c["server"].server_close()
            self.history.append(("stop", name))
        self.dbs.pop(name, None)

    def status(self, name):
        if name == "tb-proxy":
            return "running" if self.shared["proxy"]["running"] else "missing"
        return self.cstate.get(name, "running") if name in self.containers or name in self.dbs else "absent"

    def logs(self, name, tail=200):
        return f"logs de {name}"

    def published_ports(self):
        res = [{"name": n, "ip": c["bind"], "host_port": c["port"], "container_port": c["cport"]} for n, c in self.containers.items() if c["port"]]
        res += [{"name": n, "ip": d["bind"], "host_port": d["port"], "container_port": d["cport"]} for n, d in self.dbs.items() if d.get("port")]
        return res

    def stats(self):
        return {n: (1.5, 42.0) for n in self.containers}

    # --- gerenciador de containers da máquina
    def list_containers(self):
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

    def container_update(self, name, memory=None, cpus=None, restart=None):
        self.limits[name] = {"memory_mb": int(memory.rstrip("m")) if memory else self.limits.get(name, {}).get("memory_mb", 0), "cpus": float(cpus) if cpus else self.limits.get(name, {}).get("cpus", 0),
                             "restart": restart or self.limits.get(name, {}).get("restart", "no")}
        return True, name

    def container_limits(self, name):
        return self.limits.get(name, {"memory_mb": 0, "cpus": 0, "restart": "no"})

    def shutdown(self):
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

    def __call__(self, cmd, cwd, env, timeout, on_line):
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
            on_line(_j.dumps({"worker_public_ips": {"value": ["203.0.113.11"], "type": ["list", "string"]}, "control_public_ip": {"value": "203.0.113.10", "type": "string"}, "alb_dns_name": {"value": "terabits-apps.simulado.example", "type": "string"}}))
        elif verb == "state":
            on_line("aws_vpc.main\naws_instance.control\naws_instance.worker[0]")
        return 0
