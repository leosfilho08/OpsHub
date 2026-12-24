"""Diagnóstico específico para as falhas reais vistas na máquina do Léo (logs copiados de deploys de verdade)."""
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
    assert "worker" in " ".join(r["fix"])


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
