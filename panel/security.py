"""Senhas, tokens, perfis de acesso e verificações de segurança do código."""
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path

ROLES = {"viewer": 1, "dev": 2, "admin": 3}


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(calc.hex(), dk)
    except Exception:
        return False


def new_token() -> tuple[str, str]:
    t = secrets.token_urlsafe(32)
    return t, hashlib.sha256(t.encode()).hexdigest()


def token_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def check_password_policy(pw: str) -> str | None:
    if len(pw) < 10:
        return "a senha precisa ter pelo menos 10 caracteres"
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)):
        return "use letras maiúsculas, minúsculas e números"
    return None


def verify_github_signature(secret: str, body: bytes, header: str) -> bool:
    if not secret or not header.startswith("sha256="):
        return False
    calc = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(calc, header)


class LoginLimiter:
    """Bloqueia por 15 min depois de 5 falhas (usuário+IP). Em memória."""

    def __init__(self, limit=5, window=900):
        self.limit, self.window, self.fails = limit, window, {}

    def blocked(self, key) -> bool:
        now = time.time()
        self.fails[key] = [t for t in self.fails.get(key, []) if now - t < self.window]
        return len(self.fails[key]) >= self.limit

    def fail(self, key):
        self.fails.setdefault(key, []).append(time.time())

    def ok(self, key):
        self.fails.pop(key, None)


# ----------------------------------------------------------- varredura de código
SECRET_PATTERNS = [
    ("Chave de acesso AWS", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Chave privada", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("Token do GitHub", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("Token do Slack", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Senha fixa no código", re.compile(r"""(?i)\b(?:password|passwd|senha|secret|api[_-]?key)\b\s*[:=]\s*["'][^"'\s]{8,}["']""")),
]
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "vendor", "dist", "build"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ico", ".lock"}


def scan_secrets(root: Path, limit_files=3000):
    findings, n = [], 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            p = Path(dirpath) / f
            if p.suffix.lower() in SKIP_EXT or f in {"package-lock.json"}:
                continue
            n += 1
            if n > limit_files:
                return findings
            try:
                if p.stat().st_size > 512_000:
                    continue
                text = p.read_text(errors="ignore")
            except OSError:
                continue
            for label, rx in SECRET_PATTERNS:
                m = rx.search(text)
                if m:
                    line = text.count("\n", 0, m.start()) + 1
                    findings.append({"file": str(p.relative_to(root)), "line": line, "type": label})
    return findings


def lint_dockerfile(path: Path):
    """Boas práticas: usuário não-root, HEALTHCHECK, base sem tag 'latest'."""
    issues = []
    try:
        lines = [l.strip() for l in path.read_text(errors="ignore").splitlines() if l.strip() and not l.strip().startswith("#")]
    except OSError:
        return [("erro", f"Dockerfile não encontrado em {path.name}")]
    users = [l for l in lines if l.upper().startswith("USER ")]
    if not users or users[-1].split(None, 1)[1].strip() in ("root", "0"):
        issues.append(("aviso", "container roda como root (adicione USER não-root)"))
    if not any(l.upper().startswith("HEALTHCHECK") for l in lines):
        issues.append(("aviso", "sem HEALTHCHECK no Dockerfile"))
    for l in lines:
        if l.upper().startswith("FROM "):
            img = l.split()[1]
            if img != "scratch" and (":" not in img or img.endswith(":latest")) and not img.startswith("$"):
                issues.append(("aviso", f"imagem base sem versão fixa: {img}"))
    return issues
