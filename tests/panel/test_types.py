"""O quanto do código declara o que devolve. Só pode melhorar: quem confere se o que está declarado é verdade é o mypy (`make types`)."""
import ast
from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel"
MISSING = 985        # funções sem o retorno declarado. Declarou alguma? Baixe o número. Subiu? A função nova precisa dizer o que devolve


def test_new_functions_say_what_they_return():
    without = [f"{f.relative_to(PANEL)}:{n.lineno} {n.name}" for f in PANEL.rglob("*.py") for n in ast.walk(ast.parse(f.read_text()))
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.returns is None]
    assert len(without) <= MISSING, f"{len(without)} funções sem o retorno declarado, e o limite é {MISSING}. Escreva `-> tipo` nas que você criou"
    assert len(without) == MISSING, f"melhorou: troque MISSING por {len(without)}"
