"""Dependências declaradas nos arquivos de trava (lockfiles) e a lista de materiais (SBOM CycloneDX)."""
import json
import re
import time
import tomllib
from pathlib import Path
from typing import Any

from .code import read_text, walk
from .policy import finding


# ----------------------------------------------------------------------------- SCA: lockfiles
def _purl(eco, name, ver) -> str:
    t = {"npm": "npm", "PyPI": "pypi", "Go": "golang", "RubyGems": "gem", "Packagist": "composer", "crates.io": "cargo"}[eco]
    n = name.lower().replace("_", "-") if eco == "PyPI" else name
    n = n.replace("@", "%40", 1) if n.startswith("@") else n
    return f"pkg:{t}/{n}@{ver}"


def comp(eco, name, ver, dev=False, src="") -> dict[str, Any]:
    return {"eco": eco, "name": name, "version": ver, "dev": dev, "src": src, "purl": _purl(eco, name, ver)}


def _json(p):
    try:
        return json.loads(read_text(p) or "{}")
    except ValueError:
        return {}


def parse_package_lock(p, rel) -> list[Any]:
    d, out = _json(p), []
    if isinstance(d.get("packages"), dict):
        for k, v in d["packages"].items():
            if k and isinstance(v, dict) and v.get("version") and "node_modules/" in k:
                out.append(comp("npm", k.rsplit("node_modules/", 1)[1], v["version"], bool(v.get("dev")), rel))
    else:
        def rec(deps) -> None:
            for n, v in (deps or {}).items():
                if isinstance(v, dict) and v.get("version") and re.match(r"^\d", str(v["version"])):
                    out.append(comp("npm", n, v["version"], bool(v.get("dev")), rel))
                    rec(v.get("dependencies"))
        rec(d.get("dependencies"))
    return out


def parse_yarn_lock(p, rel) -> list[Any]:
    out, name = [], None
    for line in read_text(p).splitlines():
        if line and not line.startswith((" ", "#")) and line.rstrip().endswith(":"):
            m = re.match(r'^"?((?:@[^/@\s"]+/)?[^@\s"]+)@', line)
            name = m.group(1) if m else None
        elif name and (m := re.match(r'^\s+version:?\s+"?([^"\s]+)"?', line)):
            out.append(comp("npm", name, m.group(1), False, rel))
            name = None
    return out


def parse_pnpm_lock(p, rel) -> list[Any]:
    out = []
    for line in read_text(p).splitlines():
        m = re.match(r"^\s{2}'?/?((?:@[^/@\s']+/)?[^@/\s'(]+)[@/](\d[^:'(\s]*)", line)
        if m:
            out.append(comp("npm", m.group(1), m.group(2), False, rel))
    return out


def parse_requirements(p, rel) -> tuple[list[Any], list[Any]]:
    out, hyg = [], []
    for ln, line in enumerate(read_text(p).splitlines(), 1):
        s = line.split("#", 1)[0].strip()
        if not s or s.startswith(("-", "--")):
            continue
        if re.match(r"^(git\+|https?://|\.{0,2}/|file:)", s) or " @ " in s:
            hyg.append(finding("sca", "SCA-URLDEP", "medium", f"{rel}:{ln}", f"{rel}:{ln}", "dependência vinda de URL/caminho/Git (sem versão verificável)", "publique num índice e fixe a versão"))
            continue
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*==\s*([A-Za-z0-9._+!-]+)", s.split(";")[0])
        if m:
            out.append(comp("PyPI", m.group(1), m.group(3), False, rel))
        elif re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*", s):
            hyg.append(finding("sca", "SCA-UNPINNED", "low", f"{rel}:{ln}", f"{rel}:{ln}", f"dependência sem versão fixa: {s[:60]}", "fixe com == (pip-compile/uv lock)"))
    return out, hyg


def parse_toml_lock(p, rel, eco) -> list[Any]:
    try:
        d = tomllib.loads(read_text(p))
    except tomllib.TOMLDecodeError:
        return []
    return [comp(eco, x["name"], x["version"], False, rel) for x in d.get("package", []) if isinstance(x, dict) and x.get("name") and x.get("version") and x.get("source", "registry") is not None]


def parse_pipfile_lock(p, rel) -> list[Any]:
    d, out = _json(p), []
    for sect, dev in (("default", False), ("develop", True)):
        for n, v in (d.get(sect) or {}).items():
            if isinstance(v, dict) and str(v.get("version", "")).startswith("=="):
                out.append(comp("PyPI", n, v["version"][2:], dev, rel))
    return out


def parse_composer_lock(p, rel) -> list[Any]:
    d, out = _json(p), []
    for sect, dev in (("packages", False), ("packages-dev", True)):
        for v in d.get(sect) or []:
            if isinstance(v, dict) and v.get("name") and v.get("version"):
                out.append(comp("Packagist", v["name"], str(v["version"]).lstrip("v"), dev, rel))
    return out


def parse_go_mod(p, rel) -> list[Any]:
    out, inblock = [], False
    for line in read_text(p).splitlines():
        s = line.split("//", 1)[0].strip()
        if s.startswith("require ("):
            inblock = True
        elif inblock and s == ")":
            inblock = False
        else:
            m = re.match(r"^(?:require\s+)?([^\s]+)\s+(v[0-9][^\s]*)$", s) if (inblock or s.startswith("require ")) else None
            if m:
                out.append(comp("Go", m.group(1), m.group(2).replace("+incompatible", ""), False, rel))
    return out


def parse_gemfile_lock(p, rel) -> list[Any]:
    out, spec = [], False
    for line in read_text(p).splitlines():
        if line.strip() == "specs:":
            spec = True
        elif spec and (m := re.match(r"^    ([A-Za-z0-9_.-]+) \((\d[^)]*)\)$", line)):
            out.append(comp("RubyGems", m.group(1), m.group(2), False, rel))
        elif spec and line and not line.startswith(" "):
            spec = False
    return out


def scan_dependencies(root: Path) -> tuple[list[Any], Any, list[Any]]:
    """→ (componentes, achados de higiene, avisos). Lê os lockfiles conhecidos; sem lockfile, só higiene."""
    comps, hyg, notes = [], [], []
    names = {}
    for p in walk(root, exts={"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Cargo.lock", "Pipfile.lock", "composer.lock", "go.mod", "Gemfile.lock",
                              "package.json", "pyproject.toml", "Cargo.toml", "composer.json", "Gemfile", "go.sum", "bun.lockb", "pom.xml", "build.gradle", "build.gradle.kts"}
                  | {".txt"}, max_size=8_000_000):
        n = p.name
        rel = str(p.relative_to(root))
        d = p.parent
        names.setdefault(d, set()).add(n)
        if n in ("package-lock.json", "npm-shrinkwrap.json"):
            comps += parse_package_lock(p, rel)
        elif n == "yarn.lock":
            comps += parse_yarn_lock(p, rel)
        elif n == "pnpm-lock.yaml":
            comps += parse_pnpm_lock(p, rel)
        elif re.match(r"^requirements[A-Za-z0-9._-]*\.txt$", n):
            c, h = parse_requirements(p, rel)
            comps += c
            hyg += h
        elif n in ("poetry.lock", "uv.lock"):
            comps += parse_toml_lock(p, rel, "PyPI")
        elif n == "Cargo.lock":
            comps += parse_toml_lock(p, rel, "crates.io")
        elif n == "Pipfile.lock":
            comps += parse_pipfile_lock(p, rel)
        elif n == "composer.lock":
            comps += parse_composer_lock(p, rel)
        elif n == "go.mod":
            comps += parse_go_mod(p, rel)
        elif n == "Gemfile.lock":
            comps += parse_gemfile_lock(p, rel)
        elif n == "package.json":
            d_ = _json(p)
            for sect in ("dependencies", "devDependencies", "optionalDependencies"):
                for dep, rng in (d_.get(sect) or {}).items():
                    r = str(rng)
                    if re.match(r"^(git\+|git://|github:|https?://|file:)", r) or r in ("*", "latest", ""):
                        hyg.append(finding("sca", "SCA-URLDEP", "medium", f"{rel}:{dep}", rel, f"{dep}: versão '{r}' não é verificável", "fixe uma versão publicada", {"dev": sect == "devDependencies"}))
        elif n in ("pom.xml", "build.gradle", "build.gradle.kts"):
            notes.append(f"{rel}: Maven/Gradle não são analisados pelo SCA embutido (use Trivy/OSV-Scanner)")
    for d, files in names.items():
        rel = str(d.relative_to(root)) or "."
        if "package.json" in files and not files & {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb"}:
            hyg.append(finding("sca", "SCA-NOLOCK", "medium", rel + "/package.json", rel, "package.json sem lockfile: as versões instaladas mudam a cada build", "faça commit do package-lock.json (npm ci)"))
        if "pyproject.toml" in files and not files & {"poetry.lock", "uv.lock", "Pipfile.lock"} and not any(re.match(r"^requirements.*\.txt$", f) for f in files):
            hyg.append(finding("sca", "SCA-NOLOCK", "low", rel + "/pyproject.toml", rel, "pyproject.toml sem lockfile", "use poetry.lock/uv.lock ou requirements com versões fixas"))
        if "go.mod" in files and "go.sum" not in files:
            hyg.append(finding("sca", "SCA-NOLOCK", "low", rel + "/go.mod", rel, "go.mod sem go.sum", "faça commit do go.sum"))
        if "Cargo.toml" in files and "Cargo.lock" not in files:
            hyg.append(finding("sca", "SCA-NOLOCK", "low", rel + "/Cargo.toml", rel, "Cargo.toml sem Cargo.lock", "faça commit do Cargo.lock"))
    seen, uniq = set(), []
    for c in comps:
        k = (c["eco"], c["name"], c["version"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq, hyg, notes


# ----------------------------------------------------------------------------- SBOM (CycloneDX 1.5)
def build_sbom(components, name, version, tool="opsteira-panel") -> dict[str, Any]:
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "metadata": {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tools": [{"name": tool}],
            "component": {"type": "application", "name": name, "version": version}},
            "components": [{"type": "library", "name": c["name"], "version": c["version"], "purl": c["purl"], "scope": "optional" if c.get("dev") else "required"} for c in components]}
