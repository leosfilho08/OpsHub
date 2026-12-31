"""Variáveis do .env.example para o guia: quais a pessoa precisa conferir, quais o painel cria e quais já servem como estão.

Cada linha sai com `main` (aparece aberta na tela), `make` ("laravel" ou "chave": a tela cria um valor sorteado) e `note` (uma frase que explica)."""
import re
from typing import Any

SECRET_NAME = re.compile(r"PASS|SECRET|TOKEN|KEY|CREDENTIAL|PRIVATE|SENHA", re.I)
ADDRESS = re.compile(r"_UR[LI]$|DSN", re.I)
MAX_ENV = 40
OWN_ENV = {"PORT", "APP_VERSION", "NODE_ENV", "HOSTNAME"}        # quem define é o painel ou a imagem
DB_SCHEMES = (("postgres", "postgres"), ("mysql", "mysql"), ("mariadb", "mariadb"), ("mongodb", "mongo"), ("redis", "redis"))
# chaves que só a própria aplicação usa: qualquer valor longo e sorteado serve
OWN_KEY = re.compile(r"^(?:APP_KEY|(?:DJANGO_|FLASK_|APP_|RAILS_)?SECRET(?:_KEY(?:_BASE)?)?|(?:JWT|SESSION|COOKIE|AUTH|NEXTAUTH|BETTER_AUTH|CSRF|HASH|REFRESH_TOKEN|ACCESS_TOKEN|TOKEN|ENCRYPTION)_(?:SECRET|KEY)(?:_KEY)?|JWT_(?:ACCESS|REFRESH)_SECRET)$")
# serviços opcionais: vazio quer dizer que o projeto não usa
OPTIONAL = re.compile(r"^(?:AWS|MAIL|SMTP|REDIS|MEMCACHED|PUSHER|REVERB|SENTRY|MIX|VITE_PUSHER|GOOGLE|GITHUB|FACEBOOK|S3|ABLY|POSTMARK|RESEND|SLACK)_")
PLACEHOLDER = re.compile(r"^(?:$|<.*>|\[.*\]|x{3,}|\.{3}|null|(?:your|seu|sua|my|change|troque|altere|replace|insira|coloque|todo)\b.*|change-?me.*|.*(?:_here|-here|aqui)$)", re.I)
LOCAL = re.compile(r"^https?://(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?::\d+)?(?:/|$)", re.I)
SELF = re.compile(r"^(?:APP|SITE|BASE|PUBLIC|NEXTAUTH|BETTER_AUTH|ROOT|SERVER)_(?:URL|URI)$|^(?:NEXT_PUBLIC|VITE)_(?:APP|SITE|BASE)_URL$")
MODE = re.compile(r"^(?:APP|FLASK|DJANGO|RAILS|RACK|ASPNETCORE|DOTNET)?_?ENV(?:IRONMENT)?$")
DEBUG = re.compile(r"^(?:[A-Z]+_)?DEBUG$")
ON = {"true": "false", "True": "False", "1": "0", "on": "off", "yes": "no"}


def describe(key, value, laravel=False) -> dict[str, Any]:
    """Uma linha do .env.example como a tela mostra. Valor de segredo não vem junto: o do exemplo nunca serve."""
    db = next((engine for scheme, engine in DB_SCHEMES if value.startswith(scheme)), "") if key in ("DATABASE_URL", "MONGODB_URI", "REDIS_URL") else ""
    hidden = bool(SECRET_NAME.search(key)) or bool(ADDRESS.search(key) and (not value or "@" in value or not value.startswith("http")))
    row = {"key": key, "value": "" if hidden else value, "secret": hidden, "database": db, "main": False, "make": "", "note": ""}
    if OWN_KEY.match(key):
        return {**row, "main": True, "make": "laravel" if key == "APP_KEY" and laravel else "chave", "note": "Criada agora, só para esta aplicação."}
    if MODE.match(key) and value.lower() in ("local", "development", "dev"):
        return {**row, "value": "Production" if key.startswith(("ASPNETCORE", "DOTNET")) else "production", "main": True, "note": f"No projeto está «{value}», que é para o computador de quem programa."}
    if laravel and key == "LOG_CHANNEL" and value in ("stack", "single", "daily"):
        return {**row, "value": "stderr", "main": True, "note": "Assim os erros aparecem na aba Logs. No projeto, vão para um arquivo que ninguém vê."}
    if DEBUG.match(key) and value in ON:
        return {**row, "value": ON[value], "main": True, "note": "Ligado, mostraria detalhes internos do programa a qualquer visitante."}
    if SELF.match(key) and (not value or LOCAL.match(value)):
        return {**row, "value": "", "secret": False, "main": True, "note": "O endereço em que as pessoas vão abrir a aplicação. Dá para preencher depois."}
    if db:
        return {**row, "main": True}
    if not OPTIONAL.match(key) and (hidden or PLACEHOLDER.match(value)):
        return {**row, "value": "" if PLACEHOLDER.match(value) else row["value"], "main": True, "note": "O projeto não traz um valor pronto. Preencha se ele usar."}
    if LOCAL.match(value) and not OPTIONAL.match(key):
        return {**row, "main": True, "note": "Aponta para o computador de quem programa. Troque pelo endereço de verdade."}
    return row


def read(text, valid, laravel=False) -> list[Any]:
    """As variáveis do arquivo, na ordem dele."""
    out = {}
    for ln in text.splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", ln)
        if m and m[1] not in OWN_ENV and valid(m[1]) and len(out) < MAX_ENV:
            value = re.sub(r"\s+#.*$", "", m[2]).strip().strip("\"'")[:300]
            out[m[1]] = describe(m[1], value, laravel)
    return list(out.values())
