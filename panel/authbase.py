"""Peças comuns do acesso: endereços, limites e o envio de formulários para serviços externos."""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import security

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CAPTCHA_VERIFY = {
    "turnstile": "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    "hcaptcha": "https://api.hcaptcha.com/siteverify",
    "recaptcha": "https://www.google.com/recaptcha/api/siteverify",
}
EXTERNAL = tuple(CAPTCHA_VERIFY)
CSP_EXTRA = {   # origens que cada captcha externo precisa (só entram na CSP quando ele está ativo)
    "turnstile": {"script": ["https://challenges.cloudflare.com"], "connect": ["https://challenges.cloudflare.com"], "style": []},
    "hcaptcha": {"script": ["https://js.hcaptcha.com", "https://*.hcaptcha.com", "https://hcaptcha.com"], "connect": ["https://*.hcaptcha.com", "https://hcaptcha.com"], "style": ["https://*.hcaptcha.com", "https://hcaptcha.com"]},
    "recaptcha": {"script": ["https://www.google.com/recaptcha/", "https://www.gstatic.com/recaptcha/"], "connect": ["https://www.google.com"], "style": []},
}
RESET_TTL = 1800
GENERIC_FORGOT = ("Se existir uma conta com esse usuário ou e-mail e ela tiver um e-mail verificado, enviamos um link para criar uma nova senha "
                  "(vale por 30 minutos e só pode ser usado uma vez). Confira também a caixa de spam.")


def post_form(url, data, timeout=10):
    """POST application/x-www-form-urlencoded → JSON. Erros HTTP com corpo JSON são devolvidos (o chamador decide)."""
    req = urllib.request.Request(security.http_only(url), data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            raise OSError(f"HTTP {e.code}") from None


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def jwt_claims(tok: str) -> dict:
    """Lê o payload do id_token. A assinatura NÃO é conferida de propósito: o token vem direto do endpoint de token do Google
    por TLS, o que a especificação OpenID Connect (Core §3.1.3.7) aceita no lugar da verificação da assinatura."""
    try:
        p = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    except Exception as e:  # noqa: BLE001
        raise ValueError("id_token ilegível") from e
