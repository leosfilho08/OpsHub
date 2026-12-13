"""python -m panel            -> sobe o painel
   python -m panel demo       -> modo demonstração (Docker simulado, dados de exemplo)
   python -m panel check      -> confere Docker, git e portas
   python -m panel metrics-token [arquivo]  -> mostra (ou grava, com permissão 0600) o token do Prometheus"""
import shutil
import sys

from . import __version__
from .api import serve, serve_metrics
from .config import Config
from .service import Panel


def main():
    cfg = Config()
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        from .demo import main as demo
        return demo()
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        p = Panel(cfg)
        ok, ver = p.engine.available()
        print(f"Docker: {'ok ' + ver if ok else 'INDISPONÍVEL'} · git: {'ok' if shutil.which('git') else 'AUSENTE'}")
        return 0 if ok and shutil.which("git") else 1
    if len(sys.argv) > 1 and sys.argv[1] == "metrics-token":
        import os
        p = Panel(cfg)
        tok = p.metrics_token()
        if len(sys.argv) > 2:
            fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(tok)
            os.chmod(sys.argv[2], 0o644)   # o Prometheus roda em container com outro usuário e precisa ler; o token só vale para /metrics
            print(f"token gravado em {sys.argv[2]}")
        else:
            print(tok)
        return 0
    p = Panel(cfg)
    ok, ver = p.engine.available()
    if ok:
        p.engine.ensure_network()
    srv = serve(p)
    msrv = serve_metrics(p)
    if msrv:
        import threading
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        print(f"Métricas (Prometheus) em http://{cfg.metrics_bind}:{cfg.metrics_port}/metrics — somente com o token de métricas")
    if cfg.background:
        p.start_background()
    print(f"Terabits Panel {__version__}  →  http://{cfg.bind}:{cfg.port}")
    print(f"Docker: {'ok ' + ver if ok else 'INDISPONÍVEL (o painel abre, mas os deploys vão falhar)'}")
    if getattr(p, "generated_admin_password", None):
        print(f"\nPrimeiro acesso → usuário: {cfg.admin_user}   senha: {p.generated_admin_password}\n(troque a senha depois do login; ela não será mostrada de novo)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrando...")
        p.stop_flag.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
