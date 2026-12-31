"""Versão da linguagem: a que o projeto pede nos próprios arquivos, entre as que têm imagem oficial.

`pick` lê os formatos do npm, do Composer e do Python (>=, <, ^, ~, ~=, 8.2.*, ||, vírgula ou espaço). Sem pedido, ou com um texto que não dá para
entender, vale a versão padrão do painel. `EOL` guarda até quando cada imagem usada aqui recebe correção: o teste avisa quando uma ficar velha."""
import json
import re

NODE, PYTHON, PHP = "22", "3.12", "8.3"
NGINX, ALPINE = "nginxinc/nginx-unprivileged:1.30-alpine", "alpine:3.23"
BUN = "oven/bun:1.3-alpine"
# da preferida para a menos provável: num intervalo como ">=18", vale a primeira que serve
NODES = (NODE, "24", "26", "20", "18", "25", "23", "21", "19", "16", "14")
PYTHONS = (PYTHON, "3.13", "3.14", "3.11", "3.10", "3.9", "3.8")
PHPS = (PHP, "8.4", "8.5", "8.2", "8.1", "8.0", "7.4")
LTS = {"iron": "20", "jod": "22", "krypton": "24", "lts/*": NODE, "node": NODE, "stable": NODE}
EOL = {"node:22": "2027-04-30", "python:3.12": "2028-10-31", "php:8.3": "2027-12-31", "nginx:1.30": "2027-04-30", "alpine:3.23": "2027-11-01"}
LATEST = 10 ** 6            # a imagem de uma versão traz sempre a última correção dela
_PART = re.compile(r"(\^|~=|~>|~|>=|<=|!=|===?|>|<|=)?\s*v?(\d+(?:\.\d+)*)((?:\.[*xX])*)(?:[-+@][\w.@]+)?")


def _fits(cand, op, num, wild) -> bool:
    full, near = cand + (LATEST,) * 3, min(len(num), len(cand))
    padded = num + (0,) * (4 - len(num))
    if op == ">=":
        return full >= padded
    if op == ">":
        return cand[:near] > num[:near] or (len(num) > len(cand) and full > padded)
    if op == "<":
        return full < padded or (len(num) > len(cand) and cand + (0,) * 3 < padded)
    if op == "<=":
        return cand[:near] <= num[:near]
    if op == "!=":
        return not (len(num) <= len(cand) and cand[:near] == num)
    if op == "^":
        return full >= padded and cand[0] == num[0]
    if op in ("~", "~=", "~>"):
        head = num[:-1] or num
        return full >= padded and cand[:min(len(head), len(cand))] == head[:len(cand)]
    return cand[:near] == num[:near]


def fits(version, spec) -> bool:
    """A versão ("22", "8.3") atende ao pedido? Texto que não dá para ler não impede nada."""
    cand = tuple(int(x) for x in version.split("."))
    for option in re.split(r"\|\|?", str(spec)):
        option = re.sub(r"(\S+)\s+-\s+(\S+)", r">=\1 <=\2", option.strip())
        parts = [(op, tuple(int(x) for x in num.split(".")), wild) for op, num, wild in _PART.findall(option)]
        if all(_fits(cand, *p) for p in parts):
            return True
    return False


def pick(specs, known):
    """A primeira versão de `known` que atende a todos os pedidos; "" quando nenhuma atende."""
    specs = [s for s in specs if s and re.search(r"\d", str(s))]
    return next((v for v in known if all(fits(v, s) for s in specs)), "") if specs else known[0]


def _json(text):
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _word(text):
    return next((ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")


def node(p):
    """Versão maior do Node: .nvmrc e .node-version mandam; depois, `engines` do package.json."""
    wanted = _word(p.read(".nvmrc")) or _word(p.read(".node-version"))
    wanted = LTS.get(wanted.lower().removeprefix("lts/") if wanted.lower() != "lts/*" else "lts/*", wanted)
    if re.match(r"v?\d", wanted):
        return pick([re.match(r"v?(\d+)", wanted)[1]], NODES) or NODE      # type: ignore[index]  # o formato já foi conferido
    engines = _json(p.read("package.json")).get("engines")
    return pick([engines.get("node") if isinstance(engines, dict) else ""], NODES) or NODE


def python(p):
    """Versão do Python: .python-version, runtime.txt, Pipfile e `requires-python`, nessa ordem."""
    exact = re.search(r"(?m)^\s*(?:python-)?(3\.\d+)", p.read(".python-version")) or re.search(r"python-(3\.\d+)", p.read("runtime.txt")) or re.search(r'python_(?:full_)?version\s*=\s*"(3\.\d+)', p.read("Pipfile"))
    toml = p.read("pyproject.toml")
    spec = re.search(r'(?m)^\s*requires-python\s*=\s*["\']([^"\']+)', toml) or re.search(r'(?ms)^\[tool\.poetry\.dependencies\].*?^\s*python\s*=\s*["\']([^"\']+)', toml)
    return pick([exact[1] if exact else spec[1] if spec else ""], PYTHONS) or PYTHON


def php(p):
    """Versão do PHP que serve ao projeto e a todos os pacotes do composer.lock."""
    def wants(d):
        need = d.get("require") if isinstance(d, dict) else None
        return need.get("php", "") if isinstance(need, dict) else ""
    project, lock = wants(_json(p.read("composer.json"))), _json(p.read("composer.lock", 4 * 1024 * 1024)).get("packages")
    packages = [wants(x) for x in lock] if isinstance(lock, list) else []
    return pick([project, *packages], PHPS) or pick(packages, PHPS) or pick([project], PHPS) or PHP


def java(p, marker) -> str:
    """JDK 21 compila o que pede uma versão menor; acima dela, o 25."""
    m = re.search(r"<(?:java\.version|maven\.compiler\.(?:release|source))>\s*(\d+)|JavaLanguageVersion\.of\(\s*(\d+)|JavaVersion\.VERSION_(\d+)", p.read(marker))
    return "25" if m and int(next(g for g in m.groups() if g)) > 21 else "21"
