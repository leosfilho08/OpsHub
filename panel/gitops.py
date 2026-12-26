"""Operações de git (CLI) para clonar, atualizar e extrair métricas de commits."""
import re
import subprocess
import tempfile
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
        return "endereço do repositório inválido: use um que comece com https:// ou git@, sem espaços"
    if re.match(r"^(https://|http://|ssh://|git@)", url):
        return None
    if allow_local and (url.startswith("/") or url.startswith("file://")):
        return None
    return "use um endereço que comece com https:// ou git@"


def auth_url(url: str, token: str) -> str:
    if token and url.startswith("https://") and "@" not in url:
        return url.replace("https://", f"https://x-access-token:{token}@", 1)
    return url


def create_repo(dest: Path, files: dict, message: str):
    """Cria um repositório local com os arquivos dados e um commit inicial."""
    dest.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        f = dest / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=OpsHub", "-c", "user.email=opshub@localhost", "commit", "-q", "-m", message]):
        _run(args, cwd=dest)


def _fetch(url: str, token: str, dest: Path, timeout=180):
    """O token só vale durante o download: guardado no .git/config, um teste ou uma etapa da pipeline poderia lê-lo."""
    _run(["remote", "set-url", "origin", auth_url(url, token)], cwd=dest)
    try:
        _run(["fetch", "--quiet", "--prune", "origin"], cwd=dest, timeout=timeout)
    finally:
        _run(["remote", "set-url", "origin", url], cwd=dest)


def sync(url: str, token: str, branch: str, dest: Path, ref: str | None = None) -> dict:
    """Clona/atualiza e faz checkout do branch (ou de um commit). Devolve sha, mensagem e autor."""
    if not (dest / ".git").exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        _run(["clone", "--quiet", "--no-tags", auth_url(url, token), str(dest)])
        _run(["remote", "set-url", "origin", url], cwd=dest)
    else:
        _fetch(url, token, dest)
    target = ref or f"origin/{branch}"
    _run(["checkout", "--quiet", "--force", "--detach", target], cwd=dest)
    _run(["clean", "-fdq"], cwd=dest)
    out = _run(["log", "-1", "--pretty=%H%x1f%an%x1f%s"], cwd=dest).strip().split("\x1f")
    return {"sha": out[0], "author": out[1] if len(out) > 1 else "", "message": out[2] if len(out) > 2 else ""}


def has_commit(dest: Path, sha: str) -> bool:
    if not (dest / ".git").exists() or not SHA_RE.match(sha or ""):
        return False
    try:
        _run(["cat-file", "-e", sha + "^{commit}"], cwd=dest, timeout=30)
        return True
    except GitError:
        return False


def ensure_commit(url: str, token: str, branch: str, dest: Path, sha: str) -> str:
    """Garante o commit no clone local, baixando se faltar, sem mexer na pasta de trabalho de um clone que já existe. Sem `sha`, vale o último da branch."""
    if sha and has_commit(dest, sha):
        return sha
    if (dest / ".git").exists():
        _fetch(url, token, dest)
    else:
        sync(url, token, branch, dest)
    return _run(["rev-parse", "--verify", (sha or f"origin/{branch}") + "^{commit}"], cwd=dest).strip()


def pack(dest: Path, sha: str, prefix: str):
    """Os arquivos de um commit num tar temporário, sem o histórico e sem o .git. Quem chama fecha o arquivo.
    A regra em info/attributes vale mais que a do repositório: sem ela, uma pasta marcada com `export-ignore` (comum em testes) ficaria de fora."""
    info = dest / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "attributes").write_text("* -export-ignore -export-subst\n")
    out = tempfile.TemporaryFile()
    p = subprocess.run(["git", "archive", "--format=tar", f"--prefix={prefix.strip('/')}/", sha], cwd=dest, stdout=out, stderr=subprocess.PIPE, timeout=180)
    if p.returncode != 0:
        out.close()
        raise GitError(p.stderr.decode(errors="replace").strip()[:300])
    return out


def remote_head(url: str, token: str, branch: str) -> str:
    out = _run(["ls-remote", auth_url(url, token), f"refs/heads/{branch}"], timeout=30).strip()
    return out.split()[0] if out else ""


def remote_branches(url: str, token: str):
    """(branch padrão, todas as branches) sem baixar o código."""
    default, names = "", []
    for line in _run(["ls-remote", "--symref", auth_url(url, token), "HEAD", "refs/heads/*"], timeout=30).splitlines():
        left, _, ref = line.partition("\t")
        if ref == "HEAD" and left.startswith("ref: refs/heads/"):
            default = left[len("ref: refs/heads/"):]
        elif ref.startswith("refs/heads/"):
            names.append(ref[len("refs/heads/"):])
    if default not in names:
        default = next((b for b in ("main", "master") if b in names), names[0] if names else "")
    return default, [default, *sorted(n for n in names if n != default)] if names else []


def clone_shallow(url: str, token: str, branch: str, dest: Path):
    """Só o último commit de uma branch, para olhar os arquivos."""
    _run(["clone", "--quiet", "--no-tags", "--depth", "1", "--single-branch", f"--branch={branch}", auth_url(url, token), str(dest)], timeout=90)


def refresh(url: str, token: str, dest: Path) -> bool:
    """Atualiza o clone local (fetch) sem mexer na árvore de trabalho. False se não der (offline, sem clone)."""
    if not (dest / ".git").exists():
        return False
    try:
        _fetch(url, token, dest, timeout=60)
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


# ------------------------------------------------------------------ histórico de commits
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
_RS, _US, _GS = "\x1e", "\x1f", "\x1d"
_FMT = _RS + _US.join(["%H", "%P", "%an", "%ae", "%at", "%cn", "%ce", "%ct", "%s", "%b"]) + _GS


def is_ancestor(dest: Path, old: str, new: str) -> bool:
    if not (dest / ".git").exists() or not SHA_RE.match(old or "") or not SHA_RE.match(new or ""):
        return False
    try:
        p = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=dest, capture_output=True, timeout=30,
                           env={"GIT_TERMINAL_PROMPT": "0", "PATH": __import__("os").environ.get("PATH", ""), "HOME": __import__("os").environ.get("HOME", "/tmp")})
        return p.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def history(dest: Path, rev: str, since: str | None = None, limit: int = 500, max_files=300) -> list[dict]:
    """Commits de `rev` (mais novos primeiro), opcionalmente só os depois de `since` (since..rev), com autor, mensagem e arquivos alterados."""
    if not (dest / ".git").exists():
        return []
    spec = f"{since}..{rev}" if since else rev
    out = _run(["log", f"--max-count={int(limit)}", "--no-renames", "--raw", "--numstat", "--no-color", f"--pretty=format:{_FMT}", spec, "--"], cwd=dest, timeout=240)
    rows = []
    for chunk in out.split(_RS):
        if not chunk.strip():
            continue
        head, _, rest = chunk.partition(_GS)
        f = head.split(_US)
        if len(f) < 10:
            continue
        status, stats = {}, {}
        for line in rest.splitlines():
            if line.startswith(":"):
                meta, _, path = line.partition("\t")
                status[path] = meta.split()[-1][:1] if meta.split() else "M"
            elif "\t" in line:
                a, d, path = (line.split("\t", 2) + ["", ""])[:3]
                stats[path] = (int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0, a == "-")
        files = [{"path": p, "status": status.get(p, "M"), "add": st[0], "del": st[1], "binary": st[2]} for p, st in stats.items()]
        for p in status:
            if p not in stats:
                files.append({"path": p, "status": status[p], "add": 0, "del": 0, "binary": False})
        rows.append({"sha": f[0], "parents": f[1].split(), "author_name": f[2], "author_email": f[3], "authored_at": float(f[4] or 0),
                     "committer_name": f[5], "committer_email": f[6], "committed_at": float(f[7] or 0), "subject": f[8], "body": f[9].strip(),
                     "files_count": len(files), "additions": sum(x["add"] for x in files), "deletions": sum(x["del"] for x in files), "files": files[:max_files]})
    return rows


def commit_patch(dest: Path, sha: str, max_bytes=200_000, max_lines=4000) -> dict:
    """Diff do commit (git show), limitado em tamanho. Exige o clone local; devolve {'patch','truncated'}."""
    if not SHA_RE.match(sha or ""):
        raise GitError("sha inválido")
    if not (dest / ".git").exists():
        raise GitError("clone local indisponível (faça um deploy ou sincronize o histórico)")
    out = _run(["show", "--no-color", "--no-renames", "--format=", "--patch", "--stat=120", sha, "--"], cwd=dest, timeout=60)
    lines = out.splitlines()
    truncated = len(lines) > max_lines or len(out) > max_bytes
    text = "\n".join(lines[:max_lines])[:max_bytes]
    return {"patch": text, "truncated": truncated}
