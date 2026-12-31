"""Respostas do painel."""
import gzip
import json
import os

from starlette.background import BackgroundTask
from starlette.responses import FileResponse, Response

from .. import security
from ..assets import compressible

GZIP_FROM = 1200
PAGE_CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src http: https:; connect-src 'self'"
PICTURE_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def full_type(ctype) -> str:
    return ctype + ("; charset=utf-8" if (ctype.startswith("text") or ctype == "application/json") and "charset" not in ctype else "")


def send(visit, code, payload, ctype="application/json", headers=None):
    """Texto, bytes, (conteúdo, tipo) ou qualquer coisa que vire JSON."""
    if isinstance(payload, tuple):
        payload, ctype = payload
    data = payload.encode() if isinstance(payload, str) else payload if isinstance(payload, bytes) else json.dumps(payload, default=str, separators=(",", ":")).encode()
    head = {"Vary": "Accept-Encoding", **(headers or {})}
    if len(data) > GZIP_FROM and visit.gzip and compressible(ctype):
        data, head["Content-Encoding"] = gzip.compress(data, 4, mtime=0), "gzip"
    if ctype.startswith("text/html"):
        head.setdefault("Content-Security-Policy", PAGE_CSP)
    out = Response(data, code, head, full_type(ctype))
    for cookie in visit.cookies:
        out.headers.append("Set-Cookie", cookie)
    return out


def error(visit, code, message, headers=None, **extra):
    return send(visit, code, {"error": message, **extra}, headers=headers)


def redirect(where):
    return Response(status_code=302, headers={"Location": where, "Cache-Control": "no-store"})


def picture(found, cache):
    """Imagem enviada por alguém ou vinda de uma loja: aberta sozinha em uma aba, não executa nada."""
    data, ctype = found or (b"", "")
    if not data:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return Response(data, 200, {"Cache-Control": cache, "Content-Security-Policy": PICTURE_CSP}, ctype)


def attachment(found):
    """Um arquivo para salvar, nunca para abrir no navegador. O temporário some depois do envio."""
    path, name = found
    return FileResponse(path, 200, {"Cache-Control": "no-store", "Content-Security-Policy": PICTURE_CSP}, "application/octet-stream", BackgroundTask(os.unlink, path), filename=name)


def static(visit, assets, path, brand_head, csp):
    """Um arquivo da interface ou, para qualquer outro caminho, a página inicial."""
    a, cache = assets.get(path)
    if not a:
        return send(visit, 200, assets.index(brand_head()), "text/html", {"Cache-Control": "no-cache", "Content-Security-Policy": csp()})
    head = {"ETag": a.etag, "Cache-Control": cache, "Vary": "Accept-Encoding"}
    if visit.headers.get("If-None-Match") == a.etag:
        return Response(status_code=304, headers=head)
    if a.gz is not None and visit.gzip:
        return Response(a.gz, 200, {**head, "Content-Encoding": "gzip"}, full_type(a.ctype))
    return Response(a.body, 200, head, full_type(a.ctype))


def session_cookie(visit, value="", clear=False) -> str:
    """HttpOnly (JavaScript não lê), SameSite=Strict, Secure quando o acesso é por HTTPS; sem Max-Age (some ao fechar o navegador)."""
    parts = [f"{security.SESSION_COOKIE}={'' if clear else value}", "Path=/", "HttpOnly", "SameSite=Strict"]
    return "; ".join(parts + ["Max-Age=0"] * clear + ["Secure"] * visit.secure)


def session_reply(visit, found):
    """Navegador do painel (cabeçalho X-TB-Client: web): o token vai num cookie HttpOnly e o corpo traz só o token anti-CSRF. API e CLI continuam
    recebendo o token."""
    if visit.headers.get("X-TB-Client") == "web" and isinstance(found, dict) and found.get("token") and isinstance(found.get("user"), dict):
        visit.cookies.append(session_cookie(visit, found["token"]))
        return {"user": found["user"], "csrf": security.csrf_for(found["token"])}
    return found
