"""Textos que mandam a pessoa a outro lugar do painel precisam apontar para um lugar que existe."""
import re
from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel"
JS = PANEL.parent / "ui/src"
PLACES = re.findall(r"^  '([^']+)': \['(#/[^']+)'", (JS / "core/places.ts").read_text(encoding="utf-8"), re.M)


def sources():
    yield from PANEL.rglob("*.py")
    yield from JS.rglob("*.ts")


def test_every_place_has_a_real_address():
    menu = set(re.findall(r"\['(#/[a-z]*)'", (JS / "core/layout.ts").read_text(encoding="utf-8")))
    settings = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/settings.ts").read_text(encoding="utf-8"), re.M))
    devsecops = dict(re.findall(r"^    \['([a-z]+)', '([^']+)'", (JS / "views/devsecops.ts").read_text(encoding="utf-8"), re.M))
    catalog = dict(re.findall(r"^    \['([a-z]+)', '([^']+)'", (JS / "views/catalog.ts").read_text(encoding="utf-8"), re.M))
    network = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/network.ts").read_text(encoding="utf-8"), re.M))
    integrations = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/integrations.ts").read_text(encoding="utf-8"), re.M))
    backups = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/backups.ts").read_text(encoding="utf-8"), re.M))
    assert len(PLACES) > 10
    for name, address in PLACES:
        root, _, tab = address[2:].partition("/")
        assert "#/" + root in menu, name
        if tab:
            assert name.split(", ", 1)[1] == {"settings": settings, "devsecops": devsecops, "catalog": catalog, "network": network, "backups": backups, "integrations": integrations}[root][tab]


def test_moved_screens_still_open():
    """Endereço que mudou de lugar leva a um que existe, para nenhum link antigo quebrar."""
    router = (JS / "core/router.ts").read_text(encoding="utf-8")
    moved = dict(re.findall(r"^  '(#/[^']+)': '(#/[^']+)',", router, re.M))
    known = {address for _, address in PLACES} | {"#/integrations"}
    blocks = "".join(p.read_text(encoding="utf-8") for p in [JS / "views/access.ts", JS / "views/access/google.ts"])
    known |= {"#/access/" + b for b in re.findall(r"block\(\s*'([a-z]+)'", blocks)}
    assert len(moved) >= 4 and set(moved.values()) <= known
    screens = "".join(p.read_text(encoding="utf-8") for p in (JS / "views").rglob("*.ts"))
    assert not [old for old in moved if f"href: '{old}'" in screens or f"['{old}'," in screens]


def test_texts_only_mention_places_that_exist():
    known = [name for name, _ in PLACES]
    for path in sources():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"(Configurações|DevSecOps|Regras de segurança|Integrações) →", text), f"{path.name}: escreva 'Configurações, Nome da aba'"
        for m in re.finditer(r"\b(Configurações|DevSecOps|Regras de segurança|Catálogo|Rede|Integrações), (?=[A-ZÇ])", text):
            assert any(text.startswith(name, m.start()) for name in known), f"{path.name}: {text[m.start():m.start() + 60]!r}"
