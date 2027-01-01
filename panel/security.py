"""Senhas, tokens, perfis de acesso e verificações de segurança do código."""
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

ROLES = {"viewer": 1, "dev": 2, "admin": 3}


ROUNDS = 600_000              # o que a OWASP recomenda para PBKDF2-HMAC-SHA256
OLD_ROUNDS = 200_000          # senhas guardadas antes não dizem o número: pbkdf2$sal$resumo


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ROUNDS)
    return f"pbkdf2${ROUNDS}${salt.hex()}${dk.hex()}"


def _parts(stored: str) -> tuple[int, str, str]:
    _, *rest = stored.split("$")
    rounds, salt, dk = rest if len(rest) == 3 else (str(OLD_ROUNDS), *rest)
    return int(rounds), salt, dk


def needs_rehash(stored: str) -> bool:
    return _parts(stored)[0] < ROUNDS


def verify_password(pw: str, stored: str) -> bool:
    try:
        rounds, salt, dk = _parts(stored)
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), rounds)
        return hmac.compare_digest(calc.hex(), dk)
    except Exception:
        return False


def new_token() -> tuple[str, str]:
    t = secrets.token_urlsafe(32)
    return t, hashlib.sha256(t.encode()).hexdigest()


def token_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


COMMON_PASSWORDS = frozenset("""password senha123 12345678 123456789 1234567890 qwertyuiop qwerty123 abc12345 admin123 admin1234 administrator
password1 password123 passw0rd p@ssw0rd letmein123 welcome123 iloveyou1 mudar123 senha1234 brasil123 brasil2020 brasil2024 123mudar
q1w2e3r4 1q2w3e4r 1q2w3e4r5t asdfghjkl zxcvbnm123 trocar123 teste1234 changeme1 changeme123 opsteira1 opsteira123""".split())
POLICY_DEFAULT = {"min_length": 10, "require_symbol": False, "block_common": True, "block_username": False}


def normalize_policy(d) -> dict:
    d = d if isinstance(d, dict) else {}
    try:
        n = int(d.get("min_length", POLICY_DEFAULT["min_length"]))
    except (TypeError, ValueError):
        n = POLICY_DEFAULT["min_length"]
    return {"min_length": max(8, min(n, 64)), "require_symbol": bool(d.get("require_symbol", False)), "block_common": bool(d.get("block_common", True)), "block_username": bool(d.get("block_username", False))}


def check_password_policy(pw: str, policy=None, username: str = "") -> str | None:
    p = normalize_policy(policy)
    if len(pw) < p["min_length"]:
        return f"a senha precisa ter pelo menos {p['min_length']} caracteres"
    if not (re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)):
        return "use letras maiúsculas, minúsculas e números"
    if p["require_symbol"] and not re.search(r"[^A-Za-z0-9]", pw):
        return "inclua pelo menos um símbolo (por exemplo ! @ # - _)"
    if p["block_common"]:
        low = pw.lower()
        if low in COMMON_PASSWORDS:
            return "essa senha é muito comum e fácil de adivinhar; escolha outra"
        if len(set(low)) <= 3:
            return "a senha tem caracteres repetidos demais"
    if p["block_username"] and len(username) >= 3 and username.lower() in pw.lower():
        return "a senha não pode conter o nome do usuário"
    return None


def verify_github_signature(secret: str, body: bytes, header: str) -> bool:
    if not secret or not header.startswith("sha256="):
        return False
    calc = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(calc.encode(), header.encode(errors="replace"))


def verify_gitlab_token(secret: str, header: str) -> bool:
    """O GitLab envia o segredo do webhook em X-Gitlab-Token (sem HMAC): compara em tempo constante."""
    if not secret or not header:
        return False
    return hmac.compare_digest(secret.encode(), header.encode(errors="replace"))


# ----------------------------------------------------------- 2FA (TOTP, RFC 6238)
import base64 as _b64
import ipaddress
import struct


def totp_new_secret() -> str:
    return _b64.b32encode(os.urandom(20)).decode().rstrip("=")


def _hotp(secret: str, counter: int, digits=6) -> str:
    key = _b64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 15
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def totp_now(secret: str, t=None, step=30) -> str:
    return _hotp(secret, int((t if t is not None else time.time()) // step))


def totp_verify(secret: str, code: str, t=None, window=1, last=0, step=30):
    """Devolve o contador aceito (para impedir reutilização do mesmo código) ou None."""
    code = re.sub(r"\s", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", code):
        return None
    now = int((t if t is not None else time.time()) // step)
    for c in range(now - window, now + window + 1):
        if c > last and hmac.compare_digest(_hotp(secret, c), code):
            return c
    return None


def new_recovery_codes(n=10) -> list[str]:
    return [secrets.token_hex(3) + "-" + secrets.token_hex(3) for _ in range(n)]


def recovery_hash(code: str) -> str:
    return hashlib.sha256(re.sub(r"[^0-9a-f]", "", code.lower()).encode()).hexdigest()


def parse_nets(text: str) -> list[Any]:
    nets = []
    for part in re.split(r"[,\s]+", text or ""):
        if part:
            try:
                nets.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                pass
    return nets


def real_ip(peer: str, xff: str, nets) -> str:
    """IP do cliente: só confia em X-Forwarded-For quando a conexão vem de um proxy confiável."""
    try:
        p = ipaddress.ip_address(peer)
    except ValueError:
        return peer
    if not any(p in n for n in nets):
        return peer
    for hop in reversed([x.strip() for x in (xff or "").split(",") if x.strip()]):
        try:
            h = ipaddress.ip_address(hop)
        except ValueError:
            break
        if not any(h in n for n in nets):
            return str(h)
    return peer


class RateLimiter:
    """Janela deslizante em memória: no máximo `limit` eventos por `window` segundos para cada chave."""

    def __init__(self, limit, window=60) -> None:
        self.limit, self.window, self.hits, self._n = limit, window, {}, 0

    def hit(self, key) -> bool:
        now = time.time()
        q = [t for t in self.hits.get(key, ()) if now - t < self.window]
        ok = len(q) < self.limit
        if ok:
            q.append(now)
        self.hits[key] = q
        self._n += 1
        if self._n % 2000 == 0:   # limpeza ocasional
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.window]:
                self.hits.pop(k, None)
        return ok


class LoginLimiter:
    """Bloqueia por 15 min depois de 5 falhas (usuário+IP). Em memória."""

    def __init__(self, limit=5, window=900) -> None:
        self.limit, self.window, self.fails = limit, window, {}

    def blocked(self, key) -> bool:
        now = time.time()
        self.fails[key] = [t for t in self.fails.get(key, []) if now - t < self.window]
        return len(self.fails[key]) >= self.limit

    def fail(self, key) -> None:
        self.fails.setdefault(key, []).append(time.time())

    def ok(self, key) -> None:
        self.fails.pop(key, None)


# ----------------------------------------------------------- varredura de código
SECRET_PATTERNS = [
    ("Chave de acesso AWS", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Chave privada", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("Token do GitHub", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("Token do GitLab", re.compile(r"gl(?:pat|dt|rt|oas|ft|cbt|imt)-[A-Za-z0-9_-]{20,}(?:\.[0-9a-z]{2}\.[0-9a-z]{9})?")),
    ("Token do Slack", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Chave de API do Google", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("Chave secreta do Stripe", re.compile(r"sk_live_[0-9a-zA-Z]{24,}")),
    ("URL de banco com senha", re.compile(r"""(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqps?)://[^:\s/@'"]+:[^@\s'"]{4,}@[^\s'"]+""")),
    ("Senha fixa no código", re.compile(r"""(?i)\b(?:password|passwd|senha|secret|api[_-]?key)\b\s*[:=]\s*["'][^"'\s]{8,}["']""")),
]
PLACEHOLDER = re.compile(r"(?i)(change[-_ ]?me|example|exemplo|placeholder|your[-_ ]|<[^>]+>|\$\{|\{\{|xxxx|\*{4}|dummy|sample|password123|senha123|todo|fixme)")


# valores que todo projeto usa na máquina de quem programa: postgres:postgres@, user:password@…
COMMON = re.compile(r"(?i)://(?:([^:/@\s]+):\1|[^:/@\s]*:(?:password|passwd|postgres|mysql|root|secret|senha|admin|teste?|pass|guest|1234\d*))@")
SAME = re.compile(r"(\w)\1{11}")          # ghp_aaaaaaaaaaaa: ninguém tem uma chave assim
EXAMPLE_FILE = re.compile(r"(?i)(?:^|[._-])(?:example|exemplo|sample|template|dist)(?:[._-]|$)")
GUESSED = {"URL de banco com senha", "Senha fixa no código"}         # reconhecidos pelo jeito da linha; os outros têm formato próprio e são sempre de verdade


def is_placeholder(text: str) -> bool:
    return bool(PLACEHOLDER.search(text) or COMMON.search(text) or SAME.search(text))


def is_example(label, path) -> bool:
    """Um arquivo de exemplo (.env.example) mostra o formato do valor, não o valor. Uma chave de formato conhecido vale mesmo ali."""
    return label in GUESSED and bool(EXAMPLE_FILE.search(Path(path).name))


SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "vendor", "dist", "build"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ico", ".lock", ".md", ".rst"}
SKIP_NAMES = {"package-lock.json"}


def scan_secrets(root: Path, limit_files=3000) -> list[Any]:
    findings, n = [], 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            p = Path(dirpath) / f
            if p.suffix.lower() in SKIP_EXT or f in SKIP_NAMES:
                continue
            n += 1
            if n > limit_files:
                return findings
            try:
                if p.is_symlink() or p.stat().st_size > 512_000:
                    continue
                text = p.read_text(errors="ignore")
            except OSError:
                continue
            for label, rx in SECRET_PATTERNS:
                for m in rx.finditer(text):
                    if is_placeholder(m.group(0)) or is_example(label, f):
                        continue
                    line = text.count("\n", 0, m.start()) + 1
                    findings.append({"file": str(p.relative_to(root)), "line": line, "type": label})
                    break
    return findings


def lint_dockerfile(path: Path) -> list[Any]:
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


def http_only(url):
    """Só http(s): impede file://, ftp:// ou qualquer esquema estranho em chamadas de saída (urlopen aceitaria)."""
    if not isinstance(url, str) or not re.match(r"^https?://[^\s]+$", url, re.I):
        raise ValueError("URL inválida: só http(s) é permitido")
    return url


SESSION_COOKIE = "tb_session"


def csrf_for(token) -> str:
    """Token anti-CSRF derivado do token da sessão (o navegador só o conhece pelo corpo do login; o cookie HttpOnly continua inacessível ao JavaScript)."""
    return hashlib.sha256(("tb-csrf:" + str(token)).encode()).hexdigest()[:40]


def cookie_value(header, name=SESSION_COOKIE):
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name and re.fullmatch(r"[A-Za-z0-9_\-]{16,200}", v or ""):
            return v
    return ""
