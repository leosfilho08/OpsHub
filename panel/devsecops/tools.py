"""Ferramentas externas opcionais: Gitleaks e Semgrep."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from .policy import finding


# ----------------------------------------------------------------------------- ferramentas externas (opcionais)
def run_tool(cmd, cwd=None, timeout=300, which=shutil.which, runner=None):
    """Executa a ferramenta se estiver no PATH. → (stdout|None, motivo)."""
    if not which(cmd[0]):
        return None, f"{cmd[0]} não instalado"
    try:
        p = (runner or subprocess.run)(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return None, f"{cmd[0]} falhou: {type(e).__name__}"
    return p.stdout, ""


def external_scans(repo: Path, which=shutil.which, runner=None):
    """Trivy fs (vulnerabilidades + segredos), Gitleaks (segredos, inclui histórico) e Semgrep (SAST), se instalados → (achados, linhas de log)."""
    out, log = [], []
    so, why = run_tool(["trivy", "fs", "--quiet", "--format", "json", "--scanners", "vuln,secret", "--skip-dirs", ".git", str(repo)], which=which, runner=runner)
    if so is None:
        log.append(f"Trivy fs: {why}")
    else:
        try:
            for r in json.loads(so or "{}").get("Results", []):
                for v in r.get("Vulnerabilities") or []:
                    sev = {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "LOW": "low"}.get(v.get("Severity", ""), "medium")
                    out.append(finding("sca", v.get("VulnerabilityID", "?"), sev, f"{v.get('PkgName')}@{v.get('InstalledVersion')}", r.get("Target", ""), f"{v.get('PkgName')} {v.get('InstalledVersion')}: {v.get('Title') or v.get('VulnerabilityID')}",
                                       f"atualize para {v['FixedVersion']}" if v.get("FixedVersion") else "", {"tool": "trivy", "fixed": [v["FixedVersion"]] if v.get("FixedVersion") else []}))
                for s in r.get("Secrets") or []:
                    out.append(finding("secrets", s.get("RuleID", "trivy-secret"), "high", r.get("Target", "?"), f"{r.get('Target')}:{s.get('StartLine')}", f"possível segredo ({s.get('Title') or s.get('RuleID')})", "remova e troque a credencial", {"tool": "trivy"}))
            log.append("Trivy fs: ok")
        except ValueError:
            log.append("Trivy fs: saída ilegível")
    so, why = run_tool(["gitleaks", "detect", "--source", str(repo), "--report-format", "json", "--report-path", "/dev/stdout", "--no-banner", "--redact", "--exit-code", "0"], which=which, runner=runner)
    if so is None:
        log.append(f"Gitleaks: {why}")
    else:
        try:
            for r in json.loads(so or "[]"):
                out.append(finding("history" if r.get("Commit") else "secrets", r.get("RuleID", "gitleaks"), "high", r.get("File", "?"), f"{r.get('File')}:{r.get('StartLine')}", f"possível segredo ({r.get('Description') or r.get('RuleID')}), commit {str(r.get('Commit', ''))[:10]}",
                                   "remova, troque a credencial e reescreva o histórico se necessário", {"tool": "gitleaks"}))
            log.append("Gitleaks: ok")
        except ValueError:
            log.append("Gitleaks: saída ilegível")
    so, why = run_tool(["semgrep", "scan", "--config", "p/default", "--metrics=off", "--json", "--quiet", str(repo)], which=which, runner=runner)
    if so is None:
        log.append(f"Semgrep: {why}")
    else:
        try:
            for r in json.loads(so or "{}").get("results", []):
                sev = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}.get((r.get("extra") or {}).get("severity", ""), "medium")
                rel = os.path.relpath(r.get("path", ""), repo)
                out.append(finding("sast", str(r.get("check_id", "semgrep")).split(".")[-1], sev, rel, f"{rel}:{(r.get('start') or {}).get('line')}", (r.get("extra") or {}).get("message", "")[:200], "", {"tool": "semgrep"}))
            log.append("Semgrep: ok")
        except ValueError:
            log.append("Semgrep: saída ilegível")
    return out, log
