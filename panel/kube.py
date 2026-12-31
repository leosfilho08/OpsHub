"""Kubernetes como destino de deploy: o painel fala com o cluster pelo kubectl (contexto do kubeconfig da máquina do painel).
Os manifestos são JSON enviados pela entrada padrão (segredos nunca vão para arquivo nem para a linha de comando)."""
import contextlib
import hashlib
import json
import re
import shlex
import subprocess
import time
from typing import Any

from . import legacy, snapbin
from .enginelogs import LogPipeMixin

NAME_RX = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def mem_k8s(s) -> str:
    m = re.fullmatch(r"(\d+)([mMgG]?)", str(s or "512m"))
    if not m:
        return "512Mi"
    n, u = int(m.group(1)), m.group(2).lower()
    return f"{n}Gi" if u == "g" else f"{n}Mi"


def cpu_request(cpus) -> tuple[str, str]:
    try:
        c = float(cpus)
    except (TypeError, ValueError):
        c = 1.0
    return f"{max(50, int(c * 250))}m", (str(int(c)) if c == int(c) else f"{int(c * 1000)}m")


class KubeEngine(LogPipeMixin):
    kind = "kubernetes"

    def __init__(self, server, runner=None) -> None:
        self.server = server
        self.name = server["name"]
        self.context = server.get("kube_context") or ""
        self.ns = server.get("kube_namespace") or legacy.NAME
        self.mark = server.get("kube_mark") or legacy.NAME        # prefixo dos rótulos do painel; o seletor de um Deployment não pode mudar depois de criado
        self.registry = (server.get("kube_registry") or "").strip().rstrip("/")
        self.pull_secret = f"{self.mark}-registry" if self.registry else ""       # se o Secret não existir, o cluster tenta baixar sem login
        self.ingress_class = server.get("kube_ingress_class") or ""
        self.load_mode = server.get("kube_load_mode") or ("registry" if self.registry else "none")
        self.issuer = server.get("kube_issuer") or ""
        self.runner = runner
        self.host = f"k8s://{self.context}/{self.ns}"

    # ------------------------------------------------------------------ execução do kubectl
    def _base(self) -> list[Any]:
        return ["kubectl", *(["--context", self.context] if self.context else [])]

    def _run(self, args, timeout=120, input_=None, namespaced=True):
        full = [*self._base(), *(["-n", self.ns] if namespaced else []), *args]
        if self.runner:
            return self.runner(full, input_)
        snapbin.refresh(("kubectl",))
        try:
            p = subprocess.run(full, capture_output=True, text=True, timeout=timeout, input=input_)
        except FileNotFoundError:
            return 127, "kubectl não encontrado no PATH"
        except subprocess.TimeoutExpired:
            return 124, f"tempo esgotado ({timeout}s): kubectl {' '.join(args[:2])}"
        if p.returncode and snapbin.refused(p.stderr):
            return 126, f"o kubectl {snapbin.WHY}: https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/"
        return p.returncode, p.stdout + p.stderr

    def _json(self, args, timeout=60):
        rc, out = self._run([*args, "-o", "json"], timeout=timeout)
        if rc != 0:
            return None
        try:
            return json.loads(out)
        except ValueError:
            return None

    # ------------------------------------------------------------------ cluster
    def available(self) -> tuple[bool, Any]:
        rc, out = self._run(["auth", "can-i", "create", "deployments"], timeout=20)
        ok = rc == 0 and out.strip().startswith("yes")
        return ok, ("acesso ao cluster e ao namespace confirmado" if ok else (out.strip()[-300:] or "sem permissão para criar deployments"))

    def ensure_network(self) -> None:
        ns = {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": self.ns, "labels": {"app.kubernetes.io/managed-by": self.mark, "pod-security.kubernetes.io/enforce": "baseline"}}}
        self._run(["apply", "-f", "-"], input_=json.dumps(ns), namespaced=False)

    def ref(self, image):
        return f"{self.registry}/{image}" if self.registry else image

    def receive_image(self, image, src, config=None):
        """Faz a imagem construída localmente chegar ao cluster (registry, kind ou minikube)."""
        mode = self.load_mode
        if mode == "registry":
            if not self.registry:
                return False, "informe o registry do cluster"
            rc, out = src._run(["tag", image, self.ref(image)], timeout=60)
            if rc == 0:
                rc, out = src._run(["push", self.ref(image)], timeout=1800, **({"config": config} if config else {}))
                src._run(["rmi", self.ref(image)], timeout=60)      # só a etiqueta extra; a imagem continua
            return rc == 0, out.strip()[-500:]
        if mode == "kind":
            import subprocess as sp
            name = self.context[5:] if self.context.startswith("kind-") else "kind"
            try:
                r = sp.run(["kind", "load", "docker-image", image, "--name", name], capture_output=True, text=True, timeout=900)
            except (FileNotFoundError, sp.TimeoutExpired) as e:
                return False, str(e)
            return r.returncode == 0, (r.stdout + r.stderr)[-500:]
        if mode == "minikube":
            import subprocess as sp
            try:
                r = sp.run(["minikube", "image", "load", image, "-p", self.context or "minikube"], capture_output=True, text=True, timeout=900)
            except (FileNotFoundError, sp.TimeoutExpired) as e:
                return False, str(e)
            return r.returncode == 0, (r.stdout + r.stderr)[-500:]
        return True, "imagem assumida como já disponível para o cluster"

    def set_pull_login(self, host, user, password) -> tuple[bool, Any]:
        """Registry privado: o cluster também precisa do login para baixar a imagem. Fica num Secret do namespace."""
        cfg = json.dumps({"auths": {host: {"username": user, "password": password}}})
        item = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": f"{self.mark}-registry", "labels": {"app.kubernetes.io/managed-by": self.mark}}, "type": "kubernetes.io/dockerconfigjson", "stringData": {".dockerconfigjson": cfg}}
        rc, out = self._run(["apply", "-f", "-"], input_=json.dumps(item))
        return rc == 0, out.strip()[-300:].replace(password, "***")

    # ------------------------------------------------------------------ manifestos
    def manifests(self, name, image, env, container_port, labels, memory, cpus, volumes, command, k8s) -> dict[str, Any]:
        k8s = k8s or {}
        replicas = max(1, int(k8s.get("replicas", 1)))
        worker = not container_port
        lbl = {"app.kubernetes.io/name": name, "app.kubernetes.io/managed-by": self.mark, f"{self.mark}.workload": name, **{k: str(v) for k, v in (labels or {}).items() if re.fullmatch(r"[A-Za-z0-9._/-]{1,63}", k) and re.fullmatch(r"[A-Za-z0-9._-]{0,63}", str(v))}}
        sel = {f"{self.mark}.workload": name}
        env_hash = hashlib.sha256(json.dumps(env, sort_keys=True).encode()).hexdigest()[:16]
        req_cpu, lim_cpu = cpu_request(cpus)
        mem = mem_k8s(memory)
        c = {"name": "app", "image": self.ref(image), "imagePullPolicy": "IfNotPresent", "envFrom": [{"secretRef": {"name": f"{name}-env"}}],
             "resources": {"requests": {"cpu": req_cpu, "memory": mem}, "limits": {"cpu": lim_cpu, "memory": mem}},
             "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"], "add": ["NET_BIND_SERVICE"]}, "seccompProfile": {"type": "RuntimeDefault"}}}
        if command:
            c["args"] = shlex.split(command)
        if not worker:
            hp = k8s.get("health_path") or "/"
            c["ports"] = [{"name": "http", "containerPort": int(container_port)}]
            c["readinessProbe"] = {"httpGet": {"path": hp, "port": "http"}, "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 3}
            c["livenessProbe"] = {"httpGet": {"path": hp, "port": "http"}, "initialDelaySeconds": 30, "periodSeconds": 20, "timeoutSeconds": 3, "failureThreshold": 3}
        pod = {"containers": [c], "automountServiceAccountToken": False, "terminationGracePeriodSeconds": 30}
        items = [{"apiVersion": "v1", "kind": "Secret", "metadata": {"name": f"{name}-env", "labels": lbl}, "type": "Opaque", "stringData": {k: str(v) for k, v in env.items()}}]
        if self.pull_secret:
            pod["imagePullSecrets"] = [{"name": self.pull_secret}]
        vols, mounts = [], []
        for i, (vol, path) in enumerate(volumes or []):
            pvc = re.sub(r"[^a-z0-9-]", "-", f"{name}-{vol}".lower())[:60].strip("-")
            items.append({"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": pvc, "labels": lbl}, "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "1Gi"}}}})
            vols.append({"name": f"v{i}", "persistentVolumeClaim": {"claimName": pvc}})
            mounts.append({"name": f"v{i}", "mountPath": path})
        if vols:
            pod["volumes"] = vols
            c["volumeMounts"] = mounts
        items.append({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "labels": lbl, "annotations": {f"{self.mark}/replicas": str(replicas)}},
                      "spec": {"replicas": replicas, "revisionHistoryLimit": 5, "progressDeadlineSeconds": int(k8s.get("deadline", 300)), "selector": {"matchLabels": sel},
                               "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
                               "template": {"metadata": {"labels": {**lbl}, "annotations": {f"{self.mark}/env-hash": env_hash}}, "spec": pod}}})
        if not worker:
            items.append({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "labels": lbl}, "spec": {"type": "ClusterIP", "selector": sel, "ports": [{"name": "http", "port": int(container_port), "targetPort": "http"}]}})
            if replicas > 1:
                items.append({"apiVersion": "policy/v1", "kind": "PodDisruptionBudget", "metadata": {"name": name, "labels": lbl}, "spec": {"maxUnavailable": 1, "selector": {"matchLabels": sel}}})
            dom = k8s.get("domain")
            if dom and self.ingress_class:
                ing: dict[str, Any] = {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": {"name": name, "labels": lbl, "annotations": ({"cert-manager.io/cluster-issuer": self.issuer} if self.issuer else {})},
                       "spec": {"ingressClassName": self.ingress_class, "rules": [{"host": dom, "http": {"paths": [{"path": "/", "pathType": "Prefix", "backend": {"service": {"name": name, "port": {"name": "http"}}}}]}}]}}
                if self.issuer:
                    ing["spec"]["tls"] = [{"hosts": [dom], "secretName": f"{name}-tls"}]
                items.append(ing)
        return {"apiVersion": "v1", "kind": "List", "items": items}

    # ------------------------------------------------------------------ interface "container"
    def start(self, name, image, env, host_port, container_port, labels=None, memory="512m", cpus="1", hardened=True, bind="127.0.0.1", volumes=None, command=None, k8s=None, runtime=None):
        if not NAME_RX.match(name):
            return False, "nome inválido para o Kubernetes"
        rc, out = self._run(["apply", "-f", "-"], input_=json.dumps(self.manifests(name, image, env, container_port, labels, memory, cpus, volumes, command, k8s)), timeout=120)
        return rc == 0, out.strip()[-800:]

    def wait_ready(self, name, timeout=300) -> tuple[bool, Any]:
        rc, out = self._run(["rollout", "status", f"deployment/{name}", f"--timeout={int(timeout)}s"], timeout=timeout + 30)
        return rc == 0, out.strip()[-600:]

    def probe(self, name, port, path, timeout=5) -> tuple[int, Any, float]:
        """GET na aplicação pelo proxy do API server (não exige NodePort nem exposição do cluster)."""
        t0 = time.time()
        rc, out = self._run(["get", "--raw", f"/api/v1/namespaces/{self.ns}/services/{name}:{port}/proxy{path}", f"--request-timeout={int(timeout)}s"], timeout=timeout + 5, namespaced=False)
        return (200 if rc == 0 else 503), (out if rc == 0 else ""), (time.time() - t0) * 1000

    def stop(self, name) -> None:
        self._run(["delete", "deployment,service,ingress,secret,poddisruptionbudget", "-l", f"{self.mark}.workload={name}", "--ignore-not-found"], timeout=120)

    def _deploy(self, name):
        return self._json(["get", "deployment", name])

    def status(self, name) -> str:
        d = self._deploy(name)
        if not d:
            return "absent"
        want = d["spec"].get("replicas", 0)
        got = d.get("status", {}).get("availableReplicas", 0) or 0
        return "exited" if want == 0 else ("running" if got >= want else "restarting")

    def logs(self, name, tail=200):
        rc, out = self._run(["logs", "-l", f"{self.mark}.workload={name}", f"--tail={int(tail)}", "--prefix", "--max-log-requests=10"], timeout=60)
        return out[-20000:] if rc == 0 else f"(sem logs: {out.strip()[-200:]})"

    def log_lines(self, name, since=None, until=None, tail=None, seconds=15):
        """O kubectl não tem `--until`: quem lê descarta o que passar do período."""
        when = ["--since-time", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since))] if since else []
        args = ["logs", "-l", f"{self.mark}.workload={name}", "--timestamps", f"--tail={tail or -1}", "--max-log-requests=10", *when]
        if not self.runner:
            return self._pipe_lines([*self._base(), "-n", self.ns, *args], seconds)
        rc, out = self._run(args)
        return contextlib.nullcontext((iter(out.splitlines() if rc == 0 else ()), {"cut": False, "error": "" if rc == 0 else out[-200:]}))

    def halt(self, name) -> None:
        self._run(["scale", f"deployment/{name}", "--replicas=0"])

    def resume(self, name) -> None:
        d = self._deploy(name)
        n = (d or {}).get("metadata", {}).get("annotations", {}).get(f"{self.mark}/replicas", "1")
        self._run(["scale", f"deployment/{name}", f"--replicas={n}"])

    def restart(self, name) -> None:
        self._run(["rollout", "restart", f"deployment/{name}"])

    def rollback_native(self, name) -> tuple[bool, Any]:
        rc, out = self._run(["rollout", "undo", f"deployment/{name}"])
        return rc == 0, out.strip()[-300:]

    def stats(self) -> dict[Any, Any]:
        rc, out = self._run(["top", "pods", "-l", f"app.kubernetes.io/managed-by={self.mark}", "--no-headers"], timeout=30)
        res = {}
        if rc != 0:
            return res
        for line in out.splitlines():
            p = line.split()
            if len(p) < 3:
                continue
            wl = re.sub(r"-[a-z0-9]{6,10}-[a-z0-9]{5}$", "", p[0])
            cpu = float(p[1].rstrip("m")) / 10 if p[1].endswith("m") else float(p[1]) * 100
            mem = float(re.sub(r"[^0-9.]", "", p[2]) or 0) * (1024 if p[2].endswith("Gi") else 1)
            c0, m0 = res.get(wl, (0.0, 0.0))
            res[wl] = (c0 + cpu, m0 + mem)
        return res

    def list_containers(self) -> list[Any]:
        d = self._json(["get", "deployments", "-l", f"app.kubernetes.io/managed-by={self.mark}"])
        out = []
        for it in (d or {}).get("items", []):
            want, got = it["spec"].get("replicas", 0), it.get("status", {}).get("availableReplicas", 0) or 0
            c = it["spec"]["template"]["spec"]["containers"][0]
            out.append({"name": it["metadata"]["name"], "id": it["metadata"].get("uid", "")[:12], "image": c["image"], "state": "running" if want and got >= want else ("exited" if not want else "restarting"),
                        "status": f"{got}/{want} prontas", "ports": "", "created": it["metadata"].get("creationTimestamp", ""), "labels": it["metadata"].get("labels", {})})
        return out

    def image_exists(self, image) -> bool:
        return True

    def remove_image(self, image) -> None:
        return None

    def run_release(self, image, command, env, volumes=None, timeout=900, runtime=None, memory="") -> tuple[bool, Any]:
        """Comando único (ex.: migração de banco) como Job, com as variáveis num Secret temporário."""
        jid = "tb-release-" + hashlib.sha1(str(time.time()).encode(), usedforsecurity=False).hexdigest()[:8]
        lbl = {"app.kubernetes.io/managed-by": self.mark, f"{self.mark}.release": jid}
        items = [{"apiVersion": "v1", "kind": "Secret", "metadata": {"name": jid, "labels": lbl}, "stringData": {k: str(v) for k, v in env.items()}},
                 {"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": jid, "labels": lbl},
                  "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 300, "template": {"metadata": {"labels": lbl}, "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
                           "containers": [{"name": "release", "image": self.ref(image), "command": ["sh", "-c", command], "envFrom": [{"secretRef": {"name": jid}}],
                                           **({"resources": {"limits": {"memory": mem_k8s(memory)}}} if memory else {}),
                                           "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}, "seccompProfile": {"type": "RuntimeDefault"}}}]}}}}]
        rc, out = self._run(["apply", "-f", "-"], input_=json.dumps({"apiVersion": "v1", "kind": "List", "items": items}))
        if rc != 0:
            return False, out
        rc, w = self._run(["wait", "--for=condition=complete", f"job/{jid}", f"--timeout={int(timeout)}s"], timeout=timeout + 30)
        _, logs = self._run(["logs", f"job/{jid}", "--tail=200"])
        self._run(["delete", "job,secret", "-l", f"{self.mark}.release={jid}", "--ignore-not-found"])
        return rc == 0, (logs or w)[-1500:]

    def terminal_command(self, name) -> tuple[list[Any], None]:
        script = "if command -v bash >/dev/null 2>&1; then exec bash; else exec sh; fi"
        return [*self._base(), "-n", self.ns, "exec", "-it", f"deployment/{name}", "--", "sh", "-c", script], None
