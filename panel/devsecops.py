"""DevSecOps "shift-left": análise do código-fonte ANTES do build (segredos no código e no histórico, SAST, SCA), política de imagens,
SBOM e avaliação de achados contra a política e as exceções (waivers). Só biblioteca padrão; ferramentas externas (Trivy, Gitleaks, Semgrep)
são usadas quando instaladas e sempre somam, nunca substituem, a análise embutida.

Limites honestos: o SAST embutido é por padrões (regex), não por fluxo de dados: pega o óbvio e não substitui Semgrep/CodeQL.
O SCA consulta a base pública OSV (api.osv.dev) quando há rede; sem rede só aplica as regras de higiene de dependências.
"""
import fnmatch
import json
import math
import os
import re
import shutil
import subprocess
import time
import tomllib
import urllib.request
from pathlib import Path

from . import security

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


def normalize_runtime(rt):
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


def merge_runtime(base, extra):
    """Soma de endurecimentos: o segundo só pode ADICIONAR restrições ao primeiro."""
    out = dict(base)
    out["read_only"] = bool(base["read_only"] or extra["read_only"])
    out["network_isolation"] = bool(base["network_isolation"] or extra["network_isolation"])
    out["tmpfs"] = sorted(set(base["tmpfs"]) | set(extra["tmpfs"]))
    for k in ("seccomp", "apparmor", "user"):
        out[k] = extra[k] or base[k]
    out["pids_limit"] = min(base["pids_limit"], extra["pids_limit"])
    return out


def normalize_policy(d, for_app=False):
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


def resolve_policy(glob, app=None, repo_preset=None):
    """Política efetiva = preset + exceções explícitas do administrador. O preset da aplicação (se não for 'inherit') substitui o global.
    O terabits.toml só pode ESCOLHER um preset mais rígido, nunca afrouxar."""
    g = glob or normalize_policy({})
    preset = g["preset"] if not app or app["preset"] == "inherit" else app["preset"]
    notes = []
    if repo_preset:
        if PRESET_ORDER.index(repo_preset) > PRESET_ORDER.index(preset):
            preset = repo_preset
        elif PRESET_ORDER.index(repo_preset) < PRESET_ORDER.index(preset):
            notes.append(f"terabits.toml pede o preset '{repo_preset}', mais frouxo que '{preset}': ignorado (o repositório só pode endurecer a política)")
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
def finding(cat, rule, sev, subject, loc, msg, fix="", extra=None):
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


def evaluate(findings, policy, waivers=(), app_id=None, now=None):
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


# ----------------------------------------------------------------------------- arquivos do repositório
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "vendor", "dist", "build", "target", ".next", ".tox", "site-packages", "bower_components"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "e2e", "fixtures", "testdata", "mocks"}
TEST_FILE = re.compile(r"(^test_.*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Test\.java$)")


def walk(root: Path, exts=None, skip_tests=False, max_files=6000, max_size=400_000):
    n = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (skip_tests and d.lower() in TEST_DIRS)]
        for f in files:
            if skip_tests and TEST_FILE.search(f):
                continue
            p = Path(dirpath) / f
            if exts is not None and p.suffix.lower() not in exts and f not in exts:
                continue
            try:
                if p.is_symlink() or p.stat().st_size > max_size:
                    continue
            except OSError:
                continue
            n += 1
            if n > max_files:
                return
            yield p


def read_text(p):
    try:
        return p.read_text(errors="ignore")
    except OSError:
        return ""


# ----------------------------------------------------------------------------- SAST (padrões)
def _r(rid, exts, rx, sev, cwe, msg, fix, flags=0, neg=None):
    return {"id": rid, "exts": set(exts), "rx": re.compile(rx, flags), "sev": sev, "cwe": cwe, "msg": msg, "fix": fix, "neg": re.compile(neg) if neg else None}


PY, JS, SH = (".py",), (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), (".sh", ".bash", "Dockerfile", ".dockerfile")
SAST_RULES = [
    _r("PY-EVAL", PY, r"(?<![\w.])(eval|exec)\s*\(", "high", "CWE-95", "eval/exec executa texto como código", "use ast.literal_eval ou uma tabela de funções permitidas"),
    _r("PY-SHELL", PY, r"subprocess\.\w+\([^)\n]*shell\s*=\s*True|os\.(system|popen)\(", "high", "CWE-78", "comando de shell (injeção de comando se houver entrada do usuário)", "passe uma lista de argumentos sem shell=True"),
    _r("PY-PICKLE", PY, r"\b(c?[Pp]ickle|dill|marshal|shelve)\.loads?\(", "high", "CWE-502", "desserialização insegura", "use JSON ou valide a origem dos dados"),
    _r("PY-YAML", PY, r"\byaml\.load\(", "high", "CWE-502", "yaml.load sem SafeLoader executa objetos Python", "use yaml.safe_load", neg=r"Safe(Loader|Dumper)"),
    _r("PY-TLS", PY, r"verify\s*=\s*False|_create_unverified_context|CERT_NONE", "high", "CWE-295", "validação de certificado TLS desligada", "remova verify=False e instale a CA correta"),
    _r("PY-DEBUG", PY, r"\.run\([^)\n]*debug\s*=\s*True", "medium", "CWE-489", "modo debug do Flask/Werkzeug ligado (console remoto)", "desligue o debug em produção"),
    _r("PY-HASH", PY, r"hashlib\.(md5|sha1)\(", "medium", "CWE-328", "hash fraco (MD5/SHA-1)", "use SHA-256+ (e bcrypt/argon2 para senhas)"),
    _r("PY-SQL", PY, r"\.execute\(\s*(f[\"'][^\"'\n]*\{|[\"'][^\"'\n]*[\"']\s*(%|\+|\.format))", "high", "CWE-89", "SQL montado com texto (injeção de SQL)", "use parâmetros: cursor.execute(sql, (valor,))"),
    _r("PY-TMP", PY, r"tempfile\.mktemp\(", "medium", "CWE-377", "mktemp tem condição de corrida", "use NamedTemporaryFile ou mkstemp"),
    _r("PY-JINJA", PY, r"autoescape\s*=\s*False", "high", "CWE-79", "autoescape desligado (XSS)", "mantenha autoescape=True"),
    _r("JS-EVAL", JS, r"(?<![\w.])eval\s*\(|new\s+Function\s*\(", "high", "CWE-95", "eval/new Function executa texto como código", "evite; use JSON.parse ou funções explícitas"),
    _r("JS-EXEC", JS, r"\b(exec|execSync)\s*\(\s*(`[^`\n]*\$\{|[^)\n]*\+\s*\w)", "high", "CWE-78", "comando de shell com texto montado (injeção de comando)", "use execFile/spawn com lista de argumentos"),
    _r("JS-XSS", JS, r"\.innerHTML\s*=|document\.write\(|dangerouslySetInnerHTML", "medium", "CWE-79", "HTML inserido sem escape (XSS)", "use textContent ou sanitize (DOMPurify)"),
    _r("JS-TLS", JS, r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0", "high", "CWE-295", "validação de certificado TLS desligada", "remova e instale a CA correta"),
    _r("JS-RANDOM", JS, r"Math\.random\(\)[^\n]*(token|secret|password|session|key)|(token|secret|password|session|key)[^\n]*Math\.random\(\)", "medium", "CWE-338", "Math.random não é seguro para segredos", "use crypto.randomBytes / crypto.randomUUID", re.I),
    _r("JAVA-EXEC", (".java",), r"Runtime\.getRuntime\(\)\.exec\(", "high", "CWE-78", "execução de comando externo", "use ProcessBuilder com lista de argumentos e valide a entrada"),
    _r("JAVA-DESER", (".java",), r"new\s+ObjectInputStream\(", "high", "CWE-502", "desserialização Java insegura", "evite ou use filtros de desserialização"),
    _r("JAVA-HASH", (".java",), r"MessageDigest\.getInstance\(\s*\"(MD5|SHA-?1)\"", "medium", "CWE-328", "hash fraco", "use SHA-256+"),
    _r("PHP-EVAL", (".php",), r"\beval\s*\(|\bunserialize\s*\(\s*\$|\b(shell_exec|passthru|system|exec)\s*\(\s*\$", "high", "CWE-94", "execução/desserialização de entrada não confiável", "evite; valide e use APIs seguras"),
    _r("GO-TLS", (".go",), r"InsecureSkipVerify\s*:\s*true", "high", "CWE-295", "validação de certificado TLS desligada", "remova InsecureSkipVerify"),
    _r("GO-SHELL", (".go",), r"exec\.Command\(\s*\"(sh|bash)\"\s*,\s*\"-c\"", "high", "CWE-78", "shell com texto montado", "chame o binário direto com argumentos"),
    _r("GO-HASH", (".go",), r"\b(md5|sha1)\.(New|Sum)\(", "medium", "CWE-328", "hash fraco", "use SHA-256+"),
    _r("RB-EVAL", (".rb",), r"\beval\(|\bsystem\([^)\n]*#\{|Marshal\.load|YAML\.load\(", "high", "CWE-94", "execução/desserialização insegura", "use YAML.safe_load e evite eval", neg=r"safe_load"),
    _r("SH-CURLSH", SH, r"(curl|wget)[^|\n]*\|\s*(sudo\s+)?(ba)?sh\b", "high", "CWE-494", "baixa e executa script sem verificar integridade", "baixe, confira o hash e só então execute"),
    _r("SH-CHMOD", SH, r"chmod\s+(-R\s+)?0?777\b", "medium", "CWE-732", "permissão 777", "use o mínimo necessário (755/644)"),
]
SAST_BY_EXT = {}
for _rule in SAST_RULES:
    for _e in _rule["exts"]:
        SAST_BY_EXT.setdefault(_e, []).append(_rule)
INLINE_IGNORE = re.compile(r"(nosec|nosemgrep|terabits-ignore|noqa:\s*S\d+|eslint-disable-line\s+security)", re.I)


def scan_sast(root: Path, allow_inline_ignore=True, max_findings=200):
    """→ (achados, nº ignorados por comentário). Ignora pastas de teste e dependências."""
    out, ignored = [], 0
    for p in walk(root, skip_tests=True):
        rules = SAST_BY_EXT.get(p.suffix.lower()) or SAST_BY_EXT.get(p.name) or []
        if not rules:
            continue
        rel = str(p.relative_to(root))
        for ln, line in enumerate(read_text(p).splitlines(), 1):
            if len(line) > 600 or line.lstrip().startswith(("#", "//", "*", "/*")):
                continue
            for r in rules:
                if r["rx"].search(line) and not (r["neg"] and r["neg"].search(line)):
                    if INLINE_IGNORE.search(line) and allow_inline_ignore:
                        ignored += 1
                        continue
                    out.append(finding("sast", r["id"], r["sev"], rel, f"{rel}:{ln}", f"{r['msg']} ({r['cwe']})", r["fix"], {"cwe": r["cwe"]}))
        if len(out) >= max_findings:
            break
    return out, ignored


# ----------------------------------------------------------------------------- segredos no histórico do Git
def scan_history(repo: Path, patterns, max_commits=400, max_bytes=30_000_000, timeout=120):
    """Procura padrões de segredo em linhas ADICIONADAS por qualquer commit. Nunca devolve o valor, só tipo/arquivo/commit."""
    cmd = ["git", "-C", str(repo), "log", "--all", "-p", "-U0", "--no-color", "--no-ext-diff", f"--max-count={max_commits}", "--format=@@@%H"]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="ignore", env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "/tmp"), "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        return [], "git indisponível"
    seen, out, sha, path, total, t0 = {}, [], "", "", 0, time.time()
    try:
        for line in p.stdout:
            total += len(line)
            if total > max_bytes or time.time() - t0 > timeout:
                p.kill()
                return list(seen.values()), "histórico lido só em parte (limite de tamanho/tempo)"
            if line.startswith("@@@"):
                sha = line[3:].strip()
            elif line.startswith("+++ "):
                path = line[4:].strip()[2:] if line[4:].startswith("b/") else line[4:].strip()
            elif line.startswith("+") and path and path != "/dev/null" and len(line) < 600:
                if Path(path).suffix.lower() in SKIP_EXT_HISTORY or any(part in SKIP_DIRS for part in Path(path).parts):
                    continue
                for label, rx in patterns:
                    m = rx.search(line)
                    if m and not security.is_placeholder(m.group(0)):
                        k = (label, path)
                        if k not in seen:
                            seen[k] = {"type": label, "file": path, "commit": sha[:10]}
    finally:
        p.stdout.close()
        p.wait()
    return list(seen.values()), ""


SKIP_EXT_HISTORY = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ico", ".lock", ".svg", ".md", ".rst"}


# ----------------------------------------------------------------------------- SCA: lockfiles
def _purl(eco, name, ver):
    t = {"npm": "npm", "PyPI": "pypi", "Go": "golang", "RubyGems": "gem", "Packagist": "composer", "crates.io": "cargo"}[eco]
    n = name.lower().replace("_", "-") if eco == "PyPI" else name
    n = n.replace("@", "%40", 1) if n.startswith("@") else n
    return f"pkg:{t}/{n}@{ver}"


def comp(eco, name, ver, dev=False, src=""):
    return {"eco": eco, "name": name, "version": ver, "dev": dev, "src": src, "purl": _purl(eco, name, ver)}


def _json(p):
    try:
        return json.loads(read_text(p) or "{}")
    except ValueError:
        return {}


def parse_package_lock(p, rel):
    d, out = _json(p), []
    if isinstance(d.get("packages"), dict):
        for k, v in d["packages"].items():
            if k and isinstance(v, dict) and v.get("version") and "node_modules/" in k:
                out.append(comp("npm", k.rsplit("node_modules/", 1)[1], v["version"], bool(v.get("dev")), rel))
    else:
        def rec(deps):
            for n, v in (deps or {}).items():
                if isinstance(v, dict) and v.get("version") and re.match(r"^\d", str(v["version"])):
                    out.append(comp("npm", n, v["version"], bool(v.get("dev")), rel))
                    rec(v.get("dependencies"))
        rec(d.get("dependencies"))
    return out


def parse_yarn_lock(p, rel):
    out, name = [], None
    for line in read_text(p).splitlines():
        if line and not line.startswith((" ", "#")) and line.rstrip().endswith(":"):
            m = re.match(r'^"?((?:@[^/@\s"]+/)?[^@\s"]+)@', line)
            name = m.group(1) if m else None
        elif name and (m := re.match(r'^\s+version:?\s+"?([^"\s]+)"?', line)):
            out.append(comp("npm", name, m.group(1), False, rel))
            name = None
    return out


def parse_pnpm_lock(p, rel):
    out = []
    for line in read_text(p).splitlines():
        m = re.match(r"^\s{2}'?/?((?:@[^/@\s']+/)?[^@/\s'(]+)[@/](\d[^:'(\s]*)", line)
        if m:
            out.append(comp("npm", m.group(1), m.group(2), False, rel))
    return out


def parse_requirements(p, rel):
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


def parse_toml_lock(p, rel, eco):
    try:
        d = tomllib.loads(read_text(p))
    except tomllib.TOMLDecodeError:
        return []
    return [comp(eco, x["name"], x["version"], False, rel) for x in d.get("package", []) if isinstance(x, dict) and x.get("name") and x.get("version") and x.get("source", "registry") is not None]


def parse_pipfile_lock(p, rel):
    d, out = _json(p), []
    for sect, dev in (("default", False), ("develop", True)):
        for n, v in (d.get(sect) or {}).items():
            if isinstance(v, dict) and str(v.get("version", "")).startswith("=="):
                out.append(comp("PyPI", n, v["version"][2:], dev, rel))
    return out


def parse_composer_lock(p, rel):
    d, out = _json(p), []
    for sect, dev in (("packages", False), ("packages-dev", True)):
        for v in d.get(sect) or []:
            if isinstance(v, dict) and v.get("name") and v.get("version"):
                out.append(comp("Packagist", v["name"], str(v["version"]).lstrip("v"), dev, rel))
    return out


def parse_go_mod(p, rel):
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


def parse_gemfile_lock(p, rel):
    out, spec = [], False
    for line in read_text(p).splitlines():
        if line.strip() == "specs:":
            spec = True
        elif spec and (m := re.match(r"^    ([A-Za-z0-9_.-]+) \((\d[^)]*)\)$", line)):
            out.append(comp("RubyGems", m.group(1), m.group(2), False, rel))
        elif spec and line and not line.startswith(" "):
            spec = False
    return out


def scan_dependencies(root: Path):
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


def fixed_versions(vuln, name):
    fx = []
    for a in vuln.get("affected") or []:
        if (a.get("package") or {}).get("name", "").lower() != name.lower():
            continue
        for r in a.get("ranges") or []:
            fx += [e["fixed"] for e in r.get("events", []) if "fixed" in e]
    return sorted(set(fx))


def http_transport(method, url, body=None, timeout=15):
    req = urllib.request.Request(security.http_only(url), data=json.dumps(body).encode() if body is not None else None, method=method, headers={"Content-Type": "application/json", "User-Agent": "TerabitsPanel/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310 (host fixo: api.osv.dev)
        return json.loads(r.read(8_000_000).decode())


OSV = "https://api.osv.dev/v1"


def osv_lookup(components, transport=http_transport, cache=None, max_details=150):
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


# ----------------------------------------------------------------------------- SBOM (CycloneDX 1.5)
def build_sbom(components, name, version, tool="terabits-panel"):
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "metadata": {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tools": [{"name": tool}],
            "component": {"type": "application", "name": name, "version": version}},
            "components": [{"type": "library", "name": c["name"], "version": c["version"], "purl": c["purl"], "scope": "optional" if c.get("dev") else "required"} for c in components]}


# ----------------------------------------------------------------------------- Dockerfile e referências de imagem
MUTABLE_TAGS = {"latest", "main", "master", "dev", "develop", "edge", "nightly", "rolling", "current", "stable", "head"}


def parse_ref(ref):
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


def is_mutable(p):
    return not p["digest"] and (not p["tag"] or p["tag"].lower() in MUTABLE_TAGS)


def registry_allowed(p, allow):
    if not allow:
        return True
    for pat in allow:
        pat = pat.lower()
        if "*" not in pat and "/" not in pat:
            pat += "/*"
        if fnmatch.fnmatchcase(p["name"].lower(), pat):
            return True
    return False


def dockerfile_refs(path: Path):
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


def analyze_dockerfile(path: Path, policy):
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
