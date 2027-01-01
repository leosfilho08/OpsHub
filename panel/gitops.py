"""Operações de git (CLI) para clonar, atualizar e extrair métricas de commits."""
import http.client
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from . import halt


class GitError(Exception):
    pass


box: Any = None          # Toolbox (toolbox.py), ligada pelo painel quando o Docker é de verdade


class Public(str):
    """Endereço escolhido por alguém de uma organização. A cada conexão o painel confere de novo que o servidor é da internet (o nome pode ter
    passado a apontar para a rede interna) e não empresta as credenciais do Git que existirem neste computador."""


# Nada que esteja dentro de um repositório baixado pode mandar o git daqui executar um programa
SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never")
CONFIG_OK = re.compile(r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|precomposeunicode)|remote\.origin\.(url|fetch|tagopt)|"
                       r"branch\..+\.(remote|merge)|user\.(name|email)|extensions\.objectformat)$")


def _env() -> dict[str, Any]:
    return {"GIT_TERMINAL_PROMPT": "0", "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "/tmp")}


def untouched(dest: Path) -> bool:
    """O .git deste clone é o que o próprio git criou? Uma opção a mais no config poderia executar um programa."""
    git, config = dest / ".git", dest / ".git" / "config"
    if git.is_symlink() or not git.is_dir() or config.is_symlink() or any((git / x).exists() for x in ("commondir", "config.worktree")):
        return False
    try:
        lines = config.read_text(errors="replace").splitlines()
    except OSError:
        return False
    section = ""
    for line in lines:
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        head = re.fullmatch(r'\[([\w.-]+)(?:\s+"([^"]*)")?\]', line)
        if head:
            section = head[1].lower() + (f".{head[2]}" if head[2] is not None else "")
            continue
        if line.endswith("\\") or not CONFIG_OK.match(f"{section}.{line.split('=')[0].strip().lower()}"):
            return False
    return True


def _usable(dest: Path) -> bool:
    """Há um clone aqui em que dá para confiar? Um alterado é apagado, para ser baixado de novo."""
    if not (dest / ".git").exists() and not (dest / ".git").is_symlink():
        return False
    if untouched(dest):
        return True
    try:
        shutil.rmtree(dest)
    except OSError as e:
        raise GitError(f"a cópia do repositório em {dest} foi alterada por fora e não consegui apagá-la ({e.strerror}); apague a pasta e tente de novo") from None
    return False


def _run(args, cwd=None, timeout=180, env=None, folder=None):
    """`folder`: o comando mexe com código de fora e roda num container que só enxerga esta pasta (toolbox.py)."""
    if cwd is not None and (Path(cwd) / ".git").exists() and not untouched(Path(cwd)):
        raise GitError("a cópia local do repositório foi alterada por fora; a próxima publicação baixa o código de novo")
    try:
        p = box.git([*SAFE, *args], env or {}, folder, timeout) if box and folder else None
        p = p or halt.run(["git", *SAFE, *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env or _env())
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


def repo_host(url):
    """O servidor de um endereço Git: https://…, ssh://… ou git@servidor:caminho."""
    if re.match(r"^[a-z]+://", url):
        try:
            return urlsplit(url).hostname or ""
        except ValueError:
            return ""
    m = re.match(r"^[^@/:]+@([^:/]+):", url)
    return m[1] if m else ""


def public_addresses(url) -> list[Any]:
    """Os IPs do servidor deste endereço, se todos forem da internet."""
    host = repo_host(url)
    try:
        found = sorted({str(i[4][0]).split("%")[0] for i in socket.getaddrinfo(host, None)})
    except (OSError, UnicodeError):
        raise GitError(f"não encontrei o servidor {host}; confira o endereço do repositório") from None
    if not found or not all(ipaddress.ip_address(ip).is_global for ip in found):
        raise GitError("este endereço é da rede interna; use um repositório acessível pela internet")
    return found


def _moved_to(url, ips):
    """Para onde o servidor manda quem pede este repositório, ou "". Conversa só com o IP já conferido."""
    u = urlsplit(url)
    kind, port = (http.client.HTTPSConnection, 443) if u.scheme == "https" else (http.client.HTTPConnection, 80)
    conn = kind(u.hostname, u.port or port, timeout=10)
    conn._create_connection = lambda addr, *a, **k: socket.create_connection((ips[0], addr[1]), 10)      # type: ignore[attr-defined]
    try:
        conn.request("GET", f"{u.path.rstrip('/')}/info/refs?service=git-upload-pack", headers={"User-Agent": "git/2 Opsteira"})
        r = conn.getresponse()
        to = urljoin(url, r.getheader("Location", "")) if r.status in (301, 302, 303, 307, 308) else ""
    except (OSError, http.client.HTTPException, ValueError):
        return ""
    finally:
        conn.close()
    base = to.split("/info/refs")[0]
    return base if re.match(r"^https?://", base) and "/info/refs" in to else ""


def _remote(command, url, token, timeout=180, cwd=None, folder=None):
    """Roda um comando que fala com o servidor. `command(endereço)` devolve os argumentos do git."""
    if not isinstance(url, Public):
        return _run(command(auth_url(url, token)), cwd=cwd, timeout=timeout, folder=folder if re.match(r"^https?://", url) else None)
    if not re.match(r"^https?://", url):
        raise GitError("use o endereço https:// do repositório, com um token de acesso se ele for privado")
    where, home = str(url), os.environ.get("HOME", "/tmp")
    for _ in range(4):
        ips, u = public_addresses(where), urlsplit(where)
        pin = f"{u.hostname}:{u.port or (443 if u.scheme == 'https' else 80)}:" + ",".join(f"[{ip}]" if ":" in ip else ip for ip in ips)
        opts = ["-c", "http.followRedirects=false", "-c", "credential.helper=", "-c", f"http.curloptResolve={pin}"]
        # HOME vazio: o ~/.netrc e as chaves daqui são de quem cuida do computador. O ~/.gitconfig continua valendo, porque pode ter o proxy da rede
        with tempfile.TemporaryDirectory(prefix="tb-git-") as empty:
            env = {**_env(), "HOME": empty, "GIT_CONFIG_GLOBAL": f"{home}/.gitconfig"}
            try:
                return _run([*opts, *command(auth_url(where, token if repo_host(where) == repo_host(url) else ""))], cwd=cwd, timeout=timeout, env=env, folder=folder)
            except GitError as e:
                to = _moved_to(where, ips) if re.search(r"error: 30[12378]|redirect", str(e)) else ""
                if not to or to == where:
                    raise
                where = to
    raise GitError("o endereço do repositório redireciona vezes demais")


def create_repo(dest: Path, files: dict, message: str) -> None:
    """Cria um repositório local com os arquivos dados e um commit inicial."""
    dest.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        f = dest / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=Opsteira", "-c", "user.email=opsteira@localhost", "commit", "-q", "-m", message]):
        _run(args, cwd=dest)


def _fetch(url: str, token: str, dest: Path, timeout=180) -> None:
    """O token só vale durante o download: guardado no .git/config, um teste ou uma etapa da pipeline poderia lê-lo."""
    try:
        _remote(lambda where: ["-c", f"remote.origin.url={where}", "fetch", "--quiet", "--prune", where, "+refs/heads/*:refs/remotes/origin/*"], url, token, timeout, cwd=dest, folder=dest)
    finally:
        _run(["remote", "set-url", "origin", url], cwd=dest)


def _clone(url, token, dest, *opts, timeout=180) -> None:
    dest.mkdir(parents=True, exist_ok=True)         # a pasta precisa existir para entrar no container
    try:
        _remote(lambda where: ["clone", "--quiet", "--no-tags", *opts, where, str(dest)], url, token, timeout, folder=dest)
    except GitError:
        if not any(dest.iterdir()):
            dest.rmdir()
        raise
    _run(["remote", "set-url", "origin", url], cwd=dest)


def sync(url: str, token: str, branch: str, dest: Path, ref: str | None = None) -> dict:
    """Clona/atualiza e faz checkout do branch (ou de um commit). Devolve sha, mensagem e autor."""
    if _usable(dest):
        _fetch(url, token, dest)
    else:
        _clone(url, token, dest)
    target = ref or f"origin/{branch}"
    _run(["checkout", "--quiet", "--force", "--detach", target], cwd=dest, folder=dest if re.match(r"^https?://", url) else None)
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
    if _usable(dest):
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
    if not untouched(dest):
        out.close()
        raise GitError("a cópia local do repositório foi alterada por fora")
    p = subprocess.run(["git", *SAFE, "archive", "--format=tar", f"--prefix={prefix.strip('/')}/", sha], cwd=dest, stdout=out, stderr=subprocess.PIPE, timeout=180)
    if p.returncode != 0:
        out.close()
        raise GitError(p.stderr.decode(errors="replace").strip()[:300])
    return out


def remote_head(url: str, token: str, branch: str) -> str:
    out = _remote(lambda where: ["ls-remote", where, f"refs/heads/{branch}"], url, token, 30).strip()
    return out.split()[0] if out else ""


def remote_branches(url: str, token: str) -> tuple[Any, list[Any]]:
    """(branch padrão, todas as branches) sem baixar o código."""
    default, names = "", []
    for line in _remote(lambda where: ["ls-remote", "--symref", where, "HEAD", "refs/heads/*"], url, token, 30).splitlines():
        left, _, ref = line.partition("\t")
        if ref == "HEAD" and left.startswith("ref: refs/heads/"):
            default = left[len("ref: refs/heads/"):]
        elif ref.startswith("refs/heads/"):
            names.append(ref[len("refs/heads/"):])
    if default not in names:
        default = next((b for b in ("main", "master") if b in names), names[0] if names else "")
    return default, [default, *sorted(n for n in names if n != default)] if names else []


def clone_shallow(url: str, token: str, branch: str, dest: Path) -> None:
    """Só o último commit de uma branch, para olhar os arquivos."""
    _clone(url, token, dest, "--depth", "1", "--single-branch", f"--branch={branch}", timeout=90)


def refresh(url: str, token: str, dest: Path) -> bool:
    """Atualiza o clone local (fetch) sem mexer na árvore de trabalho. False se não der (offline, sem clone)."""
    try:
        if not _usable(dest):
            return False
        _fetch(url, token, dest, timeout=60)
        return True
    except Exception:  # noqa: BLE001
        return False


def commits(dest: Path, days=30, limit=200, ref="HEAD") -> list[Any]:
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
        return untouched(dest) and subprocess.run(["git", *SAFE, "merge-base", "--is-ancestor", old, new], cwd=dest, capture_output=True, timeout=30, env=_env()).returncode == 0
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
        raise GitError("clone local indisponível (publique ou sincronize o histórico)")
    out = _run(["show", "--no-color", "--no-renames", "--format=", "--patch", "--stat=120", sha, "--"], cwd=dest, timeout=60)
    lines = out.splitlines()
    truncated = len(lines) > max_lines or len(out) > max_bytes
    text = "\n".join(lines[:max_lines])[:max_bytes]
    return {"patch": text, "truncated": truncated}
