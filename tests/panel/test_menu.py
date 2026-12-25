"""Menu do painel: nenhuma tela fica de fora, e a lista continua curta."""
import re
from pathlib import Path

LAYOUT = (Path(__file__).parents[2] / "panel/static/js/core/layout.js").read_text(encoding="utf-8")


def _block(start, end):
    return LAYOUT.split(start, 1)[1].split(end, 1)[0]


SCREENS = re.findall(r"^  \['(#/[a-z]*)', '([^']+)', '([^']+)'", _block("const NAV = [", "\n];"), re.M)
MENU = _block("const FOOT = ", "\n];")


def test_toda_tela_aparece_uma_vez_no_menu():
    assert len(SCREENS) == 29
    assert sorted(re.findall(r"'(#/[a-z]*)'", MENU)) == sorted(href for href, _, _ in SCREENS)


def test_menu_curto_e_sem_repetir_o_nome_da_secao():
    """Para o administrador, 19 itens na lista e Configurações embaixo; "Minha organização" só aparece para quem é de uma organização."""
    hubs = re.findall(r"hub\('([^']+)', '([^']+)'((?:, '#/[a-z]*')+)\)", MENU)
    inside = {href for _, _, tabs in hubs for href in re.findall(r"#/[a-z]*", tabs)}
    alone = [name for href, name, _ in SCREENS if href not in inside and href != "#/org"]
    names = alone + [name for name, _, _ in hubs]
    sections = re.findall(r"\[\s*'([^'#]+)',\s*\[", MENU)
    assert len(names) == 20 and len(set(names)) == 20
    assert len(sections) == 6 and not set(sections) & set(names)
    assert all(tip for _, _, tip in SCREENS) and all(tip for _, tip, _ in hubs)
