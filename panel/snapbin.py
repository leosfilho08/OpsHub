"""Programas instalados pelo snap (tofu, kubectl) dentro do serviço do painel.

O serviço roda com NoNewPrivileges: nenhum programa aberto por ele pode ganhar privilégios. O snap depende disso para abrir qualquer pacote
(o `snap-confine`, que é setuid), então `/snap/bin/tofu` funciona no terminal e falha aqui. Tirar a proteção resolveria, mas deixaria o painel mais exposto.

Um pacote de modo clássico não usa isolamento: o programa de verdade está em `/snap/<pacote>/current` e abre sozinho. O painel mantém uma pasta de
atalhos para esses programas e a coloca no PATH logo antes de `/snap/bin`; tudo o que chama `tofu` ou `kubectl` pelo nome passa a usar o atalho, que
acompanha as atualizações do snap. Pacote de modo restrito não abre fora do isolamento dele: nesse caso o Diagnóstico explica o que fazer."""
import contextlib
import os
import re
import shutil
import uuid
from pathlib import Path

ROOT = Path("/snap")
NAMES = ("tofu", "terraform", "kubectl", "kind", "minikube", "docker", "restic", "caddy", "trivy", "gitleaks", "semgrep", "syft", "cosign")
REFUSED = "snap-confine"         # quem escreve o erro quando o serviço não deixa o snap abrir
WHY = "veio pelo snap de um jeito que o serviço do painel não consegue abrir. Instale sem usar o snap"
_folder = None


def restricted() -> bool:
    """Este processo está proibido de ganhar privilégios?"""
    try:
        return bool(re.search(r"^NoNewPrivs:\s*1$", Path("/proc/self/status").read_text(), re.M))
    except OSError:
        return False


def refused(said) -> bool:
    return REFUSED in (said or "").lower()


def open_folder(data_dir) -> None:
    """Na partida: põe a pasta de atalhos no PATH. Fora do serviço o snap abre normalmente e nada muda."""
    global _folder
    if not restricted():
        return
    _folder = Path(data_dir) / "snap-bin"
    path = [p for p in os.environ.get("PATH", os.defpath).split(os.pathsep) if p != str(_folder)]
    path.insert(path.index(str(ROOT / "bin")) if str(ROOT / "bin") in path else len(path), str(_folder))
    os.environ["PATH"] = os.pathsep.join(path)
    refresh()


def refresh(names=NAMES) -> None:
    """Refaz os atalhos: um programa pode ser instalado ou retirado com o painel ligado."""
    if not _folder:
        return
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if p != str(_folder))
    for name in names:
        found, link = shutil.which(name, path=path), _folder / name
        target = program(found) if found else None
        with contextlib.suppress(OSError):          # sem o atalho, o programa responde com o erro do snap, que o painel sabe explicar
            if not target:
                link.unlink(missing_ok=True)
            elif not link.is_symlink() or os.readlink(link) != str(target):
                _folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                part = _folder / f".{name}.{uuid.uuid4().hex[:6]}"
                part.symlink_to(target)
                part.replace(link)


def program(path):
    """O programa de verdade por trás de um comando do snap de modo clássico, ou None."""
    called = _called(Path(path))
    if not called:
        return None
    package, _, app = called.partition(".")
    home = ROOT / package / "current"
    try:
        command = _command((home / "meta" / "snap.yaml").read_text(errors="replace"), app or package)
    except OSError:
        return None
    target = home / command if command else None
    return target if target and home.resolve() in target.resolve().parents and target.is_file() and os.access(target, os.X_OK) else None


def _called(path):
    """`pacote.programa` de um comando do snap: /snap/bin/tofu → opentofu.tofu → /usr/bin/snap."""
    for _ in range(8):
        if not path.is_symlink():
            return None
        after = Path(os.path.normpath(path.parent / os.readlink(path)))
        if after.name == "snap":
            return path.name
        path = after
    return None


def _command(text, app):
    """O comando do programa no snap.yaml. Só serve o de modo clássico e sem preparo (`command-chain`, argumentos), que abre igual fora do snap."""
    if not re.search(r"^confinement:\s*[\"']?classic\b", text, re.M):
        return None
    apps = re.search(r"^apps:[ \t]*\n((?:[ \t]+.*\n|[ \t]*\n)*)", text + "\n", re.M)
    block = apps and re.search(rf"^([ \t]+){re.escape(app)}:[ \t]*\n((?:\1[ \t]+.*\n|[ \t]*\n)*)", apps[1], re.M)
    if not block or "command-chain:" in block[2]:
        return None
    command = re.search(r"^[ \t]+command:[ \t]*[\"']?([\w./-]+)[\"']?[ \t]*$", block[2], re.M)
    return command[1] if command else None
