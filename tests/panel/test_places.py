"""Textos que mandam a pessoa a outro lugar do painel precisam apontar para um lugar que existe."""
import re
from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel"
JS = PANEL / "static" / "js"
PLACES = re.findall(r"^  '([^']+)': \['(#/[^']+)'", (JS / "core/places.js").read_text(encoding="utf-8"), re.M)


def sources():
    yield from PANEL.rglob("*.py")
    yield from JS.rglob("*.js")


def test_every_place_has_a_real_address():
    menu = set(re.findall(r"\['(#/[a-z]*)'", (JS / "core/layout.js").read_text(encoding="utf-8")))
    settings = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/settings.js").read_text(encoding="utf-8"), re.M))
    devsecops = dict(re.findall(r"^    \['([a-z]+)', '([^']+)'", (JS / "views/devsecops.js").read_text(encoding="utf-8"), re.M))
    catalog = dict(re.findall(r"^    \['([a-z]+)', '([^']+)'", (JS / "views/catalog.js").read_text(encoding="utf-8"), re.M))
    network = dict(re.findall(r"^  \['([a-z]+)', '([^']+)'", (JS / "views/network.js").read_text(encoding="utf-8"), re.M))
    assert len(PLACES) > 10
    for name, address in PLACES:
        root, _, tab = address[2:].partition("/")
        assert "#/" + root in menu, name
        if tab:
            assert name.split(", ", 1)[1] == {"settings": settings, "devsecops": devsecops, "catalog": catalog, "network": network}[root][tab]


def test_texts_only_mention_places_that_exist():
    known = [name for name, _ in PLACES]
    for path in sources():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"(Configurações|DevSecOps|Regras de segurança|Integrações) →", text), f"{path.name}: escreva 'Configurações, Nome da aba'"
        for m in re.finditer(r"\b(Configurações|DevSecOps|Regras de segurança|Catálogo|Rede), (?=[A-ZÇ])", text):
            assert any(text.startswith(name, m.start()) for name in known), f"{path.name}: {text[m.start():m.start() + 60]!r}"
