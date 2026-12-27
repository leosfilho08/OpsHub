"""Diagnóstico específico para as falhas reais vistas na máquina do Léo (logs copiados de publicações de verdade)."""
import pytest

from panel import diagnose

PF_PORT = "✔ Dockerfile Dockerfile encontrado\n⚠ a porta configurada (3000) não está no EXPOSE do Dockerfile (8080); se o health check falhar, confira a porta"
PF_NO_EXPOSE = "✔ Dockerfile Dockerfile encontrado\nℹ o Dockerfile não tem EXPOSE; se este programa não for um site (terminal ou tarefa), mude o Tipo da aplicação para worker ou cron"
CAND_WEB = "candidato iniciado em 127.0.0.1:23000; aguardando health check /health\nhealth check /health não ficou saudável em 45s (último status: sem resposta)\n✘ candidato não ficou saudável; produção NÃO foi alterada"
CAND_TERMINAL = CAND_WEB + "\n=== Sistema de Biblioteca ===\n1. Cadastrar usuário\nEscolha uma opção: Traceback (most recent call last):\nEOFError: EOF when reading a line"
SCAN = ("⚠ [HISTORY high] segredo no HISTÓRICO do Git: Senha fixa no código — tests/test_web.py (commit 084178d0c1) → troque a credencial\n"
        "✘ [SECRETS high] possível segredo: Senha fixa no código — tests/test_web.py:30 → remova do código  (id: secrets:senha-fixa:tests/test_web.py)\n"
        "✘ 1 possível(is) segredo(s) no código/histórico; corrija ou peça uma exceção com validade a um administrador.")


def test_porta_errada_diz_qual_porta_usar():
    r = diagnose.refine(diagnose.analyze("candidate", CAND_WEB), PF_PORT)
    assert r["matched"] == "wrong_port" and r["confidence"] == "alta"
    assert "3000" in r["cause"] and "8080" in r["cause"]
    assert "de 3000 para 8080" in r["fix"][0]


def test_programa_de_terminal_nao_e_site():
    r = diagnose.refine(diagnose.analyze("candidate", CAND_TERMINAL), PF_NO_EXPOSE)
    assert r["matched"] == "app_not_web"
    assert "Sem porta" in " ".join(r["fix"])


def test_sem_expose_mas_sem_sinal_de_terminal_continua_porta_errada():
    r = diagnose.refine(diagnose.analyze("candidate", CAND_WEB), PF_NO_EXPOSE)
    assert r["matched"] == "wrong_port"


def test_segredo_aponta_arquivo_e_linha():
    r = diagnose.refine(diagnose.analyze("scan", SCAN), "", SCAN)
    assert r["matched"] == "secret_in_code"
    assert "tests/test_web.py:30" in r["cause"] and "linha 30" in r["fix"][0]
    assert any("exceção com validade" in f for f in r["fix"])      # arquivo de teste: sugere exceção
    assert any("084178d" in f for f in r["fix"])                    # menciona o histórico do Git


def test_app_web_normal_sem_aviso_nao_e_alterado():
    r = diagnose.analyze("candidate", CAND_WEB)
    assert diagnose.refine(dict(r), "✔ tudo certo") == r


def test_erro_interno_nao_e_porta_errada():
    r = diagnose.analyze("candidate", "health check / não ficou saudável em 45s (último status: 500)\n✘ candidato não ficou saudável; produção NÃO foi alterada")
    assert r["matched"] == "app_5xx" and "porta" not in r["cause"]


@pytest.mark.parametrize("line,rule", [
    ("KeyError: 'CHAVE_DA_LOJA'", "missing_env"),
    ("sqlite3.OperationalError: unable to open database file", "file_db"),
    ("Illuminate\\Encryption\\MissingAppKeyException: No application encryption key has been specified.", "laravel_key"),
    ("ModuleNotFoundError: No module named 'cv2'", "py_missing_main"),
    ("Your Composer dependencies require a PHP version \">= 8.4.0\". You are running 8.3.1.", "lang_version"),
    ("Warning: to view this Streamlit app on a browser, run it with: streamlit run app.py", "streamlit"),
])
def test_a_causa_do_log_vale_mais_que_nao_respondeu(line, rule):
    assert diagnose.analyze("candidate", line + "\n" + CAND_WEB)["matched"] == rule


def test_variavel_que_falta_aparece_pelo_nome():
    assert "CHAVE_DA_LOJA" in diagnose.analyze("candidate", "KeyError: 'CHAVE_DA_LOJA'\n" + CAND_WEB)["cause"]


def test_erro_desconhecido_mostra_a_linha():
    assert "deu ruim" in diagnose.analyze("candidate", "Error: deu ruim na partida")["cause"]


@pytest.mark.parametrize("stage,log,rule,says", [
    ("build", "npm warn tar TAR_ENTRY_ERROR ENOSPC: no space left on device, write\nnpm error A complete log of this run", "disk", "espaço em disco"),
    ("preflight", "✔ imagem base python:3.12-slim: cópia local reaproveitada (sem consultar o registry)\n✘ pouco espaço em disco (0.2 GB livres); o build falharia no meio", "disk", "espaço em disco"),
    ("build", "npm error code SELF_SIGNED_CERT_IN_CHAIN\nnpm error request to https://registry.npmjs.org/x failed, reason: self-signed certificate in certificate chain", "net_tls", "certificado"),
    ("build", "> x@1.0.0 build\n> bun run build.ts\n\nsh: bun: not found\nnpm error Lifecycle script `build` failed", "no_program", "«bun»"),
    ("build", "/bin/sh: 1: poetry: not found", "no_program", "«poetry»"),
    ("build", "error: Multiple top-level packages discovered in a flat-layout: ['app', 'data'].\nERROR: Failed to build", "py_folders", "várias pastas"),
    ("candidate", "  VITE v8.0.0  ready in 300 ms\n  ➜  Local:   http://localhost:5173/\n  ➜  Network: use --host to expose\nhealth check / não ficou saudável em 45s (último status: sem resposta)", "dev_server", "localhost"),
    ("candidate", "[SUCCESS] Docusaurus website is running at: http://localhost:3000/\nhealth check / não ficou saudável em 45s", "dev_server", "localhost"),
    ("candidate", " * Running on all addresses (0.0.0.0)\n * Running on http://127.0.0.1:5000\nhealth check / não ficou saudável em 45s", "wrong_port", "não respondeu"),
    ("candidate", "candidato iniciado em 127.0.0.1:23000; aguardando health check /\nhealth check / não ficou saudável em 45s", "wrong_port", "não respondeu"),
    ("build", "npm error code ERESOLVE\nnpm error ERESOLVE unable to resolve dependency tree", "npm_install", "dependências do Node")])
def test_the_real_cause_comes_first(stage, log, rule, says):
    r = diagnose.analyze(stage, log)
    assert r["matched"] == rule and says in r["cause"] and r["evidence"]
