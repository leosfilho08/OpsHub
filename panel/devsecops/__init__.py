"""DevSecOps "shift-left": análise do código-fonte ANTES do build (segredos no código e no histórico, SAST, SCA), política de imagens,
SBOM e avaliação de achados contra a política e as exceções (waivers). Só biblioteca padrão; ferramentas externas (Trivy, Gitleaks, Semgrep)
são usadas quando instaladas e sempre somam, nunca substituem, a análise embutida.

Limites honestos: o SAST embutido é por padrões (regex), não por fluxo de dados: pega o óbvio e não substitui Semgrep/CodeQL.
O SCA consulta a base pública OSV (api.osv.dev) quando há rede; sem rede só aplica as regras de higiene de dependências.
"""
from .code import scan_history, scan_sast
from .deps import build_sbom, comp, scan_dependencies
from .images import analyze_dockerfile, dockerfile_refs, is_mutable, parse_ref, registry_allowed
from .osv import cvss3_score, http_transport, osv_lookup, severity_of
from .policy import MODES, NAME_RX, PRESET_ORDER, PRESETS, RANK, RUNTIME_DEFAULT, SEV, PolicyError, evaluate, finding, merge_runtime, normalize_policy, normalize_runtime, resolve_policy, waiver_matches
from .tools import drop_repeated_secrets, external_scans

__all__ = ["drop_repeated_secrets", "MODES", "NAME_RX", "PRESETS", "PRESET_ORDER", "RANK", "RUNTIME_DEFAULT", "SEV", "PolicyError", "analyze_dockerfile", "build_sbom", "comp", "cvss3_score", "dockerfile_refs", "evaluate", "external_scans",
           "finding", "http_transport", "is_mutable", "merge_runtime", "normalize_policy", "normalize_runtime", "osv_lookup", "parse_ref", "registry_allowed", "resolve_policy",
           "scan_dependencies", "scan_history", "scan_sast", "severity_of", "waiver_matches"]
