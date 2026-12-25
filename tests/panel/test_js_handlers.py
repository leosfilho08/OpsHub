"""Tratador ligado direto no elemento (`el.onkeydown = …`) que devolve `false` cancela a tecla: o campo fica sem aceitar digitação."""
import re
from pathlib import Path

JS = Path(__file__).parents[2] / "panel/static/js"


def test_direct_key_and_click_handlers_never_return_a_value():
    bad = [f"{f.relative_to(JS)}: {m[0]}" for f in JS.rglob("*.js") if "vendor" not in f.parts
           for m in re.finditer(r"\.on(?:key\w+|click|submit|drag\w*|drop|wheel|mouse\w+) = (?:async )?(?:\w+|\(\w*\)) => (?!\{)(?!set\().*", f.read_text(encoding="utf-8"))]
    assert not bad, "use chaves no corpo: " + "; ".join(bad)
