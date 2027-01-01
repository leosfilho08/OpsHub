"""Política de segurança (presets, por aplicação e do repositório) e a avaliação dos achados contra ela e as exceções."""
import fnmatch
import re
import time
from typing import Any


SEV = ("critical", "high", "medium", "low", "info")
RANK = {s: i for i, s in enumerate(SEV)}
MODES = ("off", "warn", "block")
PRESET_ORDER = ("basic", "standard", "strict")
# ----------------------------------------------------------------------------- política
PRESETS = {
    "basic": {"secrets": "block", "history": "off", "sast": "off", "sca": "off", "dockerfile": "warn", "tags": "off", "pin_digest": "off", "sbom": False, "attest": "warn", "verify_signatures": "off",
              "sca_threshold": "critical", "sast_threshold": "high", "sca_online": True, "external_tools": True, "inline_ignore": True, "runtime_response": "alert", "secret_max_age_days": 0, "waiver_max_days": 90},
    "standard": {"secrets": "block", "history": "warn", "sast": "warn", "sca": "block", "dockerfile": "warn", "tags": "warn", "pin_digest": "off", "sbom": True, "attest": "block", "verify_signatures": "off",
                 "sca_threshold": "critical", "sast_threshold": "high", "sca_online": True, "external_tools": True, "inline_ignore": True, "runtime_response": "alert", "secret_max_age_days": 180, "waiver_max_days": 90},
    "strict": {"secrets": "block", "history": "block", "sast": "block", "sca": "block", "dockerfile": "block", "tags": "block", "pin_digest": "warn", "sbom": True, "attest": "block", "verify_signatures": "warn",
               "sca_threshold": "high", "sast_threshold": "high", "sca_online": True, "external_tools": True, "inline_ignore": False, "runtime_response": "quarantine", "secret_max_age_days": 90, "waiver_max_days": 30},
}
MODE_KEYS = ("secrets", "history", "sast", "sca", "dockerfile", "tags", "pin_digest", "attest", "verify_signatures")
BOOL_KEYS = ("sbom", "sca_online", "external_tools", "inline_ignore")
SEV_KEYS = ("sca_threshold", "sast_threshold")
INT_KEYS = {"secret_max_age_days": (0, 3650), "waiver_max_days": (1, 365)}
RUNTIME_DEFAULT = {"read_only": False, "tmpfs": [], "seccomp": "", "apparmor": "", "network_isolation": False, "user": "", "pids_limit": 512}
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
USER_RX = re.compile(r"^(\d{1,9}|[a-z_][a-z0-9_-]{0,31})(:(\d{1,9}|[a-z_][a-z0-9_-]{0,31}))?$")
TMPFS_RX = re.compile(r"^/[A-Za-z0-9._/-]{1,100}$")


class PolicyError(ValueError):
    pass


def normalize_runtime(rt) -> dict[str, Any]:
    rt = dict(rt or {})
    unknown = set(rt) - set(RUNTIME_DEFAULT)
    if unknown:
        raise PolicyError("opção de runtime desconhecida: " + ", ".join(sorted(unknown)))
    out = dict(RUNTIME_DEFAULT)
    out["read_only"] = bool(rt.get("read_only", False))
    out["network_isolation"] = bool(rt.get("network_isolation", False))
    tm = rt.get("tmpfs", [])
    if isinstance(tm, str):
        tm = [x.strip() for x in tm.split(",") if x.strip()]
    if not isinstance(tm, list) or len(tm) > 8 or any(not isinstance(x, str) or not TMPFS_RX.match(x) or ".." in x for x in tm):
        raise PolicyError("tmpfs: até 8 caminhos absolutos simples (ex.: /tmp, /var/cache)")
    out["tmpfs"] = tm
    for k in ("seccomp", "apparmor"):
        v = str(rt.get(k, "") or "")
        if v and (not NAME_RX.match(v) or v.lower() in ("unconfined", "privileged")):
            raise PolicyError(f"{k}: nome de perfil inválido (perfil 'unconfined' não é permitido)")
        out[k] = v
    u = str(rt.get("user", "") or "")
    if u and (not USER_RX.match(u) or u in ("0", "root", "0:0", "root:root")):
        raise PolicyError("user: use um usuário não-root (ex.: 10001:10001 ou app)")
    out["user"] = u
    try:
        pl = int(rt.get("pids_limit", 512))
    except (TypeError, ValueError):
        raise PolicyError("pids_limit inválido") from None
    if not 32 <= pl <= 32768:
        raise PolicyError("pids_limit entre 32 e 32768")
    out["pids_limit"] = pl
    return out


def merge_runtime(base, extra) -> dict[str, Any]:
    """Soma de endurecimentos: o segundo só pode ADICIONAR restrições ao primeiro."""
    out = dict(base)
    out["read_only"] = bool(base["read_only"] or extra["read_only"])
    out["network_isolation"] = bool(base["network_isolation"] or extra["network_isolation"])
    out["tmpfs"] = sorted(set(base["tmpfs"]) | set(extra["tmpfs"]))
    for k in ("seccomp", "apparmor", "user"):
        out[k] = extra[k] or base[k]
    out["pids_limit"] = min(base["pids_limit"], extra["pids_limit"])
    return out


def normalize_policy(d, for_app=False) -> dict[str, Any]:
    """Valida {preset, overrides, runtime} vindo da tela/API. Para uma aplicação, o preset pode ser 'inherit' (herda o global)."""
    d = dict(d or {})
    unknown = set(d) - {"preset", "overrides", "runtime", "registry_allow", "reason"}
    if unknown:
        raise PolicyError("campo desconhecido na política: " + ", ".join(sorted(unknown)))
    preset = d.get("preset") or ("inherit" if for_app else "standard")
    if preset not in PRESETS and not (for_app and preset == "inherit"):
        raise PolicyError("preset inválido (basic, standard ou strict" + (" ou inherit)" if for_app else ")"))
    ov = {}
    for k, v in (d.get("overrides") or {}).items():
        if k in MODE_KEYS:
            if v not in MODES:
                raise PolicyError(f"{k}: use off, warn ou block")
            ov[k] = v
        elif k in BOOL_KEYS:
            if not isinstance(v, bool):
                raise PolicyError(f"{k}: use true ou false")
            ov[k] = v
        elif k in SEV_KEYS:
            if v not in ("critical", "high", "medium"):
                raise PolicyError(f"{k}: critical, high ou medium")
            ov[k] = v
        elif k in INT_KEYS:
            lo, hi = INT_KEYS[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise PolicyError(f"{k}: número entre {lo} e {hi}")
            ov[k] = v
        elif k in ("runtime_response",):
            if v not in ("alert", "quarantine"):
                raise PolicyError("runtime_response: alert ou quarantine")
            ov[k] = v
        else:
            raise PolicyError(f"opção desconhecida: {k}")
    ra = d.get("registry_allow", [])
    if isinstance(ra, str):
        ra = [x.strip() for x in re.split(r"[,\s]+", ra) if x.strip()]
    if not isinstance(ra, list) or len(ra) > 30 or any(not re.match(r"^[A-Za-z0-9._/*:-]{1,200}$", str(x)) for x in ra):
        raise PolicyError("registry_allow: lista de registries/prefixos (ex.: ghcr.io/minha-org/*)")
    return {"preset": preset, "overrides": ov, "runtime": normalize_runtime(d.get("runtime")), "registry_allow": [str(x) for x in ra]}


def resolve_policy(glob, app=None, repo_preset=None) -> dict[str, Any]:
    """Política efetiva = preset + exceções explícitas do administrador. O preset da aplicação (se não for 'inherit') substitui o global.
    O opsteira.toml só pode ESCOLHER um preset mais rígido, nunca afrouxar."""
    g = glob or normalize_policy({})
    preset = g["preset"] if not app or app["preset"] == "inherit" else app["preset"]
    notes = []
    if repo_preset:
        if PRESET_ORDER.index(repo_preset) > PRESET_ORDER.index(preset):
            preset = repo_preset
        elif PRESET_ORDER.index(repo_preset) < PRESET_ORDER.index(preset):
            notes.append(f"opsteira.toml pede o preset '{repo_preset}', mais frouxo que '{preset}': ignorado (o repositório só pode endurecer a política)")
    eff = dict(PRESETS[preset])
    eff.update(g["overrides"])
    if app:
        eff.update(app["overrides"])
    eff["preset"] = preset
    eff["registry_allow"] = list((app or {}).get("registry_allow") or g["registry_allow"])
    eff["runtime"] = merge_runtime(g["runtime"], app["runtime"]) if app else dict(g["runtime"])
    eff["_notes"] = notes
    return eff


# ----------------------------------------------------------------------------- achados
def finding(cat, rule, sev, subject, loc, msg, fix="", extra=None) -> dict[str, Any]:
    f = {"cat": cat, "rule": rule, "sev": sev, "subject": subject, "loc": loc, "msg": msg, "fix": fix, "fp": f"{cat}:{rule}:{subject}"}
    if extra:
        f.update(extra)
    return f


def waiver_matches(w, fp, app_id, now):
    if w.get("revoked_at") or (w.get("expires_at") or 0) <= now:
        return False
    if w.get("app_id") not in (None, app_id):
        return False
    return fnmatch.fnmatchcase(fp, w["fingerprint"])


def evaluate(findings, policy, waivers=(), app_id=None, now=None) -> tuple[list[Any], list[Any], list[Any]]:
    """→ (bloqueantes, avisos, isentos). Bloqueia quando o modo da categoria é 'block' e a severidade alcança o limite."""
    now = now or time.time()
    blocking, warns, waived = [], [], []
    for f in findings:
        w = next((w for w in waivers if waiver_matches(w, f["fp"], app_id, now)), None)
        if w:
            waived.append(dict(f, waiver=w))
            continue
        mode = policy.get({"sast": "sast", "sca": "sca", "secrets": "secrets", "history": "history", "dockerfile": "dockerfile", "tags": "tags", "pin": "pin_digest"}.get(f["cat"], ""), "warn") if f["cat"] != "registry" else "block"
        thr = policy.get(f["cat"] + "_threshold", "low" if f["cat"] in ("secrets", "history", "dockerfile", "tags", "pin", "registry") else "high")
        if mode == "off":
            continue
        if f.get("dev"):
            warns.append(f)
        elif mode == "block" and RANK[f["sev"]] <= RANK[thr]:
            blocking.append(f)
        else:
            warns.append(f)
    key = lambda f: (RANK[f["sev"]], f["cat"], f["subject"])  # noqa: E731
    return sorted(blocking, key=key), sorted(warns, key=key), waived
