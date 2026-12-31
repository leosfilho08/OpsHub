"""Ferramentas externas opcionais: Trivy (código), Gitleaks e Semgrep.

Regra de ouro: "ok" só quando a ferramenta terminou e disse o que analisou. Se ela falhou, o log diz que NÃO verificou, porque uma
varredura que não rodou é igual a um código limpo para quem só vê a lista de achados."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .. import halt
from .policy import finding

FAILED = "⚠"          # começo das linhas de log de uma ferramenta instalada que não conseguiu verificar
SEVERITY = {"CRITICAL": "critical", "HIGH": "high", "ERROR": "high", "MEDIUM": "medium", "WARNING": "medium", "LOW": "low", "INFO": "low"}


class ToolFailed(Exception):
    pass


def _last_line(text):
    return ((text or "").strip().splitlines() or ["sem detalhes"])[-1].strip()[:200]


def _run(cmd, runner, ok=(0,), timeout=300, env=None):
    try:
        p = (runner or halt.run)(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise ToolFailed(f"passou de {timeout} segundos") from None
    except OSError as e:
        raise ToolFailed(str(e)) from None
    if p.returncode not in ok:
        raise ToolFailed(_last_line(p.stderr or p.stdout))
    return p


def _json(text, what):
    try:
        data = json.loads(text)
    except ValueError:
        raise ToolFailed("saída ilegível") from None
    if not isinstance(data, what):
        raise ToolFailed("saída em formato desconhecido")
    return data


def trivy(repo, runner=None) -> list[Any]:
    """Vulnerabilidades das dependências e segredos nos arquivos."""
    out = []
    data = _json(_run(["trivy", "fs", "--quiet", "--format", "json", "--scanners", "vuln,secret", "--skip-dirs", ".git", str(repo)], runner).stdout, dict)
    for r in data.get("Results") or []:
        for v in r.get("Vulnerabilities") or []:
            out.append(finding("sca", v.get("VulnerabilityID", "?"), SEVERITY.get(v.get("Severity", ""), "medium"), f"{v.get('PkgName')}@{v.get('InstalledVersion')}", r.get("Target", ""),
                               f"{v.get('PkgName')} {v.get('InstalledVersion')}: {v.get('Title') or v.get('VulnerabilityID')}",
                               f"atualize para {v['FixedVersion']}" if v.get("FixedVersion") else "", {"tool": "trivy", "fixed": [v["FixedVersion"]] if v.get("FixedVersion") else []}))
        for s in r.get("Secrets") or []:
            out.append(finding("secrets", s.get("RuleID", "trivy-secret"), "high", r.get("Target", "?"), f"{r.get('Target')}:{s.get('StartLine')}", f"possível segredo ({s.get('Title') or s.get('RuleID')})", "remova e troque a credencial", {"tool": "trivy"}))
    return out


def _gitleaks_report(repo, runner, extra):
    # num arquivo comum: com /dev/stdout a versão 8.30 termina bem e não escreve nada
    with tempfile.TemporaryDirectory(prefix="tb-gitleaks-") as d:
        report = Path(d) / "r.json"
        _run(["gitleaks", "detect", "--source", str(repo), *extra, "--report-format", "json", "--report-path", str(report), "--no-banner", "--redact", "--exit-code", "0"], runner)
        if not report.is_file():
            raise ToolFailed("terminou sem gravar o relatório")
        return _json(report.read_text(errors="replace").strip() or "null", (list, type(None))) or []


def gitleaks(repo, runner=None) -> list[Any]:
    """Segredos nos arquivos de agora e no histórico. O que ainda está no código não é repetido como achado do histórico."""
    out, current = [], set()
    for r in _gitleaks_report(repo, runner, ["--no-git"]):
        file, rule = os.path.relpath(r.get("File") or "?", repo) if os.path.isabs(r.get("File") or "") else r.get("File") or "?", r.get("RuleID") or "gitleaks"
        if file.split(os.sep)[0] == ".git":
            continue
        current.add((file, rule))
        out.append(finding("secrets", rule, "high", file, f"{file}:{r.get('StartLine')}", f"possível segredo ({r.get('Description') or rule})", "remova do código, troque a credencial e use variáveis de ambiente", {"tool": "gitleaks"}))
    if (Path(repo) / ".git").exists():
        for r in _gitleaks_report(repo, runner, []):
            file, rule = r.get("File") or "?", r.get("RuleID") or "gitleaks"
            if (file, rule) not in current:
                out.append(finding("history", rule, "high", file, f"{file}:{r.get('StartLine')} (commit {str(r.get('Commit') or '')[:10]})", f"segredo no HISTÓRICO do Git ({r.get('Description') or rule})",
                                   "troque a credencial (ela já vazou) e, se quiser, reescreva o histórico (git filter-repo)", {"tool": "gitleaks"}))
    return out


def _rules_reachable(config) -> None:
    """Sem acesso ao site das regras o Semgrep insiste por mais de um minuto e termina calado: melhor saber antes."""
    try:
        urllib.request.urlopen(f"https://semgrep.dev/c/{config}", timeout=10).close()
    except urllib.error.HTTPError:
        pass            # o site respondeu; quem julga a resposta é o próprio Semgrep
    except OSError as e:
        raise ToolFailed(f"sem acesso a semgrep.dev, de onde vêm as regras ({getattr(e, 'reason', e)}). Para usar regras locais, defina PANEL_SEMGREP_CONFIG") from None


def semgrep(repo, runner=None) -> list[Any]:
    """Código inseguro. As regras vêm de semgrep.dev a cada varredura; PANEL_SEMGREP_CONFIG aponta para um arquivo ou pasta de regras local."""
    config = os.environ.get("PANEL_SEMGREP_CONFIG") or "p/default"
    if runner is None and config.startswith(("p/", "r/")):
        _rules_reachable(config)
    # a conferência de versão nova deixa o programa preso depois de terminar quando a rede não chega ao site deles
    p = _run(["semgrep", "scan", "--config", config, "--metrics=off", "--disable-version-check", "--json", "--quiet", str(repo)], runner, ok=(0, 1, 2, 7), env={"SEMGREP_ENABLE_VERSION_CHECK": "0"})
    if not p.stdout.strip():
        raise ToolFailed(f"não carregou as regras ({config}): {_last_line(p.stderr)}")
    data = _json(p.stdout, dict)
    if p.returncode not in (0, 1):
        errors = [str(e.get("message") or e.get("type")) for e in data.get("errors") or []]
        raise ToolFailed(f"regras {config}: {_last_line(errors[0] if errors else p.stderr)}")
    out = []
    for r in data.get("results") or []:
        extra, rel = r.get("extra") or {}, os.path.relpath(r.get("path", ""), repo)
        out.append(finding("sast", str(r.get("check_id", "semgrep")).split(".")[-1], SEVERITY.get(extra.get("severity", ""), "medium"), rel, f"{rel}:{(r.get('start') or {}).get('line')}", str(extra.get("message", ""))[:200], "", {"tool": "semgrep"}))
    return out


TOOLS = (("Trivy fs", "trivy", trivy), ("Gitleaks", "gitleaks", gitleaks), ("Semgrep", "semgrep", semgrep))


def external_scans(repo: Path, which=shutil.which, runner=None) -> tuple[Any, list[Any]]:
    """Roda as ferramentas que estiverem instaladas → (achados, linhas de log)."""
    out, log = [], []
    for label, program, scan in TOOLS:
        if not which(program):
            log.append(f"{label}: {program} não instalado")
            continue
        try:
            found = scan(repo, runner)
        except ToolFailed as e:
            log.append(f"{FAILED} {label} NÃO verificou o código: {e}")
            continue
        out += found
        log.append(f"{label}: ok, {len(found)} achado(s)")
    return out, log


def _secret_place(f):
    """Onde está o segredo, igual para qualquer ferramenta: (arquivo, linha) no código, (arquivo, commit) no histórico."""
    if f["cat"] == "secrets":
        return f["loc"]
    commit = re.search(r"\(commit ([0-9a-f]{7})", f["loc"])
    return (f["subject"], commit.group(1)) if f["cat"] == "history" and commit else None


def drop_repeated_secrets(known, extra) -> list[Any]:
    """Tira de `extra` o segredo que outra ferramenta já apontou no mesmo lugar: um problema é um achado e, se for aceito, uma exceção."""
    seen, out = {_secret_place(f) for f in known}, []
    for f in extra:
        place = _secret_place(f)
        if place is None or place not in seen:
            out.append(f)
            seen.add(place)
    return out
