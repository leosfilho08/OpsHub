"""Peças comuns aos estágios da pipeline: nomes, falha de estágio e espera pela saúde."""
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import halt

STAGES = ["source", "preflight", "scan", "test", "build", "security", "candidate", "deploy", "smoke"]
MISSING_SECONDS = 20      # quanto tempo a rota do health check pode responder 404 antes de o painel desistir
CHECK_STAGES = ("source", "preflight", "scan", "test", "build", "security")     # o que roda numa validação sem publicar
STAGE_LABELS = {"source": "Código", "preflight": "Pré-verificação", "scan": "Análise do código", "test": "Testes", "build": "Build", "security": "Segurança", "publish": "Registry",
                "ci": "CI (GitHub/GitLab)", "canary": "Canário", "bluegreen": "Blue-green", "approval": "Aprovação", "backup": "Backup", "release": "Release", "candidate": "Candidato", "deploy": "Colocar no ar", "smoke": "Conferência", "verify": "Testes depois de publicar", "promote": "Versão do teste"}


def stage_names(require_approval, extra=(), backup=False, release=False, ci=False, strategy="rolling", publish=False, after=False) -> list[Any]:
    """Ordem: código, pré-verificação, análise do código, testes, estágios do repositório, build, segurança, [registry], [CI GitHub/GitLab], [aprovação], [backup], [release], candidato, deploy, smoke, [testes depois de publicar]."""
    return ["source", "preflight", "scan", "test", *extra, "build", "security", *(["publish"] if publish else []), *(["ci"] if ci else []), *(["approval"] if require_approval else []), *(["backup"] if backup else []),
            *(["release"] if release else []), "candidate", *([strategy] if strategy in ("canary", "bluegreen") else []), "deploy", "smoke", *(["verify"] if after else [])]


def promote_names(names) -> list[Any]:
    """Promoção: a imagem já foi construída e verificada no ambiente de teste, então o que vem antes dela vira um estágio só."""
    return ["promote", *names[names.index("security") + 1:]]


class StageFailed(Exception):
    pass


class SameApp(urllib.request.HTTPRedirectHandler):
    """Segue o redirecionamento só dentro da própria aplicação. Uma resposta 302 dela não pode fazer o painel visitar outro endereço da rede."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            return None                 # vale o próprio 302
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SameApp)


def http_get(port, path, timeout=3, host="127.0.0.1"):
    t0 = time.time()
    try:
        with OPENER.open(f"http://{host}:{port}{path}", timeout=timeout) as r:
            return r.status, r.read(4096).decode(errors="ignore"), (time.time() - t0) * 1000
    except urllib.error.HTTPError as e:
        return e.code, "", (time.time() - t0) * 1000
    except Exception:  # noqa: BLE001
        return 0, "", (time.time() - t0) * 1000


def wait_healthy(port, path, seconds, log, host="127.0.0.1", ok=lambda st: 200 <= st < 400) -> bool:
    """Pergunta de 0,2 em 0,2 s nos primeiros 5 s, porque a maioria das aplicações sobe logo, e depois uma vez por segundo."""
    start, last, missing = time.time(), 0, 0.0
    while time.time() < start + seconds:
        last, _, _ = http_get(port, path, host=host)
        if ok(last):
            return True
        if missing >= MISSING_SECONDS:      # está no ar e responde "não existe": esperar mais não cria a rota
            break
        pause = 0.2 if time.time() - start < 5 else 1
        missing = missing + pause if last == 404 else 0
        halt.sleep(pause)
    if last == 404:
        log(f"a aplicação está no ar, mas não tem a rota {path} (404). Em Configuração, troque o caminho da verificação de saúde por um que exista, como /")
        return False
    log(f"health check {path} não ficou saudável em {seconds}s (último status: {last or 'sem resposta'})")
    return False
