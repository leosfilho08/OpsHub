"""Leitura do repositório: arquivos, padrões inseguros no código (SAST) e segredos no histórico do Git."""
import os
import re
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .. import gitops, legacy, security
from .policy import finding

# ----------------------------------------------------------------------------- arquivos do repositório
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "vendor", "dist", "build", "target", ".next", ".tox", "site-packages", "bower_components"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "e2e", "fixtures", "testdata", "mocks"}
TEST_FILE = re.compile(r"(^test_.*\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Test\.java$)")


def walk(root: Path, exts=None, skip_tests=False, max_files=6000, max_size=400_000) -> Iterator[Any]:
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
PY, JS, SH = (".py",), (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), (".sh", ".bash", "Dockerfile", ".dockerfile")


def _r(rid, exts, rx, sev, cwe, msg, fix, flags=0, neg=None) -> dict[str, Any]:
    return {"id": rid, "exts": set(exts), "rx": re.compile(rx, flags), "sev": sev, "cwe": cwe, "msg": msg, "fix": fix, "neg": re.compile(neg) if neg else None}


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
INLINE_IGNORE = re.compile(rf"(nosec|nosemgrep|({legacy.NAME}|{legacy.OLD})-ignore|noqa:\s*S\d+|eslint-disable-line\s+security)", re.I)


def scan_sast(root: Path, allow_inline_ignore=True, max_findings=200) -> tuple[list[Any], int]:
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
def scan_history(repo: Path, patterns, max_commits=400, max_bytes=30_000_000, timeout=120) -> tuple[list[Any], str]:
    """Procura padrões de segredo em linhas ADICIONADAS por qualquer commit. Nunca devolve o valor, só tipo/arquivo/commit."""
    cmd = ["git", *gitops.SAFE, "-C", str(repo), "log", "--all", "-p", "-U0", "--no-color", "--no-ext-diff", f"--max-count={max_commits}", "--format=@@@%H"]
    try:
        p: Any = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="ignore", env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "/tmp"), "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        return [], "git indisponível"
    seen, sha, path, total, t0 = {}, "", "", 0, time.time()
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
                    if m and not security.is_placeholder(m.group(0)) and not security.is_example(label, path):
                        k = (label, path)
                        if k not in seen:
                            seen[k] = {"type": label, "file": path, "commit": sha[:10]}
    finally:
        p.stdout.close()
        p.wait()
    return list(seen.values()), ""


SKIP_EXT_HISTORY = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ico", ".lock", ".svg", ".md", ".rst"}
