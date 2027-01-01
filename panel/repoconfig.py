"""Lê opsteira.toml na raiz do repositório: pipeline configurável como código."""
import json
import re
import tomllib
from pathlib import Path
from typing import Any

from . import legacy
from .compose import inside
from .rollout import DEFAULT as ROLLOUT_DEFAULT, normalize as _rollout

IMAGE = re.compile(r"^[A-Za-z0-9._/:@-]+$")
NAME = re.compile(r"^[a-z0-9][a-z0-9 _-]{0,30}$")
KNOWN: dict[str, Any] = {"app": {"port", "health_path"}, "test": {"image", "command"}, "build": {"context", "dockerfile"},
         "security": {"trivy", "trivy_block", "policy"}, "runtime": {"read_only", "tmpfs", "user", "network_isolation", "pids_limit"}, "deploy": {"approval", "backup", "require_ci"}, "release": {"command"}, "resources": {"memory", "cpus"}, "env": None}
FILENAME = "opsteira.toml"
HEALTH = re.compile(r"^/[A-Za-z0-9._~/%-]*$")


class ConfigError(Exception):
    pass


def _relpath(v) -> bool:
    v = str(v)
    return not (v.startswith("/") or ".." in Path(v).parts or "\n" in v)


def file_in(repo: Path) -> str:
    """Nome do arquivo de configuração que vale neste repositório ("" se não houver). Um nome antigo só é lido quando o atual não existe."""
    return next((n for n in (FILENAME, *legacy.REPO_FILES) if (repo / n).exists()), "")


def load(repo: Path) -> dict:
    """Devolve só o que o arquivo define (vazio se não existir). Levanta ConfigError com todos os problemas encontrados."""
    name = file_in(repo)
    if name and not inside(repo, repo / name):
        raise ConfigError(f"{name} é um atalho para fora do repositório")
    return parse_text((repo / name).read_text(), name) if name else {}


MAX_STAGES = 10


def rollout_value(key, value):
    return _rollout({key: value})[key]


def read(text: str, name=FILENAME) -> dict:
    if len(text) > 20000:
        raise ConfigError("código da pipeline muito grande (máximo 20 mil caracteres)")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{name} inválido: {e}") from None


def parse_text(text: str, name=FILENAME) -> dict:
    """Valida e converte o texto TOML da pipeline (do repositório ou editado na tela)."""
    return parse_data(read(text, name))


def parse_data(data: dict) -> dict:
    errs = []
    out: dict[str, Any] = {}
    for sec in data:
        if sec not in KNOWN and sec != "stage":
            errs.append(f"seção desconhecida [{sec}] (válidas: {', '.join(list(KNOWN) + ['stage'])})")
    for sec, keys in KNOWN.items():
        tbl = data.get(sec, {})
        if not isinstance(tbl, dict):
            errs.append(f"[{sec}] deve ser uma tabela")
            continue
        for k in tbl:
            if keys is not None and k not in keys:
                errs.append(f"[{sec}] chave desconhecida: {k}")
    g = lambda s, k: data.get(s, {}).get(k) if isinstance(data.get(s), dict) else None  # noqa: E731
    if g("app", "port") is not None:
        p = g("app", "port")
        if isinstance(p, int) and 1 <= p <= 65535:
            out["container_port"] = p
        else:
            errs.append("[app] port deve ser um número entre 1 e 65535")
    if g("app", "health_path") is not None:
        hp = str(g("app", "health_path"))
        if HEALTH.match(hp):
            out["health_path"] = hp
        else:
            errs.append("[app] health_path inválido (deve começar com / e ter só letras, números e ._~/%-)")
    for sec, key, dest, rx in (("test", "image", "test_image", IMAGE), ("test", "command", "test_command", None),
                               ("build", "context", "context_dir", None), ("build", "dockerfile", "dockerfile", None)):
        v = g(sec, key)
        if v is None:
            continue
        v = str(v)
        if rx and not rx.match(v):
            errs.append(f"[{sec}] {key} inválido")
        elif key in ("context", "dockerfile") and not _relpath(v):
            errs.append(f"[{sec}] {key} deve ser um caminho relativo dentro do repositório")
        elif len(v) > 500 or "\n" in v and key != "command":
            errs.append(f"[{sec}] {key} muito longo ou com quebra de linha")
        else:
            out[dest] = v
    rel = g("release", "command")
    if rel is not None:
        rel = str(rel).strip()
        if not rel or len(rel) > 500 or "\n" in rel:
            errs.append("[release] command vazio, muito longo ou com quebra de linha")
        else:
            out["release_command"] = rel
    mem, cpus = g("resources", "memory"), g("resources", "cpus")
    if mem is not None:
        if re.match(r"^\d+[mg]$", str(mem)):
            out["memory"] = str(mem)
        else:
            errs.append("[resources] memory: ex. 512m ou 1g")
    if cpus is not None:
        try:
            float(cpus)
            out["cpus"] = str(cpus)
        except (TypeError, ValueError):
            errs.append("[resources] cpus inválido")
    envtbl = data.get("env", {})
    if isinstance(envtbl, dict) and envtbl:
        clean = {}
        for k, v in envtbl.items():
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", k):
                errs.append(f"[env] nome inválido: {k}")
            elif not isinstance(v, (str, int, float, bool)) or "\n" in str(v) or len(str(v)) > 500:
                errs.append(f"[env] valor inválido em {k}")
            else:
                clean[k] = str(v).lower() if isinstance(v, bool) else str(v)
        out["repo_env"] = json.dumps(clean)
    elif "env" in data and not isinstance(envtbl, dict):
        errs.append("[env] deve ser uma tabela")
    pol = g("security", "policy")
    if pol is not None:
        if pol in ("basic", "standard", "strict"):
            out["_security_policy"] = pol
        else:
            errs.append("[security] policy deve ser basic, standard ou strict")
    rt = data.get("runtime")
    if isinstance(rt, dict) and rt:
        out["_runtime"] = {k: rt[k] for k in rt if k in KNOWN["runtime"]}
    for sec, key, dest in (("security", "trivy", "trivy"), ("security", "trivy_block", "trivy_block"), ("deploy", "approval", "require_approval"), ("deploy", "backup", "backup_before_deploy"), ("deploy", "require_ci", "require_ci")):
        v = g(sec, key)
        if v is not None:
            if isinstance(v, bool):
                out[dest] = int(v)
            else:
                errs.append(f"[{sec}] {key} deve ser true ou false")
    stages = data.get("stage", [])
    if not isinstance(stages, list):
        errs.append("[[stage]] deve ser uma lista de tabelas")
        stages = []
    norm, e2 = normalize_stages(stages)
    errs.extend(e2)
    if errs:
        raise ConfigError("; ".join(errs))
    if norm:
        out["stages"] = norm
    return out


def normalize_stages(stages) -> tuple[list[Any], list[Any]]:
    """Valida a lista de estágios extras (de opsteira.toml ou da tela). Devolve (lista normalizada, erros)."""
    errs = []
    if len(stages) > MAX_STAGES:
        errs.append(f"no máximo {MAX_STAGES} estágios extras")
    seen, norm = set(), []
    for i, st in enumerate(stages[:MAX_STAGES], 1):
        if not isinstance(st, dict):
            errs.append(f"[[stage]] #{i} inválido")
            continue
        for k in st:
            if k not in {"name", "image", "command", "allow_failure"}:
                errs.append(f"[[stage]] #{i}: chave desconhecida {k}")
        name, img, cmd = str(st.get("name", "")), str(st.get("image", "")), str(st.get("command", ""))
        if not NAME.match(name):
            errs.append(f"[[stage]] #{i}: name inválido (minúsculas, números, espaço, _ e -)")
        elif name in seen or name in {"source", "preflight", "scan", "test", "build", "security", "ci", "approval", "backup", "release", "candidate", "deploy", "smoke", "verify"}:
            errs.append(f"[[stage]] #{i}: nome repetido ou reservado: {name}")
        if not IMAGE.match(img):
            errs.append(f"[[stage]] #{i}: image inválida")
        if not cmd or len(cmd) > 500:
            errs.append(f"[[stage]] #{i}: command vazio ou muito longo")
        seen.add(name)
        norm.append({"name": name, "image": img, "command": cmd, "allow_failure": bool(st.get("allow_failure", False))})
    return norm, errs
