"""Segurança em execução: perfis seccomp, opções do container, desvio entre o combinado e o real, e postura do computador."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .area import Area
from . import devsecops as ds


class RuntimeSecMixin(Area):
    # ------------------------------------------------------------------ perfis seccomp
    def _seccomp_dir(self):
        d = self.cfg.data_dir / "seccomp"
        d.mkdir(exist_ok=True)
        os.chmod(d, 0o700)
        return d

    def seccomp_list(self, actor) -> list[Any]:
        self.require(actor, "admin")
        return self.db.q("SELECT name,sha256,created_by,created_at FROM seccomp_profiles ORDER BY name")

    def seccomp_put(self, actor, name, content) -> dict[str, Any]:
        self.require(actor, "admin")
        if not ds.NAME_RX.match(name or "") or name in ("unconfined", "default"):
            raise self.Error("nome de perfil inválido (letras minúsculas, números, . _ -)")
        text = content if isinstance(content, str) else json.dumps(content)
        if len(text) > 200_000:
            raise self.Error("perfil muito grande (máximo 200 KB)")
        try:
            prof = json.loads(text)
        except ValueError:
            raise self.Error("o perfil precisa ser um JSON válido (formato do Docker)") from None
        if not isinstance(prof, dict) or prof.get("defaultAction") not in ("SCMP_ACT_ERRNO", "SCMP_ACT_KILL", "SCMP_ACT_KILL_PROCESS", "SCMP_ACT_TRAP", "SCMP_ACT_LOG", "SCMP_ACT_ALLOW") or not isinstance(prof.get("syscalls", []), list):
            raise self.Error("perfil seccomp inválido: precisa de defaultAction e syscalls")
        if prof["defaultAction"] == "SCMP_ACT_ALLOW" and not prof.get("syscalls"):
            raise self.Error("perfil que permite tudo sem restrições equivale a 'unconfined' e é recusado")
        h = hashlib.sha256(text.encode()).hexdigest()
        path = self._seccomp_dir() / f"{name}.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        self.db.x("INSERT OR REPLACE INTO seccomp_profiles(name,content,sha256,created_by,created_at) VALUES(?,?,?,?,?)", (name, text, h, actor["username"], time.time()))
        self.db.audit(actor["username"], "seccomp.perfil", name, h[:12])
        return {"name": name, "sha256": h}

    def seccomp_delete(self, actor, name) -> None:
        self.require(actor, "admin")
        self.db.x("DELETE FROM seccomp_profiles WHERE name=?", (name,))
        (self._seccomp_dir() / f"{name}.json").unlink(missing_ok=True)
        self.db.audit(actor["username"], "seccomp.removido", name)

    def seccomp_path(self, name):
        if not ds.NAME_RX.match(name or ""):
            return None
        p = self._seccomp_dir() / f"{name}.json"
        if not p.exists():
            r = self.db.one("SELECT content FROM seccomp_profiles WHERE name=?", (name,))
            if not r:
                return None
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(r["content"])
        return p

    # ------------------------------------------------------------------ opções de runtime (usadas em TODOS os caminhos que iniciam containers)
    def runtime_for(self, app, eng=None, log=None, local=True) -> dict[Any, Any]:
        """Opções de endurecimento para engine.start(runtime=…): rootfs somente leitura, tmpfs, seccomp/AppArmor, usuário, limite de processos e rede própria."""
        rt = self.effective_policy(app)["runtime"]
        out = {"read_only": bool(rt["read_only"]), "tmpfs": list(rt["tmpfs"]), "apparmor": rt["apparmor"], "user": rt["user"], "pids_limit": rt["pids_limit"]}
        say = log or (lambda m: None)
        if rt["seccomp"]:
            p = self.seccomp_path(rt["seccomp"]) if local else None
            if p:
                out["seccomp_path"] = str(p)
            else:
                say(f"⚠ perfil seccomp '{rt['seccomp']}' indisponível {'neste servidor' if not local else '(não cadastrado)'}; usando o padrão do Docker")
        net = self.p.network.app_network(app) if eng is not None and not hasattr(eng, "ns") else ""
        if net:
            ok, msg = eng.ensure_net(net)
            if ok:
                out["network"] = net
                if eng is self.engine:
                    self.p.network.settle_app_databases(app["id"])
            elif self.p.network.org_network(app):         # subir na rede comum quebraria a separação sem ninguém perceber
                raise self.Error(f"não foi possível criar a rede separada da organização ({net}): {msg}", 502)
            else:
                say(f"⚠ não foi possível criar a rede {net}: {msg}")
        if eng is self.engine:
            out["extra_networks"] = self.p.network.extra_networks("app", app["id"])
        return {k: v for k, v in out.items() if v not in ("", None, [], False) or k in ("pids_limit",)}

    def runtime_audit(self, apply_response=True) -> list[Any]:
        """Inspeciona os containers das aplicações e devolve achados; em modo `quarantine`, para o container com desvio crítico."""
        out, todo, wanted = [], [], {}
        for a in self.db.q("SELECT * FROM apps"):
            if not a["current_deployment_id"]:
                continue
            with contextlib.suppress(Exception):
                act = [pl for pl in self.p.machines.placements(a, persist=False)[0] if not pl.get("k8s")]
                todo.append((a, act))
                for pl in act:
                    wanted.setdefault(pl["server"]["id"] if pl["server"] else None, (pl["server"], []))[1].append(pl["name"])
        seen = {}
        for sid, (server, names) in wanted.items():          # um pedido por máquina, e não um por container
            with contextlib.suppress(Exception):
                eng = self.engine.for_server(server)
                seen[sid] = (eng, eng.inspect_runtimes(names))
        for a, act in todo:
            pol = self.effective_policy(a)
            cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],))
            art = self.db.one("SELECT image_id FROM artifacts WHERE app_id=? AND image=? ORDER BY id DESC LIMIT 1", (a["id"], (cur or {}).get("image", "")))
            for pl in act:
                eng, found = seen.get(pl["server"]["id"] if pl["server"] else None, (None, {}))
                info = found.get(pl["name"])
                if not info:
                    continue
                f = []
                if info["privileged"]:
                    f.append(("privileged", "critical", "container PRIVILEGIADO", "dá ao container quase o mesmo poder do host"))
                extra_caps = [c for c in (x.upper().removeprefix("CAP_") for x in info["cap_add"]) if c != "NET_BIND_SERVICE"]      # o Docker 29 devolve o nome com CAP_ na frente
                if extra_caps:
                    f.append(("caps", "high", f"capacidades extras: {', '.join(extra_caps)}", "o painel sobe containers só com NET_BIND_SERVICE"))
                if any(m.rstrip("/").endswith("docker.sock") for m in info["mounts"]):
                    f.append(("docker-sock", "critical", "docker.sock montado no container", "controla o Docker do host (equivale a root)"))
                if info["network_mode"] == "host" or info["pid_mode"] == "host":
                    f.append(("host-net", "critical", "container usa a rede/PID do host", "isola menos do que o esperado"))
                org_net = self.p.network.org_network(a)
                if org_net and self.cfg.network in info["networks"]:
                    f.append(("org-net", "high", "ligado à rede comum, mas a organização tem rede separada", "reinicie a aplicação para ela voltar à rede da organização"))
                if info["devices"]:
                    f.append(("devices", "high", "dispositivos do host expostos", "o painel não expõe dispositivos"))
                if pol["runtime"]["read_only"] and not info["read_only"]:
                    f.append(("rw-root", "medium", "rootfs gravável, mas a política exige somente leitura", "reaplique (reinicie) a aplicação"))
                if art and art["image_id"] and info["image_id"] and info["image_id"] != art["image_id"]:
                    f.append(("image-drift", "critical", "a imagem em execução não é a imagem atestada na publicação", "possível troca de imagem fora do painel"))
                if info["oom_killed"]:
                    f.append(("oom", "medium", "container foi encerrado por falta de memória (OOM)", "aumente o limite de memória ou corrija o vazamento"))
                if info["restart_count"] >= 5:
                    f.append(("restarts", "medium", f"{info['restart_count']} reinícios automáticos", "veja os logs: pode ser crash em laço"))
                for kind, sev, title, hint in f:
                    out.append({"key": f"runtime.{pl['name']}.{kind}", "category": "runtime", "severity": sev, "title": f"{a['name']}: {title}", "detail": f"container {pl['name']}", "hint": hint, "ref": pl["name"], "kind": kind, "_eng": eng, "_pol": pol, "_app": a})
        if apply_response:
            for x in out:
                if x["kind"] in self.CRIT_KINDS and x["_pol"]["runtime_response"] == "quarantine":
                    ok, msg = x["_eng"].container_action(x["ref"], "stop")
                    self.db.audit("sistema", "runtime.quarentena", x["ref"], f"{x['kind']} · parado={ok}")
                    self.p.notifier.send("alert.firing", f"Quarentena: {x['ref']} foi parado", f"{x['title']}\nA política exige resposta automática (runtime_response=quarantine). Reinicie pela aplicação após corrigir.")
                    x["detail"] += " · PARADO automaticamente (quarentena)"
        for x in out:
            for k in ("_eng", "_pol", "_app"):
                x.pop(k, None)
        return out

    # ------------------------------------------------------------------ postura do host (CIS-lite)
    def host_posture(self, root="/", engine=None) -> list[Any]:
        """Conferências simples de configuração do host/Docker. `root` é injetável nos testes. Cada item: {id, ok|None, severity, title, detail, hint}."""
        R = Path(root)
        res = []

        def add(i, ok, sev, title, detail="", hint="") -> None:
            res.append({"id": i, "ok": ok, "severity": sev, "title": title, "detail": detail, "hint": hint})

        def mode(p):
            try:
                return (R / str(p).lstrip("/")).stat().st_mode & 0o777
            except OSError:
                return None
        info = None
        try:
            info = (engine or self.engine).daemon_info()
        except Exception:  # noqa: BLE001
            info = None
        if info is None:
            add("docker.info", None, "info", "Não foi possível ler a configuração do Docker", "docker info indisponível", "rode o painel num usuário do grupo docker")
        else:
            opts = " ".join(info.get("SecurityOptions") or [])
            add("docker.seccomp", "seccomp" in opts, "medium", "Perfil seccomp padrão do Docker ativo", opts[:120], "não use --security-opt seccomp=unconfined no daemon")
            add("docker.userns", "userns" in opts or "rootless" in opts, "low", "Remapeamento de usuários (userns) ou Docker rootless", "", "considere o modo rootless (docs.docker.com/engine/security/rootless)")
            add("docker.live-restore", bool(info.get("LiveRestoreEnabled")), "low", "live-restore ativo (containers sobrevivem a reinício do daemon)", "", 'adicione {"live-restore": true} em /etc/docker/daemon.json')
            add("docker.log", (info.get("LoggingDriver") or "") not in ("", "none"), "low", "Driver de log configurado", str(info.get("LoggingDriver")), "")
        sock = mode("/var/run/docker.sock")
        if sock is not None:
            add("docker.sock", sock & 0o007 == 0, "high", "docker.sock sem acesso para 'outros'", f"modo {oct(sock)}", "chmod 660 /var/run/docker.sock (grupo docker)")
        dj = mode("/etc/docker/daemon.json")
        if dj is not None:
            add("docker.daemon-json", dj & 0o022 == 0, "medium", "daemon.json não gravável por grupo/outros", f"modo {oct(dj)}", "chmod 644 /etc/docker/daemon.json")
        sshd = R / "etc/ssh/sshd_config"
        if sshd.exists():
            txt = sshd.read_text(errors="ignore")
            def opt(name, default):
                m = re.findall(rf"(?im)^\s*{name}\s+(\S+)", txt)
                return (m[-1] if m else default).lower()
            add("ssh.root", opt("PermitRootLogin", "prohibit-password") in ("no", "prohibit-password", "without-password"), "high", "SSH não permite login de root com senha", f"PermitRootLogin {opt('PermitRootLogin', '(padrão)')}", "defina PermitRootLogin no")
            add("ssh.password", opt("PasswordAuthentication", "yes") == "no", "medium", "SSH só com chave (sem senha)", f"PasswordAuthentication {opt('PasswordAuthentication', '(padrão: yes)')}", "defina PasswordAuthentication no depois de instalar sua chave")
        ufw = R / "etc/ufw/ufw.conf"
        if ufw.exists():
            add("fw.ufw", bool(re.search(r"(?im)^ENABLED=yes", ufw.read_text(errors="ignore"))), "medium", "Firewall (ufw) ativo", "", "sudo ufw enable (libere antes a porta do SSH)")
        ua = R / "etc/apt/apt.conf.d/20auto-upgrades"
        if ua.exists():
            add("os.unattended", 'Unattended-Upgrade "1"' in ua.read_text(errors="ignore"), "low", "Atualizações automáticas de segurança do sistema", "", "sudo dpkg-reconfigure -plow unattended-upgrades")
        d = self.cfg.data_dir
        dm = d.stat().st_mode & 0o777
        add("panel.data", dm & 0o077 == 0, "high", "Pasta de dados do painel só acessível pelo dono", f"modo {oct(dm)}", f"chmod 700 {d}")
        mk = d / "master.key"
        if mk.exists():
            m = mk.stat().st_mode & 0o777
            add("panel.master-key", m & 0o077 == 0, "critical", "master.key só legível pelo dono", f"modo {oct(m)}", f"chmod 600 {mk}")
        try:
            free = shutil.disk_usage(d).free / 1e9
            add("disk.free", free >= 5, "medium" if free >= 1 else "high", "Espaço livre em disco para builds e imagens", f"{free:.1f} GB livres", "limpe imagens antigas (docker image prune) ou aumente o disco")
        except OSError:
            pass
        return res
