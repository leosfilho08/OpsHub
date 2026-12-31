"""Servidores do painel: a interface com a API e, em outra porta, as métricas. O que cada parte faz está em `panel/web/`."""
from .web.app import create_app
from .web.metrics import create_metrics_app
from .web.server import PanelServer


def serve(panel, bind=None, port=None):
    return PanelServer(create_app(panel), bind or panel.cfg.bind, panel.cfg.port if port is None else port, panel.cfg.tls_cert, panel.cfg.tls_key)


def serve_metrics(panel):
    """None quando a porta de métricas está desligada."""
    address = panel.monitoring.metrics_address()
    return PanelServer(create_metrics_app(panel), *address) if address else None
