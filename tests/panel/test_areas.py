"""As áreas do painel (panel/areas.py). Mudar uma regra só é seguro quando dá para ver quem depende dela: estes testes impedem que uma área use
outra sem dizer, e que um nome errado só apareça quando alguém abrir a tela."""
import ast
import inspect
import re
from pathlib import Path

import pytest

from panel.area import Area
from panel.areas import AREAS
from panel.service import OWNER, Panel

ROOT = Path(__file__).resolve().parents[2]
KEYS = "|".join(AREAS)


def parts(cls):
    return [c for c in cls.__mro__ if c not in (Area, object, cls)]


def tree_of(part):
    body = ast.parse(Path(inspect.getsourcefile(part)).read_text()).body
    return next(n for n in body if isinstance(n, ast.ClassDef) and n.name == part.__name__)


@pytest.fixture(scope="module")
def uses():
    """{área: [(parte, linha, de quem, nome, grava?)]}; `de quem` é "self", "p" ou o nome de outra área."""
    found = {}
    for key, cls in AREAS.items():
        rows = found[key] = []
        for part in parts(cls):
            for n in ast.walk(tree_of(part)):
                m = re.fullmatch(rf"self(\.p)?(?:\.({KEYS}))?", ast.unparse(n.value)) if isinstance(n, ast.Attribute) else None
                if m and not (n.attr == "p" and not m[1]):
                    whose = m[2] or ("p" if m[1] else "self")
                    if not (whose == "p" and n.attr in AREAS):
                        rows.append((part.__name__, n.lineno, whose, n.attr, isinstance(n.ctx, ast.Store)))
    return found


def test_each_name_has_one_owner():
    seen = {}
    for cls in AREAS.values():
        for part in parts(cls):
            for name in vars(part):
                if not name.startswith("__"):
                    seen.setdefault(name, []).append(part.__name__)
    assert {n: who for n, who in seen.items() if len(who) > 1} == {}
    assert not set(AREAS) & set(seen), "uma área com o nome de um método esconderia o método"


def test_an_area_only_uses_what_it_declares(uses):
    """Precisa de outra área? Escreva em `needs`, e pense antes se a regra não é de lá. Deixou de precisar? Tire."""
    real = {key: {whose for _, _, whose, _, _ in rows if whose in AREAS} for key, rows in uses.items()}
    assert {key: sorted(found) for key, found in real.items()} == {key: sorted(cls.needs) for key, cls in AREAS.items()}


def test_every_name_exists_where_it_is_looked_for(uses, panel):
    """O que `self.x` procura precisa estar na própria área, e o que `self.p.area.x` procura, naquela área."""
    has = {key: set(dir(cls)) | set(vars(panel)[key].__dict__) | {name for _, _, whose, name, stored in uses[key] if whose == "self" and stored} for key, cls in AREAS.items()}
    of_panel = set(vars(panel)) | {n for c in Panel.__mro__ for n in vars(c)}
    lost = [f"{part}:{line} {whose}.{name}" for key, rows in uses.items() for part, line, whose, name, _ in rows
            if name not in (of_panel if whose == "p" else has[key if whose == "self" else whose])]
    assert lost == []


def test_the_rest_of_the_panel_says_which_area_it_calls():
    """Fora das áreas também: `panel.deploys.start_deploy`, e não `panel.start_deploy`. O nome sozinho é para os testes e o soquete das rotinas."""
    short = []
    for f in (ROOT / "panel").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Attribute) and n.attr in OWNER and ast.unparse(n.value) in ("panel", "p", "self.p", "self.panel", "self.run.p"):
                short.append(f"{f.relative_to(ROOT)}:{n.lineno} {n.attr}")
            m = re.fullmatch(rf"(?:panel|p|self\.panel|self\.run\.p)\.({KEYS})", ast.unparse(n.value)) if isinstance(n, ast.Attribute) else None
            if m and n.attr != "require" and OWNER.get(n.attr) != m[1]:
                short.append(f"{f.relative_to(ROOT)}:{n.lineno} {m[1]}.{n.attr} não existe")
    assert short == []


def test_the_short_name_reaches_the_owner(panel, monkeypatch):
    assert panel.get_app == panel.apps.get_app and panel.captchas is panel.access.captchas
    monkeypatch.setattr(panel, "mail_sync", True)                     # trocar uma peça pelo nome vale para quem a usa
    assert panel.access.mail_sync is True and "mail_sync" not in vars(panel)
    with pytest.raises(AttributeError, match="nao_existe"):
        panel.nao_existe
    assert not hasattr(panel, "nao_existe")
