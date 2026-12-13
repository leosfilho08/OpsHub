"""Operações de git (CLI) para clonar, atualizar e extrair métricas de commits."""
import re
import subprocess
from pathlib import Path


class GitError(Exception):
    pass


def _run(args, cwd=None, timeout=180):
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           env={"GIT_TERMINAL_PROMPT": "0", "PATH": __import__("os").environ.get("PATH", ""), "HOME": __import__("os").environ.get("HOME", "/tmp")})
    except FileNotFoundError:
        raise GitError("git não está instalado")
    except subprocess.TimeoutExpired:
        raise GitError("git demorou demais (timeout)")
    if p.returncode != 0:
        raise GitError(_redact((p.stderr or p.stdout).strip())[:500])
    return p.stdout


def _redact(s: str) -> str:
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", s)


def redact_url(url: str) -> str:
    return _redact(url)


def validate_repo_url(url: str, allow_local: bool) -> str | None:
    if not url or url.startswith("-") or any(c in url for c in " \t\n\r;|&`$"):
        return "endereço do repositório inválido"
    if re.match(r"^(https://|http://|ssh://|git@)", url):
        return None
    if allow_local and (url.startswith("/") or url.startswith("file://")):
        return None
    return "use https://..., git@... (repositórios locais só com PANEL_ALLOW_LOCAL_REPOS=1)"


def auth_url(url: str, token: str) -> str:
    if token and url.startswith("https://") and "@" not in url:
        return url.replace("https://", f"https://x-access-token:{token}@", 1)
    return url


def sync(url: str, token: str, branch: str, dest: Path, ref: str | None = None) -> dict:
    """Clona/atualiza e faz checkout do branch (ou de um commit). Devolve sha, mensagem e autor."""
    full = auth_url(url, token)
    if not (dest / ".git").exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        _run(["clone", "--quiet", "--no-tags", full, str(dest)])
    else:
        _run(["remote", "set-url", "origin", full], cwd=dest)
        _run(["fetch", "--quiet", "--prune", "origin"], cwd=dest)
    target = ref or f"origin/{branch}"
    _run(["checkout", "--quiet", "--force", "--detach", target], cwd=dest)
    _run(["clean", "-fdq"], cwd=dest)
    out = _run(["log", "-1", "--pretty=%H%x1f%an%x1f%s"], cwd=dest).strip().split("\x1f")
    return {"sha": out[0], "author": out[1] if len(out) > 1 else "", "message": out[2] if len(out) > 2 else ""}


def remote_head(url: str, token: str, branch: str) -> str:
    out = _run(["ls-remote", auth_url(url, token), f"refs/heads/{branch}"], timeout=30).strip()
    return out.split()[0] if out else ""


def refresh(url: str, token: str, dest: Path) -> bool:
    """Atualiza o clone local (fetch) sem mexer na árvore de trabalho. False se não der (offline, sem clone)."""
    if not (dest / ".git").exists():
        return False
    try:
        _run(["remote", "set-url", "origin", auth_url(url, token)], cwd=dest)
        _run(["fetch", "--quiet", "--prune", "origin"], cwd=dest, timeout=60)
        return True
    except Exception:  # noqa: BLE001
        return False


def commits(dest: Path, days=30, limit=200, ref="HEAD"):
    if not (dest / ".git").exists():
        return []
    try:
        out = _run(["log", f"--since={days}.days", f"-n{limit}", ref, "--pretty=%H%x1f%an%x1f%aI%x1f%s"], cwd=dest)
    except Exception:  # noqa: BLE001
        out = _run(["log", f"--since={days}.days", f"-n{limit}", "HEAD", "--pretty=%H%x1f%an%x1f%aI%x1f%s"], cwd=dest)
    rows = []
    for line in out.splitlines():
        p = line.split("\x1f")
        if len(p) == 4:
            rows.append({"sha": p[0], "author": p[1], "date": p[2], "message": p[3]})
    return rows
