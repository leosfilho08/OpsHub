"""A aplicação FastAPI: rotas, quem pode chamar cada uma e a tradução dos erros."""
import json
import re
import traceback
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from .. import __version__, routes as routes_pkg
from ..assets import Assets
from ..errors import PanelError, Sent
from ..logs import get_logger
from ..routes import Attachment, Picture, Redirect
from . import replies, terminal
from .gate import Gate, Limits, Refused, Visit

SESSION_PATHS = {"/api/login", "/api/login/mfa", "/api/login/otp", "/api/auth/google/finish"}
WITHOUT_2FA = ("/api/me", "/api/brand")
NOT_FOUND = "rota não encontrada"
NO_STATUS_PAGE = "<!doctype html><meta charset=utf-8><title>Não encontrado</title><p style='font-family:system-ui;margin:48px'>Página de status não encontrada.</p>"


def _from_route(e) -> bool:
    """O erro nasceu em uma função de `panel/routes/`, e não no que ela chamou?"""
    *_, (frame, _) = traceback.walk_tb(e.__traceback__)
    return frame.f_globals.get("__name__", "").startswith(routes_pkg.__name__ + ".")


def _query(request) -> dict[str, Any]:
    return dict(parse_qsl(request.scope["query_string"].decode("latin-1"), keep_blank_values=True))


async def read_visit(request: Request) -> Visit:
    """O pedido com a busca e o corpo já lidos."""
    visit = request.state.visit
    visit.query = _query(request)
    await visit.read(request.receive)
    if visit.raw and not visit.path.startswith("/api/webhooks/"):        # o webhook confere a assinatura do texto original
        try:
            visit.body = json.loads(visit.raw, object_hook=Sent) or Sent()
        except ValueError:
            raise Refused(400, "JSON inválido") from None
    return visit


Asked = Annotated[Visit, Depends(read_visit)]


class Routes:
    """Registra no FastAPI as funções de `panel/routes/`, com a conferência de sessão e de perfil na frente de cada uma."""

    def __init__(self, app, panel) -> None:
        self.app, self.panel, self.subject = app, panel, "Sessão"

    def __call__(self, method, pattern, role=None, client=None, upload=False):       # client: ver clientaccess.py (sem marca = fechado para clientes)
        def deco(fn):
            names = re.findall(r"\{(\w+)\}", pattern)

            def endpoint(visit: Asked, request: Request):
                params = request.path_params
                if role:
                    self._allow(visit, role, client, params, (method, pattern))
                return self._answer(visit, fn(visit, **params))

            async def receiving(request: Request):
                """O corpo é um arquivo: a permissão é conferida antes de receber, e o arquivo some no fim."""
                visit, params = request.state.visit, request.path_params
                visit.query = _query(request)
                try:
                    await run_in_threadpool(self._allow, visit, role, client, params, (method, pattern))
                    await visit.save(request.receive, self.panel.cfg.data_dir)
                    return await run_in_threadpool(lambda: self._answer(visit, fn(visit, **params)))
                except (PanelError, Refused):
                    await visit.discard(request.receive)
                    raise
                finally:
                    if visit.file:
                        Path(visit.file).unlink(missing_ok=True)
            self.app.add_api_route(pattern, receiving if upload else endpoint, methods=[method], response_model=None, name=fn.__name__, summary=f"{method} {pattern}", tags=[self.subject], openapi_extra={
                "parameters": [{"name": n, "in": "path", "required": True, "schema": {"type": "string"}} for n in names],
                "x-perfil": role or "público", "x-organizacoes": bool(client), "security": [{"token": []}] if role else []})
            return fn
        return deco

    def _allow(self, visit, role, client, params, asked) -> None:
        visit.user = user = self.panel.access.auth(visit.token)
        if not user:
            raise PanelError("não autenticado", 401, {"session_expired": True})
        visit.uid = user["username"]
        if user.get("must_2fa") and not visit.path.startswith(WITHOUT_2FA):
            raise PanelError("a política exige verificação em duas etapas: ative em Configurações, Minha conta", 403, {"must_2fa": True})
        self.panel.access.require(user, role)
        self.panel.orgs.client_guard(user, client, params)
        self.panel.access.token_guard(user, *asked, client, params)

    @staticmethod
    def _answer(visit, found):
        if isinstance(found, Redirect):
            return replies.redirect(str(found))
        if isinstance(found, Picture):
            return replies.picture(found, "private, max-age=604800")
        if isinstance(found, Attachment):
            return replies.attachment(found)
        return replies.send(visit, 200, replies.session_reply(visit, found) if visit.path in SESSION_PATHS else found)


def _session_routes(route, panel) -> None:
    @route("POST", "/api/login")
    def login(ctx) -> dict[str, Any]:
        d = ctx.body
        token, user = panel.access.login(str(d.get("username", "")), str(d.get("password", "")), ctx.ip, str(d.get("code", "")), ctx.headers.get("User-Agent", ""), d.get("captcha"))
        return {"token": token, "user": user}

    @route("POST", "/api/logout")
    def logout(ctx) -> dict[str, Any]:
        panel.access.logout(ctx.token)
        ctx.cookies.append(replies.session_cookie(ctx, clear=True))
        return {"ok": True}

    @route("GET", "/api/openapi.json", "viewer")
    def openapi(ctx): return panel.api_schema()


def _pages(app, panel) -> None:
    """O que não é API: a interface, a logo e as páginas de status."""
    assets = Assets()

    @app.get("/brand/logo", include_in_schema=False)
    def logo(visit: Asked):
        found = panel.access.brand_logo_file()
        return replies.picture(found, "public, max-age=86400") if found else replies.error(visit, 404, "sem logo")

    @app.get("/certificado.crt", include_in_schema=False)
    def authority(visit: Asked):
        """O certificado da autoridade deste painel, sem a chave: é público, e quem ainda não confia nele precisa baixar antes de entrar."""
        path = panel.network.lan_dir / "autoridade.crt"
        if not panel.network.lan_on() or not path.is_file():
            return replies.error(visit, 404, "o painel não está aberto na rede local")
        return replies.send(visit, 200, path.read_bytes(), "application/x-x509-ca-cert", {"Content-Disposition": 'attachment; filename="opsteira.crt"'})

    @app.get("/status/{slug:path}", include_in_schema=False)
    def status_page(visit: Asked, slug: str):
        try:
            return replies.send(visit, 200, panel.orgs.public_status_html(slug.strip("/")), "text/html")
        except PanelError:
            return replies.send(visit, 404, NO_STATUS_PAGE, "text/html")

    @app.get("/{path:path}", include_in_schema=False)
    def interface(request: Request):
        visit = request.state.visit
        if visit.path.startswith("/api/"):
            return replies.error(visit, 404, NOT_FOUND)
        return replies.static(visit, assets, visit.path, panel.access.brand_head, panel.access.csp)


def create_app(panel):
    app = FastAPI(title="Opsteira", version=__version__, openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    access, errors = get_logger(panel.cfg.logs_dir, "access"), get_logger(panel.cfg.logs_dir, "panel")
    limits = Limits(panel.cfg)
    app.add_middleware(Gate, panel=panel, limits=limits, access=access, errors=errors)
    panel.api_schema = app.openapi

    routes = Routes(app, panel)
    _session_routes(routes, panel)
    for module in routes_pkg.MODULES:
        routes.subject = module.__name__.rpartition(".")[2]
        module.register(routes, panel)
    terminal.register(app, panel, limits, errors)
    _pages(app, panel)

    @app.exception_handler(Refused)
    def refused(request, e): return replies.error(request.state.visit, e.status, str(e))

    @app.exception_handler(PanelError)
    def expected(request, e): return replies.send(request.state.visit, e.status, {"error": str(e), **e.extra})

    @app.exception_handler(HTTPException)
    def unknown(request, e): return replies.error(request.state.visit, 404 if e.status_code == 405 else e.status_code, NOT_FOUND)

    @app.exception_handler(ValueError)
    def not_a_number(request, e):
        """A rota só converte o que veio no endereço ("/api/apps/abc"). Um erro que nasce mais fundo é defeito do painel: vai para gate.py."""
        if not _from_route(e):
            raise e
        return replies.error(request.state.visit, 400, f"requisição inválida: {e}")
    return app
