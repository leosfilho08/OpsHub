"""As bibliotecas do painel (FastAPI e o que vem com ela), instaladas sozinhas na primeira partida de cada versão.

Elas ficam em um ambiente Python só do painel, dentro da pasta de dados, sem senha de administrador e sem mexer no Python do sistema. O arquivo
requirements.txt fixa a versão e a soma de cada pacote. Só biblioteca padrão aqui: este módulo roda quando ainda não há mais nada."""
import fcntl
import hashlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

NEEDED = Path(__file__).with_name("requirements.txt")
CHECKED = ("fastapi", "starlette", "uvicorn", "wsproto", "pydantic", "h11", "anyio")
KEEP = 2                     # a versão atual e a anterior, para onde o painel pode precisar voltar
SECONDS = 600
LOOP = "PANEL_LIBS_READY"


class LibsError(Exception):
    pass


def ready() -> bool:
    """O Python que está rodando já tem as versões pedidas?"""
    text = NEEDED.read_text()
    for name in CHECKED:
        wanted = re.findall(rf"(?m)^{name}==([\w.]+)", text)
        try:
            if importlib.metadata.version(name) not in wanted:
                return False
        except importlib.metadata.PackageNotFoundError:
            return False
    return True


def folder():
    """Na pasta de dados. O ensaio de uma atualização usa uma pasta que é apagada depois; nesse caso, a do painel de verdade."""
    data = Path(os.environ.get("PANEL_DATA") or "panel/data").resolve()
    return (data.parent if data.name == "ensaio" else data) / "bibliotecas"


def _run(args, what) -> None:
    r = subprocess.run(args, capture_output=True, text=True, timeout=SECONDS, stdin=subprocess.DEVNULL)
    if r.returncode:
        lines = [x.strip() for x in (r.stdout + r.stderr).splitlines() if x.strip()]
        raise LibsError(f"{what}: " + (next((x for x in lines if x.startswith("ERROR")), lines[-1]) if lines else f"código {r.returncode}")[:300])


def install(base):
    """O Python do ambiente pronto. Montado ao lado e trocado de nome no fim: uma instalação pela metade nunca é usada."""
    key = hashlib.sha256(f"{NEEDED.read_text()}{sys.version_info[:2]}{sysconfig.get_platform()}".encode()).hexdigest()[:12]
    home = base / key
    python = home / "bin" / "python"
    if (home / "pronto").exists():
        os.utime(home)
        return python
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(base / ".trava", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)             # o painel e um comando no terminal podem chegar juntos
        if not (home / "pronto").exists():
            print("Instalando as bibliotecas do painel (só na primeira vez de cada versão)...", file=sys.stderr, flush=True)
            shutil.rmtree(home, ignore_errors=True)
            system = getattr(sys, "_base_executable", "") or sys.executable
            try:
                _run([system, "-m", "venv", "--system-site-packages", str(home)], "não consegui criar o ambiente Python (no Ubuntu e no Debian, instale com: sudo apt install python3-venv)")
                _run([str(python), "-m", "pip", "install", "--quiet", "--no-input", "--disable-pip-version-check", "--no-cache-dir", "--only-binary", ":all:", "--require-hashes", "-r", str(NEEDED)],
                     "não consegui baixar as bibliotecas do painel (pypi.org)")
            except (OSError, subprocess.SubprocessError, LibsError) as e:
                shutil.rmtree(home, ignore_errors=True)
                raise e if isinstance(e, LibsError) else LibsError(f"não consegui instalar as bibliotecas do painel: {e}") from None
            (home / "pronto").touch()
            for old in sorted((p for p in base.iterdir() if p.is_dir() and p != home), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP - 1:]:
                shutil.rmtree(old, ignore_errors=True)
    return python


def ensure() -> None:
    """Volta sem fazer nada se está tudo certo; senão instala o que falta e recomeça o mesmo comando com o Python do ambiente."""
    if ready():
        os.environ.pop(LOOP, None)
        return
    if os.environ.get(LOOP):
        raise LibsError("as bibliotecas foram instaladas, mas este Python não as encontra")
    python = str(install(folder()))
    os.environ[LOOP] = "1"
    sys.stdout.flush()
    os.execv(python, [python, *sys.orig_argv[1:]])
