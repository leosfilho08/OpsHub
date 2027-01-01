"""Código da pipeline: aponta a linha de cada erro e converte a Pipeline padrão entre os ajustes da tela e o TOML."""
import json
import re
import tomllib
from typing import Any

from . import publishwindow, repoconfig

# seção e chave no código → ajuste da Pipeline padrão. As seções que o opsteira.toml também tem são escritas do mesmo jeito
KEYS = {("deploy", "auto"): "auto_deploy", ("deploy", "window"): "deploy_window", ("test", "image"): "test_image", ("test", "command"): "test_command", ("security", "trivy"): "trivy", ("security", "trivy_block"): "trivy_block",
        ("deploy", "require_ci"): "require_ci", ("deploy", "approval"): "require_approval", ("deploy", "backup"): "backup_before_deploy", ("release", "command"): "release_command",
        ("deploy", "strategy"): "strategy", ("resources", "memory"): "memory", ("resources", "cpus"): "cpus"}
# ajuste → como ele se chama em [rules] locked
RULES = {"auto_deploy": "deploy.auto", "deploy_window": "deploy.window", "tests": "test", "custom_stages": "stage", "trivy": "security.trivy", "trivy_block": "security.trivy_block", "require_ci": "deploy.require_ci",
         "require_approval": "deploy.approval", "backup_before_deploy": "deploy.backup", "strategy": "deploy.strategy", "memory": "resources.memory", "cpus": "resources.cpus"}
ROLLOUT = {"steps": "% do tráfego em cada passo", "step_seconds": "segundos por passo", "probes": "requisições de teste por passo", "max_error_pct": "acima disso a publicação é cancelada",
           "max_latency_ms": "latência máxima (p95)", "hold_seconds": "observação final"}
ELSEWHERE = {"app": "a porta e o health check ficam em cada aplicação", "build": "a pasta e o Dockerfile ficam em cada aplicação", "env": "para variáveis usadas por várias aplicações, use Variáveis comuns",
             "runtime": "para valer em todas, use Regras de segurança"}


# ------------------------------------------------------------------ erros com a linha
def _find(lines, header, key, nth=1):
    """Linha (a partir de 1) da chave dentro da seção; sem a chave, a linha do título da seção."""
    seen, inside, title = 0, False, None
    for n, line in enumerate(lines, 1):
        t = line.strip()
        if t.startswith("["):
            inside = re.sub(r"\s", "", t.split("#")[0]) == header
            seen += inside
            inside = inside and seen == nth
            title = n if inside else title
        elif inside and key and re.match(rf"[\"']?{re.escape(key)}[\"']?\s*=", t):
            return n
    return title


def _line_of(text, message):
    m = re.search(r"\(at line (\d+)", message)
    if m:
        return int(m[1])
    lines = text.splitlines()
    if "(at end of document)" in message:
        return len(lines) or None
    m = re.match(r"\[\[stage\]\] #(\d+)", message)
    if m:
        key = re.search(r"\b(name|image|command)\b|chave desconhecida (\S+)", message)
        return _find(lines, "[[stage]]", key and (key[2] or key[1]), int(m[1]))
    m = re.match(r"(?:seção desconhecida )?\[(\w+)\](?: chave desconhecida:)?(?: ([\w-]+))?", message)
    return _find(lines, f"[{m[1]}]", m[2]) if m else None


def _plain(message):
    """Erro de sintaxe em português. O tomllib só fala inglês."""
    if "inválido: " not in message or not re.search(r"\(at (line|end)", message):
        return message
    if re.search(r"Cannot (overwrite|declare|redefine)|twice", message):
        return "esta chave ou seção já apareceu antes no código"
    if "Unescaped" in message or "Illegal character" in message or "Unterminated" in message:
        return "texto sem fechar aspas, ou com um caractere que precisa de aspas simples"
    if "Invalid value" in message:
        return 'valor inválido: texto vai entre aspas ("assim"), e liga ou desliga é true ou false'
    return "não consegui ler esta linha: o formato é chave = valor, dentro de uma [seção]"


def problems(text, error) -> list[Any]:
    out = []
    for message in (x.strip() for x in str(error).split("; ")):
        if message:
            out.append({"line": _line_of(text, message), "text": _plain(message)})
    return out


# ------------------------------------------------------------------ Pipeline padrão ↔ código
def parse_defaults(text, builtin) -> dict[Any, Any]:
    """Ajustes escritos no código. O que ele não diz vale o de fábrica."""
    if not text.strip():
        raise repoconfig.ConfigError("o código está vazio")
    data, errs = repoconfig.read(text), []
    extra: dict[str, Any] = {}
    for sec, why in ELSEWHERE.items():
        if sec in data:
            errs.append(f"[{sec}] não entra na Pipeline padrão: {why}")
            data.pop(sec)
    deploy, security, ro, rules = data.get("deploy"), data.get("security"), data.pop("rollout", {}), data.pop("rules", {})
    if not isinstance(rules, dict) or set(rules) - {"locked"} or not isinstance(rules.get("locked", []), list):
        errs.append('[rules] aceita só locked, uma lista como ["deploy.approval"]')
    else:
        keys = {name: key for key, name in RULES.items()}
        errs += [f"[rules] locked: {x} não existe (use " + ", ".join(keys) + ")" for x in rules.get("locked", []) if x not in keys]
        extra["locked"] = [k for k in RULES if RULES[k] in rules.get("locked", [])]
    valid = [s for s in repoconfig.KNOWN if s not in ELSEWHERE] + ["rollout", "rules", "stage"]
    errs += [f"seção desconhecida [{s}] (válidas: {', '.join(valid)})" for s in data if s not in valid]
    data = {s: v for s, v in data.items() if s in valid}
    if isinstance(security, dict) and "policy" in security:
        errs.append("[security] policy não entra na Pipeline padrão: para valer em todas, use Regras de segurança")
        security.pop("policy")
    if isinstance(deploy, dict):
        if "auto" in deploy:
            extra["auto_deploy"] = deploy.pop("auto")
            if not isinstance(extra["auto_deploy"], bool):
                errs.append("[deploy] auto deve ser true ou false")
        if "window" in deploy:
            try:
                extra["deploy_window"] = publishwindow.normalize(deploy.pop("window"))
            except ValueError as e:
                errs.append(f"[deploy] window: {e}")
        if "strategy" in deploy:
            extra["strategy"] = deploy.pop("strategy")
            if extra["strategy"] not in ("rolling", "canary", "bluegreen"):
                errs.append("[deploy] strategy deve ser rolling, canary ou bluegreen")
    if isinstance(ro, dict):
        errs += [f"[rollout] chave desconhecida: {k}" for k in ro if k not in ROLLOUT]
        good = {}
        for k in (k for k in ro if k in ROLLOUT):
            try:
                good[k] = repoconfig.rollout_value(k, ro[k])
            except ValueError as e:
                errs.append(f"[rollout] {k}: {str(e).split(': ', 1)[-1]}")
        extra["rollout"] = {**builtin["rollout"], **good}
    else:
        errs.append("[rollout] deve ser uma tabela")
    try:
        cfg = repoconfig.parse_data(data)
    except repoconfig.ConfigError as e:
        errs.append(str(e))
        cfg = {}
    if bool(cfg.get("test_image")) != bool(cfg.get("test_command")) and not any(e.startswith("[test]") or "; [test]" in e for e in errs):
        errs.append("[test] precisa de image e de command")
    if errs:
        raise repoconfig.ConfigError("; ".join(errs))
    cfg["custom_stages"] = cfg.pop("stages", [])
    out = {**builtin, **cfg, **extra}
    return {k: bool(v) if isinstance(builtin[k], bool) else v for k, v in out.items()}


def _t(v) -> str:
    return "true" if v is True else "false" if v is False else json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def write_defaults(v) -> str:
    """O código que produz exatamente estes ajustes, com uma explicação ao lado de cada um."""
    def row(key, value, note="") -> str:
        left = f"{key} = {_t(value)}"
        return f"{left:<28}# {note}" if note else left
    out = ["# Pipeline padrão: vale para todas as aplicações que seguem o padrão.", "# O que você apagar daqui volta ao valor de fábrica.", "",
           "[deploy]", row("auto", v["auto_deploy"], "publicar a cada commit"), row("window", v["deploy_window"], "dias e horas de publicar, como seg-sex 08:00-18:00; vazio = sempre"), row("require_ci", v["require_ci"], "esperar o CI do GitHub ou do GitLab"), row("approval", v["require_approval"], "esperar um administrador aprovar"),
           row("backup", v["backup_before_deploy"], "bancos e volumes, antes de publicar"), row("strategy", v["strategy"], "rolling, canary ou bluegreen"), ""]
    if v["strategy"] != "rolling" or v["rollout"] != repoconfig.ROLLOUT_DEFAULT:
        out += ["[rollout]", *(row(k, v["rollout"][k], note) for k, note in ROLLOUT.items()), ""]
    out += ["[security]", row("trivy", v["trivy"], "procurar vulnerabilidades na imagem"), row("trivy_block", v["trivy_block"], "vulnerabilidade crítica impede a publicação"), "",
            "[resources]", row("memory", v["memory"], "por réplica"), row("cpus", v["cpus"]), ""]
    if v["test_command"]:
        out += ["# Vale só nas aplicações que não têm teste próprio.", "[test]", row("image", v["test_image"]), row("command", v["test_command"]), ""]
    if v["release_command"]:
        out += ["# Roda antes de publicar, nas aplicações que não têm comando próprio.", "[release]", row("command", v["release_command"]), ""]
    if v["locked"]:
        out += ["# Regras obrigatórias: nenhuma aplicação muda sozinha.", "[rules]", row("locked", [RULES[k] for k in v["locked"]]), ""]
    for s in v["custom_stages"]:
        out += ["[[stage]]", row("name", s["name"]), row("image", s["image"]), row("command", s["command"]), *([row("allow_failure", True, "se falhar, avisa e segue")] if s.get("allow_failure") else []), ""]
    return "\n".join(out)
