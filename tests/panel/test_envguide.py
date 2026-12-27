"""Variáveis do .env.example: o que aparece aberto no guia, o que o painel cria e o que troca para produção."""
from panel import envguide


def rows(text, laravel=False):
    return {r["key"]: r for r in envguide.read(text, lambda k: True, laravel)}


def test_laravel_example_is_ready_for_production():
    r = rows("APP_ENV=local\nAPP_KEY=\nAPP_DEBUG=true\nAPP_URL=http://localhost\nLOG_CHANNEL=stack\nMAIL_HOST=127.0.0.1\nMAIL_PASSWORD=null\nBCRYPT_ROUNDS=12\n", True)
    assert (r["APP_ENV"]["value"], r["APP_DEBUG"]["value"], r["LOG_CHANNEL"]["value"]) == ("production", "false", "stderr")
    assert r["APP_KEY"]["make"] == "laravel" and r["APP_KEY"]["secret"]
    assert r["APP_URL"]["value"] == "" and not r["APP_URL"]["secret"]
    assert {k for k, v in r.items() if v["main"]} == {"APP_ENV", "APP_KEY", "APP_DEBUG", "APP_URL", "LOG_CHANNEL"}


def test_secret_of_the_example_never_goes_to_the_screen():
    r = rows("API_TOKEN=abc123\nDATABASE_URL=postgres://ana:senha@localhost/loja\nJWT_SECRET=troque-isto\n")
    assert all(r[k]["value"] == "" and r[k]["secret"] for k in r)
    assert r["DATABASE_URL"]["database"] == "postgres" and r["JWT_SECRET"]["make"] == "chave"


def test_what_already_works_stays_folded_and_the_panel_keeps_its_own():
    r = rows("PORT=3000\nNODE_ENV=development\nTIMEOUT=30 # segundos\nPAYMENT_URL=http://localhost:4000\nNOME=seu nome\n")
    assert "PORT" not in r and "NODE_ENV" not in r
    assert r["TIMEOUT"]["value"] == "30" and not r["TIMEOUT"]["main"]
    assert r["PAYMENT_URL"]["main"] and r["NOME"]["value"] == "" and r["NOME"]["main"]
