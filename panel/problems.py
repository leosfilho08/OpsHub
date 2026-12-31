"""Avisos de publicação por problema, e não por publicação: um só para cada problema, com a lista de aplicações em que ele aparece.

O código do problema vai junto com cada linha da caixa de entrada; quem lê agrupa por ele. `base` é o único que se resolve sem mexer no
projeto: a falha está no sistema da imagem base, e publicar de novo com a base atualizada costuma bastar."""
import re
from typing import Any

BASE, PACKAGE, READY, NOSCAN = "imagem-base", "pacote", "imagem-pronta", "sem-varredura"
TITLES = {
    BASE: "A imagem base tem falhas já corrigidas",
    PACKAGE: "Um pacote do projeto tem falha crítica já corrigida",
    READY: "Uma imagem pronta que o projeto usa tem falha crítica já corrigida",
    NOSCAN: "Publicada sem procurar vulnerabilidades na imagem",
    "source": "O código foi baixado com ressalvas",
    "preflight": "A pré-verificação deixou avisos",
    "scan": "A análise do código deixou avisos",
    "security": "O Dockerfile pode ficar mais seguro",
    "publish": "A versão não foi guardada no registry",
    "verify": "Os testes depois de publicar deixaram avisos",
}
# etapas cujo aviso pode se repetir igual a cada publicação; as outras tratam desta versão e avisam sempre
REPEATS = ("preflight", "scan", "security")
HYGIENE = r"sem lockfile|sem go\.sum|sem Cargo\.lock|sem versão fixa|vinda de URL|não é verificável"      # capricho do projeto, sem falha conhecida (devsecops/deps.py)
URGENT = re.compile(rf"\[(SECRETS|HISTORY) |\[SCA (?!.*({HYGIENE}))|não rodou|vulnerabilidade|CVE-|… mais \d")        # falha conhecida, segredo e lista cortada nunca viram rotina
FINE = "publicou:"            # publicações sem ressalva, juntas por dia
SHOWN = 4


REASONS = (             # o que o Trivy e o Docker dizem, em palavras de quem publica
    (r"no space left", "falta espaço em disco no servidor"),
    (r"ainda está baixando", "a lista de vulnerabilidades ainda está baixando"),
    (r"deadline exceeded|parou de andar|timeout|timed out|tempo esgotado", "o download da lista de vulnerabilidades não terminou, porque a internet do servidor está lenta ou caiu"),
    (r"no such host|name resolution|server misbehaving|network is unreachable|no route to host|connection refused|connection reset", "o servidor não conseguiu chegar ao endereço da lista de vulnerabilidades: confira a internet, o DNS e o proxy"),
    (r"toomanyrequests|\b429\b", "o site da lista de vulnerabilidades limitou os downloads deste endereço por um tempo"),
)


def reason(out):
    """Por que a varredura não rodou, em uma frase. O que não for conhecido sai como veio."""
    return next((say for rx, say in REASONS if re.search(rx, out, re.I)), out)


def no_scan(out) -> str:
    why = reason(out)
    return (f"{why[:1].upper()}{why[1:].rstrip('.')}. A publicação foi concluída, mas ninguém conferiu se a imagem tem falhas críticas conhecidas.\n"
            "Não precisa publicar de novo: o painel tenta outra vez sozinho, e este aviso se encerra quando a imagem for conferida. Se continuar, veja «Primeira publicação» em Diagnóstico.")


def title(code, label):
    return TITLES.get(code) or f"A etapa {label} deixou avisos"


def _marks(log) -> set[Any]:
    return {x.strip() for x in (log or "").splitlines() if x.strip()[:1] in "⚠⊘✘" and x.strip()}


def seen_before(name, log, before) -> bool:
    """A etapa repetiu só avisos que a publicação anterior já tinha dado? `before`: o log da mesma etapa nela."""
    marks = _marks(log)
    return name in REPEATS and bool(marks) and marks <= _marks(before) and not any(URGENT.search(x) for x in marks)


def details(log) -> str:
    """As linhas de aviso do log da etapa, que é o que a pessoa iria procurar lá."""
    lines = [re.sub(r"^[^⚠]*⚠\s*", "", x).strip() for x in (log or "").splitlines() if "⚠" in x]
    if not lines:                   # etapa escrita pelo próprio projeto: vale o fim do que ela disse
        lines = [x.strip() for x in (log or "").splitlines() if x.strip()][-2:]
    more = [f"e mais {len(lines) - SHOWN}"] if len(lines) > SHOWN else []
    return "\n".join([x[:220] for x in lines[:SHOWN]] + more)
