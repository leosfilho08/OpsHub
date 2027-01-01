"""Porta separada, só para o Prometheus em container alcançar o painel sem expor a interface: as métricas do painel (/metrics), a lista das
aplicações que publicam as próprias (/sd/apps), a leitura de cada uma (/app-metrics/<aplicação>/<réplica>) e os avisos do Alertmanager."""
import hmac
import json
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, Response

from ..errors import PanelError
from .gate import MAX_BODY

PROMETHEUS = "text/plain; version=0.0.4"


def create_metrics_app(panel):
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    def signed(request: Request) -> None:
        token = request.headers.get("authorization", "")[7:]
        if not token or not hmac.compare_digest(token.encode(), panel.monitoring.metrics_token().encode()):
            raise HTTPException(401, "token de métricas inválido")

    async def body(request: Request):
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            raise HTTPException(413, "corpo grande demais")
        return await request.body()
    token = [Depends(signed)]

    @app.get("/healthz")
    def healthz(): return PlainTextResponse("ok")

    @app.get("/metrics", dependencies=token)
    def metrics(names: str = ""): return Response(panel.monitoring.prometheus_text(names == "opsteira"), media_type=PROMETHEUS)

    @app.get("/sd/apps", dependencies=token)
    def apps(request: Request): return Response(json.dumps(panel.monitoring.metrics_targets(request.headers.get("host", ""))), media_type="application/json")

    @app.get("/app-metrics/{app_id:int}/{replica:int}", dependencies=token)
    def one_app(app_id: int, replica: int):
        status, text = panel.monitoring.metrics_relay(app_id, replica)
        return Response(text, status, media_type=PROMETHEUS)

    @app.post("/alertmanager/webhook", dependencies=token)
    def alerts(raw: Annotated[bytes, Depends(body)]):
        try:
            return Response(json.dumps(panel.monitoring.alertmanager_webhook(json.loads(raw or b"{}"))), media_type="application/json")
        except PanelError as e:
            return PlainTextResponse(str(e), e.status)
        except ValueError:
            return PlainTextResponse("JSON inválido", 400)

    @app.exception_handler(HTTPException)
    def refused(request, e):
        return PlainTextResponse("not found" if e.status_code in (404, 405) else e.detail, 404 if e.status_code == 405 else e.status_code)
    return app
