"""Versões numeradas da Opsteira: a etiqueta `vX.Y.Z` no git e a lista do que mudou, no CHANGELOG.md.

Quem cria a etiqueta é o GitHub Actions, e só depois que todos os testes passam (job "versao" de panel-tests.yml).
`git` é sempre uma função que recebe os argumentos e devolve (código, saída)."""
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import __version__
from .words import count

CHANGELOG = "CHANGELOG.md"
VERSIONS, EVERY = "versions", "every"       # só versões numeradas, ou cada mudança que entra na branch
TAG_RX = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
HEAD_RX = re.compile(r"^## (\d+\.\d+\.\d+) \((\d{2}/\d{2}/\d{4})\)$")


def order(tag) -> Any:
    """v2.10.0 vem depois de v2.9.1; o que não é versão devolve None."""
    m = TAG_RX.match(tag)
    return tuple(map(int, m.groups())) if m else None


def parse(text) -> list[Any]:
    """[{version, date, items}], na ordem do arquivo. O que está em "Próxima versão" ainda não saiu e fica de fora."""
    found = []
    current: Any = None
    for line in text.splitlines():
        if line.startswith("## "):
            m = HEAD_RX.match(line.strip())
            current = {"version": m[1], "date": m[2], "items": []} if m else None
            if current:
                found.append(current)
        elif current and line.startswith("- "):
            current["items"].append(line[2:].strip())
        elif current and current["items"] and line.startswith("  ") and line.strip():
            current["items"][-1] += " " + line.strip()
    return found


def installed(root):
    try:
        return parse((Path(root) / CHANGELOG).read_text(encoding="utf-8"))
    except OSError:
        return []


def newest(git, branch):
    """A maior versão que já faz parte da branch de origem ("" se nenhuma)."""
    rc, out = git("tag", "--list", "v*", "--merged", f"origin/{branch}")
    tags = [t for t in out.split() if order(t)] if rc == 0 else []
    return max(tags, key=order, default="")


def behind(git, ref) -> int:
    """Quantas mudanças de `ref` ainda não estão aqui."""
    rc, n = git("rev-list", "--count", f"HEAD..{ref}")
    return int(n) if rc == 0 and n.strip().isdigit() else 0


def target(git, branch, channel) -> dict[str, Any]:
    """Para onde a atualização leva: {ref, version, behind}. behind = 0 quando não há nada novo.

    Quem está numa mudança mais nova que a última versão espera a próxima: atualizar nunca volta o código."""
    tag = newest(git, branch)
    ref = f"origin/{branch}" if channel == EVERY else tag and f"refs/tags/{tag}"
    if not ref:
        return {"ref": "", "version": "", "behind": 0}
    return {"ref": ref, "version": tag[1:], "behind": behind(git, ref)}


def news(git, ref, root) -> list[Any]:
    """As versões do CHANGELOG de `ref` que esta instalação ainda não tem."""
    rc, text = git("show", f"{ref}:{CHANGELOG}")
    have = {v["version"] for v in installed(root)}
    return [v for v in parse(text) if v["version"] not in have] if rc == 0 else []


def name(git, sha):
    """Como mostrar um commit: "2.1.0" se ele é uma versão, ou o começo do código dele."""
    rc, out = git("tag", "--points-at", sha)
    tags = [t for t in out.split() if order(t)] if rc == 0 else []
    return max(tags, key=order)[1:] if tags else sha[:7]


def installed_channel(cfg):
    """A escolha feita no painel, para o `opsteira.sh update` seguir a mesma."""
    try:
        db = sqlite3.connect(f"file:{cfg.db_path}?mode=ro", uri=True)
        try:
            row = db.execute("SELECT value FROM settings WHERE key='update_channel'").fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return VERSIONS
    return row[0] if row and row[0] else VERSIONS


def next_version(cfg, git, root) -> list[Any]:
    """Para o terminal: a primeira linha é a referência a instalar (vazia se não há o que fazer), e o resto é para ler."""
    branch = git("rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    channel = installed_channel(cfg)
    to = target(git, branch, channel)
    lines = [to["ref"] if to["behind"] else ""]
    if not to["behind"]:
        lines.append("Nenhuma versão nova" if to["ref"] else f"Ainda não há versão numerada em origin/{branch}; para receber cada mudança, escolha isso no painel, em Diagnóstico")
        return lines
    if channel == EVERY:
        lines += [f"{count(to['behind'], 'mudança', 'mudanças')} em origin/{branch}:", git("log", "--oneline", "-n", "20", f"HEAD..{to['ref']}")[1].rstrip()]
    for v in news(git, to["ref"], root):
        lines += [f"{v['version']} ({v['date']})", *(f"  - {plain(x)}" for x in v["items"])]
    return lines


def plain(text) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text)


def notes(version, root) -> str:
    """O texto da versão para a página de versões do GitHub."""
    found = next((v for v in installed(root) if v["version"] == version), None)
    if not found or not found["items"]:
        raise SystemExit(f"a versão {version} não está no {CHANGELOG}")
    return "\n".join(f"- {x}" for x in found["items"])


if __name__ == "__main__":              # usado pelo GitHub Actions ao criar a etiqueta
    print(notes(__version__, Path(__file__).resolve().parent.parent))
