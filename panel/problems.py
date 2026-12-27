"""Avisos de publicação por problema, e não por publicação: um só para cada problema, com a lista de aplicações em que ele aparece.

O código do problema vai junto com cada linha da caixa de entrada; quem lê agrupa por ele. `base` é o único que se resolve sem mexer no
projeto: a falha está no sistema da imagem base, e publicar de novo com a base atualizada costuma bastar."""
import re

BASE, PACKAGE, READY = "imagem-base", "pacote", "imagem-pronta"
TITLES = {
    BASE: "A imagem base tem falhas já corrigidas",
    PACKAGE: "Um pacote do projeto tem falha crítica já corrigida",
    READY: "Uma imagem pronta que o projeto usa tem falha crítica já corrigida",
    "source": "O código foi baixado com ressalvas",
    "preflight": "A pré-verificação deixou avisos",
    "scan": "A análise do código deixou avisos",
    "security": "O Dockerfile pode ficar mais seguro",
    "publish": "A versão não foi guardada no registry",
    "verify": "Os testes depois de publicar deixaram avisos",
}
FINE = "publicou:"            # publicações sem ressalva, juntas por dia
SHOWN = 4


def title(code, label):
    return TITLES.get(code) or f"A etapa {label} deixou avisos"


def details(log):
    """As linhas de aviso do log da etapa, que é o que a pessoa iria procurar lá."""
    lines = [re.sub(r"^[^⚠]*⚠\s*", "", x).strip() for x in (log or "").splitlines() if "⚠" in x]
    if not lines:                   # etapa escrita pelo próprio projeto: vale o fim do que ela disse
        lines = [x.strip() for x in (log or "").splitlines() if x.strip()][-2:]
    more = [f"e mais {len(lines) - SHOWN}"] if len(lines) > SHOWN else []
    return "\n".join([x[:220] for x in lines[:SHOWN]] + more)
