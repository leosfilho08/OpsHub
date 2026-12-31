"""Docker Compose no motor simulado (demonstração e testes): entende o arquivo de verdade, mas os containers são os simulados."""
import json
import re
from pathlib import Path
from typing import Any

from . import miniyaml
from .part import Part

_VAR = re.compile(r"\$(?:\$|\{([A-Za-z_]\w*)(?:(:?[-?])([^}]*))?\}|([A-Za-z_]\w*))")


def _pairs(v) -> dict[Any, Any]:
    if isinstance(v, dict):
        return {k: x for k, x in v.items()}
    return dict((str(x).split("=", 1) + [None])[:2] for x in v or [])      # type: ignore[misc]


class SimulatedComposeMixin(Part):
    def compose_version(self) -> str:
        return "" if self.shared.get("no_compose") else "2.99.0-simulado"

    def compose_config(self, project, workdir, file, env, env_files=(), resolve=True):
        vars_, warns = {}, set()
        for f in env_files:
            vars_.update(_pairs([x for x in Path(f).read_text().splitlines() if "=" in x and not x.startswith("#")]))
        vars_.update(env)

        def sub(m):
            if m.group(0) == "$$":
                return "$$"
            name, op, arg = m.group(1) or m.group(4), m.group(2) or "", m.group(3) or ""
            val = vars_.get(name)
            if val is None or (op.startswith(":") and val == ""):
                if op.endswith("-"):
                    return arg
                if op.endswith("?"):
                    raise ValueError(f"required variable {name} is missing a value: {arg}")
                warns.add(f'The "{name}" variable is not set. Defaulting to a blank string.')
                return ""
            return str(val).replace("$", "$$")

        def walk(x):
            if isinstance(x, dict):
                return {k: walk(v) for k, v in x.items()}
            if isinstance(x, list):
                return [walk(v) for v in x]
            return _VAR.sub(sub, x) if isinstance(x, str) else x
        try:
            doc = walk(miniyaml.load(Path(file).read_text()) or {})
            doc["services"] = {n: self._norm(n, s or {}, Path(workdir), resolve) for n, s in (doc.get("services") or {}).items()}
        except (ValueError, OSError, TypeError, AttributeError) as e:
            return None, str(e)
        doc["name"] = project
        return doc, "\n".join(sorted(warns))

    def _norm(self, name, s, base, resolve):
        """O mesmo formato longo que o `docker compose config` devolve."""
        s = dict(s)
        here = lambda p: str((base / str(p)).resolve()) if not Path(str(p)).is_symlink() else str(base / str(p))  # noqa: E731
        if isinstance(s.get("build"), str):
            s["build"] = {"context": s["build"]}
        if s.get("build"):
            s["build"] = {**s["build"], "context": here(s["build"].get("context", ".")), "args": _pairs(s["build"].get("args"))}
        for k in ("environment", "labels"):
            if k in s:
                s[k] = _pairs(s[k])
        files = s.pop("env_file", None) or []
        files = [f if isinstance(f, dict) else {"path": f} for f in (files if isinstance(files, list) else [files])]
        if files and not resolve:
            s["env_file"] = [{**f, "path": here(f["path"])} for f in files]
        elif files:
            merged = {}
            for f in files:
                merged.update(_pairs([x for x in (base / f["path"]).read_text().splitlines() if "=" in x]))
            s["environment"] = {**merged, **(s.get("environment") or {})}
        if isinstance(s.get("depends_on"), list):
            s["depends_on"] = {d: {"condition": "service_started", "required": True} for d in s["depends_on"]}
        ports = []
        for p in s.get("ports") or []:
            if isinstance(p, dict):
                ports.append({"protocol": "tcp", **p})
                continue
            body, _, proto = str(p).partition("/")
            ports.append({"target": int(body.split(":")[-1]), "published": body.split(":")[-2] if ":" in body else "", "protocol": proto or "tcp"})
        if ports:
            s["ports"] = ports
        vols = []
        for v in s.get("volumes") or []:
            if isinstance(v, str):
                parts = v.split(":")
                src, dst = (parts[0], parts[1]) if len(parts) > 1 else (None, parts[0])
                kind = "bind" if src and src[0] in "./~" else "volume"
                v = {"type": kind, "source": src, "target": dst, **({"read_only": True} if parts[2:] == ["ro"] else {})}
            vols.append({**v, "source": here(v["source"])} if v["type"] == "bind" else v)
        if vols:
            s["volumes"] = vols
        if isinstance(s.get("command"), str):
            s["command"] = s["command"].split()
        if s.get("restart") is False:
            s["restart"] = "no"
        return s

    def _compose_state(self):
        return self.shared.setdefault("compose", {})

    def _compose_owns(self, container) -> bool:
        """Serviço que roda uma vez e termina: o container continua existindo, parado."""
        return any(s["container"] == container for project in self._compose_state().values() for s in project.values())

    def compose_up(self, project, workdir, doc, network="", main="", env=None, timeout=900):
        old = self._compose_state().get(project, {})
        now, out = {}, []
        self._create_volumes([(v.get("name", k), "") for k, v in (doc.get("volumes") or {}).items()])
        for name, s in doc["services"].items():
            c = s["container_name"]
            if s["image"] not in self.images:
                return False, f"No such image: {s['image']}"
            same = old.get(name, {}).get("spec") == json.dumps(s, sort_keys=True) and c in self.containers
            broken = self.images[s["image"]].get("broken") and c != main
            if not same:
                p = (s.get("ports") or [{}])[0]
                ok, msg = self.start(c, s["image"], {k: str(v).replace("$$", "$") for k, v in (s.get("environment") or {}).items()}, int(p.get("published") or 0), int(p.get("target") or 0))
                if not ok:
                    return False, msg
                out.append(f" Container {c} Started")
            once = s.get("restart") == "no"
            names = {k: v.get("name", k) for k, v in (doc.get("volumes") or {}).items()}
            now[name] = {"volumes": [names.get(v.get("source"), "") for v in s.get("volumes") or [] if v.get("type") == "volume"], "spec": json.dumps(s, sort_keys=True), "container": c, "state": "exited" if once or broken else "running", "exit_code": 1 if broken else 0}
            self._compose_state()[project] = {**old, **now}
            if once:
                self.containers.pop(c, None)
                if broken:
                    return False, f"service \"{name}\" didn't complete successfully: exit 1"
            if c == main and network and not same:
                self._nets()[(self.name, c)] = {network}
        for name in set(old) - set(now):
            self.stop(old[name]["container"])
        self._compose_state()[project] = now
        self.history.append(("compose-up", project))
        return True, "\n".join(out)

    def compose_ps(self, project) -> list[dict[str, Any]]:
        return [{"service": n, "name": c["container"], "state": c["state"], "health": "", "exit_code": c["exit_code"]} for n, c in self._compose_state().get(project, {}).items()]

    def compose_down(self, project) -> tuple[bool, str]:
        for c in self._compose_state().pop(project, {}).values():
            self.stop(c["container"])
        self.history.append(("compose-down", project))
        return True, ""

    def container_started(self, name) -> str:
        c = self.containers.get(name)
        return str(id(c)) if c else ""
