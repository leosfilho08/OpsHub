"""Referências de imagens e regras do Dockerfile."""
import fnmatch
import re
from pathlib import Path
from typing import Any

from .code import read_text
from .policy import finding

# ----------------------------------------------------------------------------- Dockerfile e referências de imagem
MUTABLE_TAGS = {"latest", "main", "master", "dev", "develop", "edge", "nightly", "rolling", "current", "stable", "head"}


def parse_ref(ref) -> dict[str, Any]:
    """'ghcr.io/org/app:1.2@sha256:…' → registry, repo, tag, digest."""
    digest = ""
    if "@" in ref:
        ref, digest = ref.split("@", 1)
    tag = ""
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        ref, tag = ref.rsplit(":", 1)
    parts = ref.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        reg, repo = parts[0], "/".join(parts[1:])
    else:
        reg, repo = "docker.io", ref
    if reg in ("index.docker.io", "registry-1.docker.io"):
        reg = "docker.io"
    if reg == "docker.io" and "/" not in repo:
        repo = "library/" + repo
    return {"registry": reg, "repo": repo, "tag": tag, "digest": digest, "name": f"{reg}/{repo}"}


def is_mutable(p) -> bool:
    return not p["digest"] and (not p["tag"] or p["tag"].lower() in MUTABLE_TAGS)


def registry_allowed(p, allow) -> bool:
    if not allow:
        return True
    for pat in allow:
        pat = pat.lower()
        if "*" not in pat and "/" not in pat:
            pat += "/*"
        if fnmatch.fnmatchcase(p["name"].lower(), pat):
            return True
    return False


def dockerfile_refs(path: Path) -> tuple[list[Any], list[Any]]:
    """→ ([{ref, line, parsed}], [avisos]). Resolve ARG com padrão; ignora estágios internos e 'scratch'."""
    text = read_text(path)
    lines, buf = [], ""
    for raw in text.splitlines():
        s = raw.rstrip()
        if s.endswith("\\"):
            buf += s[:-1] + " "
            continue
        lines.append(buf + s)
        buf = ""
    args, aliases, refs, notes = {}, set(), [], []
    for ln, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        up = s.upper()
        if up.startswith("ARG "):
            m = re.match(r"^ARG\s+([A-Za-z_][A-Za-z0-9_]*)(?:=(.*))?$", s, re.I)
            if m and m.group(2) is not None:
                args[m.group(1)] = m.group(2).strip().strip("\"'")
        elif up.startswith("FROM "):
            toks = [t for t in s.split()[1:] if not t.startswith("--")]
            if not toks:
                continue
            ref = toks[0]
            if len(toks) >= 3 and toks[1].upper() == "AS":
                alias = toks[2]
            else:
                alias = None
            res = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)", lambda m: args.get(m.group(1) or m.group(3), m.group(2) or ""), ref)
            if alias:
                aliases.add(alias.lower())
            if ref.lower() in aliases or res.lower() in aliases or res.lower() == "scratch":
                continue
            if not res or "$" in res:
                notes.append((ln, ref))
                continue
            refs.append({"ref": res, "line": ln, "parsed": parse_ref(res)})
    return refs, notes


def analyze_dockerfile(path: Path, policy) -> tuple[Any, list[Any]]:
    refs, notes = dockerfile_refs(path)
    out = []
    rel = path.name
    for r in refs:
        p = r["parsed"]
        loc = f"{rel}:{r['line']}"
        if is_mutable(p):
            out.append(finding("tags", "MUTABLE-TAG", "medium", r["ref"], loc, f"imagem base com tag mutável: {r['ref']} (pode mudar sem aviso)", "fixe uma versão (ex.: python:3.12.8-slim) ou o digest @sha256:…"))
        if not p["digest"]:
            out.append(finding("pin", "NO-DIGEST", "low", r["ref"], loc, f"imagem base sem digest: {r['ref']}", "fixe com @sha256:… para builds reproduzíveis"))
        if not registry_allowed(p, policy.get("registry_allow")):
            out.append(finding("registry", "REGISTRY-DENIED", "high", r["ref"], loc, f"registry não permitido pela política: {p['registry']}", "use um registry da lista permitida ou peça a inclusão ao administrador"))
    for ln, ref in notes:
        out.append(finding("dockerfile", "UNRESOLVED-FROM", "low", ref, f"{rel}:{ln}", f"não consegui resolver a imagem base ({ref}); a política de tags não foi aplicada a ela", "defina o ARG com um valor padrão"))
    text = read_text(path)
    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.upper().startswith(("RUN ", "CMD ")) and re.search(r"(curl|wget)[^|\n]*\|\s*(sudo\s+)?(ba)?sh\b", s):
            out.append(finding("dockerfile", "CURL-PIPE-SH", "high", f"{rel}:{ln}", f"{rel}:{ln}", "baixa e executa script sem verificar integridade", "baixe, confira o hash e só então execute"))
        if re.match(r"^ADD\s+https?://", s, re.I):
            out.append(finding("dockerfile", "ADD-URL", "medium", f"{rel}:{ln}", f"{rel}:{ln}", "ADD de URL remota (sem verificação)", "use curl + sha256sum -c, ou COPY de arquivo versionado"))
        if re.match(r"^(ENV|ARG)\s+\w*(PASSWORD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY)\w*[= ]\s*[^$\s=]{4,}", s, re.I):
            out.append(finding("dockerfile", "SECRET-IN-IMAGE", "high", f"{rel}:{ln}", f"{rel}:{ln}", "segredo gravado na imagem (fica no histórico das camadas)", "passe por variável de ambiente em tempo de execução"))
        if re.match(r"^EXPOSE\s+.*\b22\b", s, re.I):
            out.append(finding("dockerfile", "EXPOSE-SSH", "medium", f"{rel}:{ln}", f"{rel}:{ln}", "porta 22 exposta no container", "não rode SSH em containers; use docker exec/terminal do painel"))
        if re.search(r"\bsudo\b", s) and s.upper().startswith("RUN "):
            out.append(finding("dockerfile", "SUDO", "low", f"{rel}:{ln}", f"{rel}:{ln}", "uso de sudo no build", "rode como root no build e troque para USER não-root no final"))
    return refs, out
