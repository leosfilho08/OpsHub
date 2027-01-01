"""Vulnerabilidades conhecidas das dependências, consultadas na base pública OSV."""
import json
import math
import urllib.request
from typing import Any

from .. import security
from .policy import finding


# ----------------------------------------------------------------------------- SCA: base de vulnerabilidades (OSV)
def cvss3_score(vector):
    """Nota base CVSS v3.x a partir do vetor; None se não for v3."""
    m = dict(x.split(":") for x in vector.split("/")[1:] if ":" in x) if vector.startswith("CVSS:3") else None
    if not m:
        return None
    try:
        av, ac, ui, s = {"N": .85, "A": .62, "L": .55, "P": .2}[m["AV"]], {"L": .77, "H": .44}[m["AC"]], {"N": .85, "R": .62}[m["UI"]], m["S"]
        pr = {"N": .85, "L": .62 if s == "U" else .68, "H": .27 if s == "U" else .5}[m["PR"]]
        cia = [{"H": .56, "L": .22, "N": 0}[m[k]] for k in "CIA"]
    except KeyError:
        return None
    iss = 1 - (1 - cia[0]) * (1 - cia[1]) * (1 - cia[2])
    imp = 6.42 * iss if s == "U" else 7.52 * (iss - .029) - 3.25 * (iss - .02) ** 15
    ex = 8.22 * av * ac * pr * ui
    if imp <= 0:
        return 0.0
    raw = min(imp + ex, 10) if s == "U" else min(1.08 * (imp + ex), 10)
    return math.ceil(raw * 10 - 1e-9) / 10


def severity_of(vuln):
    db = (vuln.get("database_specific") or {}).get("severity")
    if isinstance(db, str) and db.upper() in ("CRITICAL", "HIGH", "MODERATE", "MEDIUM", "LOW"):
        return {"MODERATE": "medium", "MEDIUM": "medium"}.get(db.upper(), db.lower())
    for s in vuln.get("severity") or []:
        sc = cvss3_score(str(s.get("score", "")))
        if sc is not None:
            return "critical" if sc >= 9 else "high" if sc >= 7 else "medium" if sc >= 4 else "low"
    return "unknown"


def fixed_versions(vuln, name) -> list[Any]:
    fx = []
    for a in vuln.get("affected") or []:
        if (a.get("package") or {}).get("name", "").lower() != name.lower():
            continue
        for r in a.get("ranges") or []:
            fx += [e["fixed"] for e in r.get("events", []) if "fixed" in e]
    return sorted(set(fx))


def http_transport(method, url, body=None, timeout=15):
    req = urllib.request.Request(security.http_only(url), data=json.dumps(body).encode() if body is not None else None, method=method, headers={"Content-Type": "application/json", "User-Agent": "Opsteira/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310 (host fixo: api.osv.dev)
        return json.loads(r.read(8_000_000).decode())


OSV = "https://api.osv.dev/v1"


def osv_lookup(components, transport=http_transport, cache=None, max_details=150) -> tuple[list[Any], str]:
    """→ (achados SCA, aviso). `transport(method,url,body)` e `cache` (dict-like id→vuln) são injetáveis."""
    comps = [c for c in components if c["version"]]
    if not comps:
        return [], ""
    try:
        hits = {}
        for i in range(0, len(comps), 500):
            chunk = comps[i:i + 500]
            res = transport("POST", f"{OSV}/querybatch", {"queries": [{"package": {"name": c["name"], "ecosystem": c["eco"]}, "version": c["version"]} for c in chunk]})
            for c, r in zip(chunk, res.get("results", [])):
                ids = [v["id"] for v in (r or {}).get("vulns", [])]
                if ids:
                    hits[(c["eco"], c["name"], c["version"])] = (c, ids)
        details, n = {}, 0
        for _, ids in hits.values():
            for vid in ids:
                if vid in details:
                    continue
                if cache is not None and vid in cache:
                    details[vid] = cache[vid]
                elif n < max_details:
                    n += 1
                    try:
                        details[vid] = transport("GET", f"{OSV}/vulns/{vid}")
                        if cache is not None:
                            cache[vid] = details[vid]
                    except Exception:  # noqa: BLE001
                        details[vid] = {"id": vid}
                else:
                    details[vid] = {"id": vid}
        out = []
        for c, ids in hits.values():
            for vid in ids:
                v = details.get(vid, {"id": vid})
                alias = next((a for a in v.get("aliases", []) if a.startswith("CVE-")), vid)
                sev = severity_of(v)
                fx = fixed_versions(v, c["name"])
                out.append(finding("sca", alias, "medium" if sev == "unknown" else sev, f"{c['name']}@{c['version']}", c["src"],
                                   f"{c['name']} {c['version']}: {v.get('summary') or alias}" + ("" if sev != "unknown" else " (severidade desconhecida)"),
                                   ("atualize para " + " / ".join(fx[:3])) if fx else "sem correção publicada: avalie trocar a biblioteca", {"dev": c["dev"], "fixed": fx, "vuln": vid}))
        return out, ""
    except Exception as e:  # noqa: BLE001
        return [], f"consulta OSV indisponível ({type(e).__name__}); só as regras de higiene foram aplicadas"
