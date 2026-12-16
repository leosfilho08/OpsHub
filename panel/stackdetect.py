"""Identificação informativa de tecnologias pelos arquivos na raiz do repositório."""

from pathlib import Path


MARKERS = {
    "Python": ("pyproject.toml", "requirements.txt", "Pipfile"),
    "Node.js": ("package.json",),
    "Java": ("pom.xml", "build.gradle", "build.gradle.kts"),
}


def detect(repo):
    root = Path(repo)
    result = []
    for name, markers in MARKERS.items():
        found = [marker for marker in markers if (root / marker).is_file() and not (root / marker).is_symlink()]
        if found:
            result.append({"stack": name, "files": found})
    return result
