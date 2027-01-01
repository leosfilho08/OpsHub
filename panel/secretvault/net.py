"""HTTP para falar com os cofres: só JSON, sem seguir redirecionamentos, com limite de tamanho e de tempo."""
import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .base import SecretVaultError

LIMIT = 32 << 20        # um cofre grande, inteiro, cabe com folga
TIMEOUT = 12


class HttpError(SecretVaultError):
    def __init__(self, status, body, message) -> None:
        super().__init__(message)
        self.status, self.body = status, body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kw) -> None:
        return None         # credencial nunca acompanha um redirecionamento


_opener = urllib.request.build_opener(_NoRedirect)
_direct = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))


def _addresses(host) -> list[Any]:
    try:
        return [ipaddress.ip_address(str(i[4][0]).split("%")[0]) for i in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)]
    except (OSError, ValueError):
        return []


def clean_url(url):
    """Endereço base normalizado. HTTP sem TLS só na rede interna; endereços de metadados de nuvem nunca."""
    url = str(url or "").strip().rstrip("/")
    try:
        u = urllib.parse.urlparse(url)
        host = u.hostname
        _ = u.port
    except ValueError:
        host = None
    if not host or u.scheme not in ("http", "https") or u.username or u.query or u.fragment or len(url) > 300:
        raise SecretVaultError("endereço inválido; use algo como https://cofre.exemplo.com.br")
    addresses = _addresses(host)
    if any(a.is_link_local or a.is_multicast or a.is_unspecified for a in addresses):
        raise SecretVaultError("este endereço não pode ser usado como cofre")
    if u.scheme == "http" and not (addresses and all(a.is_loopback or a.is_private for a in addresses)):
        raise SecretVaultError("use https; http só é aceito para um cofre neste computador ou na rede interna")
    return url


def is_local(url) -> bool:
    return all(a.is_loopback for a in _addresses(urllib.parse.urlparse(url).hostname or "") or [ipaddress.ip_address("192.0.2.1")])


def call(method, url, headers=None, data=None, form=None, timeout=TIMEOUT):
    """Faz a chamada e devolve o JSON. Erro HTTP vira `HttpError`, com o corpo já interpretado."""
    head = {"Accept": "application/json", "User-Agent": "Opsteira/1.0", **(headers or {})}
    body = None
    if form is not None:
        body, head["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif data is not None:
        body, head["Content-Type"] = json.dumps(data).encode(), "application/json"
    req = urllib.request.Request(url, data=body, headers=head, method=method)
    host = urllib.parse.urlparse(url).netloc
    try:
        with (_direct if is_local(url) else _opener).open(req, timeout=timeout) as r:
            raw = r.read(LIMIT + 1)
    except urllib.error.HTTPError as e:
        with e:
            raise HttpError(e.code, _json(e.read(1 << 16)), f"o cofre em {host} respondeu com o erro HTTP {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SecretVaultError(f"não consegui falar com o cofre em {host}: {_reason(getattr(e, 'reason', e))}") from None
    if len(raw) > LIMIT:
        raise SecretVaultError("a resposta do cofre é grande demais")
    if not raw:
        return {}
    out = _json(raw)
    if out is None:
        raise SecretVaultError(f"{host} não respondeu como um cofre; confira o endereço")
    return out


def _reason(error) -> str:
    if isinstance(error, ConnectionRefusedError):
        return "ele não está respondendo neste endereço"
    if isinstance(error, TimeoutError):
        return "tempo esgotado"
    if isinstance(error, socket.gaierror):
        return "endereço não encontrado"
    return str(error)[:160]


def _json(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return None
