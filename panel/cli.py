"""python -m panel            -> sobe o painel
   python -m panel demo       -> modo demonstração (Docker simulado, dados de exemplo)
   python -m panel libs       -> instala as bibliotecas do painel, se faltarem (a partida já faz isso sozinha)
   python -m panel check      -> confere Docker, git e portas
   python -m panel trial [COMMIT]  -> ensaia esta versão com uma cópia do banco, sem mexer no painel que está no ar; com o commit de
                                 antes, deixa combinado voltar a ele se esta versão não abrir de verdade
   python -m panel next-version             -> diz para qual versão o `opsteira.sh update` vai e o que muda nela
   python -m panel metrics-token [arquivo]  -> mostra (ou grava, com permissão 0600) o token do Prometheus
   python -m panel master-key [--new]       -> mostra a chave mestra (cifra dos segredos) ou gera uma para PANEL_MASTER_KEY
   python -m panel master-key --rotate      -> com o painel parado, troca PANEL_MASTER_KEY por PANEL_NEW_MASTER_KEY e cifra tudo de novo
   python -m panel doctor                   -> confere se git, docker, ansible etc. estão instalados e diz como corrigir
   python -m panel email-otp off            -> desliga o código por e-mail no login (SMTP fora do ar e ninguém consegue entrar)
   python -m panel reset-password USUARIO   -> define uma senha nova e provisória para o usuário (acesso perdido e sem e-mail configurado)
   python -m panel restore-panel arquivo.sqlite.gz -> restaura o banco do painel a partir de um backup (com o painel parado)
   python -m panel offsite-restore FOLHA    -> em uma máquina nova: traz o painel e os backups da cópia de fora (com o painel parado)
   python -m panel migrations               -> mostra o formato do banco: o que já foi aplicado e o que falta (não muda nada)
   python -m panel rebuild                  -> em uma máquina nova: recria bancos, volumes, serviços e aplicações a partir dos backups
   python -m panel builder [--key]          -> em outra máquina: testa e constrói para o painel, pela fila no Redis; --key gera a chave da fila
   python -m panel routines                 -> o processo das publicações e das rotinas de fundo; o painel liga sozinho, não rode à mão"""
import os
import shutil
import signal
import sqlite3
import sys
import threading
import time
from pathlib import Path

from . import __version__, bootguard, extras, migrations, releases, routines, snapbin
from .api import serve, serve_metrics
from .config import Config
from .offsite import kit
from .rebuild import restore_panel_file
from .routines import ScreensPanel, leaving_work
from .service import Panel, Visitor
from .updater import default_git
from .vault import Vault, VaultError, available
from .words import count


def rebuild(p) -> int:
    """Recria nesta máquina o que está cadastrado e não existe no Docker daqui, mostrando cada passo."""
    marks = {"ok": "ok", "failed": "FALHOU", "manual": "PENDENTE"}

    def show(step) -> None:
        print(f"[{marks[step['status']]}] {step['name']}: {step['detail']}", flush=True)
    try:
        steps = p.copies.rebuild_run("terminal", log=show)
    except p.Error as e:
        print(f"erro: {e}")
        return 1
    bad = sum(s["status"] != "ok" for s in steps)
    print("Nada a fazer: tudo o que está cadastrado já existe aqui." if not steps else f"\n{len(steps) - bad} de {len(steps)} itens reconstruídos." + (" Resolva os pendentes e rode de novo." if bad else ""))
    return 1 if bad else 0


def first_access(p) -> None:
    """Mostra a senha sorteada do administrador. Só existe no processo que criou o banco."""
    if getattr(p, "generated_admin_password", None):
        print(f"\nPrimeiro acesso → usuário: {p.cfg.admin_user}   senha: {p.generated_admin_password}\n(troque a senha depois do login; ela não será mostrada de novo)")


def lan(p, words) -> int:
    """`panel lan on|off` abre ou fecha o painel no IP da máquina; `panel lan url` mostra só o endereço, para o instalador."""
    if words[:1] in (["on"], ["off"]):
        try:
            p.network.lan_save({"username": "terminal", "role": "admin"}, {"on": words[0] == "on"})
        except p.Error as e:
            print(e)
            return 1
    v = p.network.lan_view()
    if words[:1] == ["url"]:
        print(v["url"])
    elif v["url"]:
        print(f"Painel na rede local: {v['url']}" + (f"\nGrafana na rede local: {v['grafana']}" if v["grafana"] else ""))
        print("Na primeira vez o navegador avisa que não conhece o certificado. Para tirar o aviso, veja Rede, Domínios.")
    else:
        print("O painel só abre nesta máquina" + (f": {v['why']}." if v["why"] else ". Para abrir na rede local: python3 -m panel lan on"))
    return 0


def main(guard):
    try:
        return run(guard)
    except VaultError as e:             # sem a chave ou sem a biblioteca: a causa já vem com o que fazer, sem precisar do rastro
        guard.failed(e)
        print(f"O painel não abriu: {e}", file=sys.stderr, flush=True)
        return 1


def panel_is_open(cfg) -> bool:
    """Trocar o banco ou a chave com o painel ligado estragaria os dois."""
    free = routines.lock(cfg.data_dir)
    if free:
        free.close()
        return False
    print("O painel está ligado. Pare com ./scripts/opsteira.sh down (ou sudo systemctl stop opsteira) e rode de novo.")
    return True


def rotate_env_key(cfg) -> int:
    new = os.environ.get("PANEL_NEW_MASTER_KEY", "")
    if not os.environ.get("PANEL_MASTER_KEY") or not new:
        print("Pare o painel e rode: PANEL_MASTER_KEY=atual PANEL_NEW_MASTER_KEY=nova python3 -m panel master-key --rotate\n(com a chave em data/master.key, troque pela tela Segurança)")
        return 1
    if panel_is_open(cfg):
        return 1
    n = Visitor(cfg).security.rekey(Vault.from_text(new))
    print(f"{count(n, 'segredo cifrado', 'segredos cifrados')} com a chave nova. Troque PANEL_MASTER_KEY pela nova antes de ligar o painel. Guarde a antiga: os backups feitos até agora só abrem com ela.")
    return 0


def run(guard):
    cfg = Config()
    extras.open_path(cfg.data_dir)
    snapbin.open_folder(cfg.data_dir)
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        from .demo import main as demo
        return demo()
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        p: Panel = Visitor(cfg)
        ok, ver = p.engine.available()
        print(f"Docker: {'ok ' + ver if ok else 'INDISPONÍVEL'} · git: {'ok' if shutil.which('git') else 'AUSENTE'}")
        return 0 if ok and shutil.which("git") else 1
    if len(sys.argv) > 1 and sys.argv[1] == "trial":
        from .trial import rehearse
        ok, why = rehearse(bootguard.ROOT, cfg.data_dir) if cfg.db_path.exists() else (True, "")
        if ok and len(sys.argv) > 2:
            bootguard.announce(cfg.data_dir, sys.argv[2], bootguard.git("rev-parse", "HEAD"))
        print("Esta versão abre." if ok else f"Esta versão não abriu no ensaio: {why}")
        return 0 if ok else 1
    if len(sys.argv) > 1 and sys.argv[1] == "migrations":
        if not cfg.db_path.exists():
            print("o banco ainda não existe (ele é criado na primeira execução do painel)")
            return 1
        for number, name, when in migrations.status(cfg.db_path):
            print(f"[{'aplicada' if when else 'falta'}] {number} {name}" + (f" ({time.strftime('%d/%m/%Y %H:%M', time.localtime(when))})" if when else ""))
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "next-version":
        print("\n".join(releases.next_version(cfg, lambda *a: default_git(a), bootguard.ROOT)))
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "master-key":
        if "--rotate" in sys.argv:
            return rotate_env_key(cfg)
        if "--new" in sys.argv:
            print(Vault.generate_key())
            return 0
        v, src = Vault.load(cfg.data_dir, create=False)
        if v is None:
            print("ainda não existe chave mestra (ela é criada na primeira execução do painel)")
            return 1
        import base64
        print(base64.urlsafe_b64encode(v.key).decode().rstrip("="))
        print(f"(origem: {src}) Guarde esta chave fora desta máquina: sem ela, os backups do painel não podem ser lidos.", file=sys.stderr)
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "doctor":
        if not available():             # sem ela nem o diagnóstico completo abre
            print("[FALTA] Biblioteca de criptografia (AES-256-GCM)\n        corrigir: sudo apt install -y python3-cryptography")
            return 1
        r = Visitor(cfg).system.doctor()
        for i in r["items"]:
            print(f"[{'ok' if i['ok'] else ('FALTA' if i['required'] else 'opcional')}] {i['name']}" + (f" — {i['detail']}" if i["detail"] else "") + (f"\n        corrigir: {i['fix']}" if i["fix"] else ""))
        print("\nPronto para uso." if r["ok"] else f"\nAinda falta: {count(r['required_missing'], 'item obrigatório', 'itens obrigatórios')}.")
        return 0 if r["ok"] else 1
    if len(sys.argv) > 2 and sys.argv[1] == "email-otp":
        if sys.argv[2] != "off":
            print("uso: python -m panel email-otp off")
            return 1
        Visitor(cfg).db.set_setting("email_otp_mode", "off")
        print("Código por e-mail desligado. Reative em Acesso e login quando o SMTP estiver funcionando.")
        return 0
    if len(sys.argv) > 2 and sys.argv[1] == "reset-password":
        p = Visitor(cfg)
        try:
            pw = p.access.reset_password_local(sys.argv[2])
        except p.Error as e:
            print(f"erro: {e}")
            return 1
        print(f"Senha provisória de {sys.argv[2]}: {pw}\n(sessões encerradas; troque a senha depois de entrar. Se o login estiver bloqueado por captcha de um provedor fora do ar: PANEL_CAPTCHA=off)")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] in ("restore-panel", "offsite-restore") and panel_is_open(cfg):
        return 1
    if len(sys.argv) > 2 and sys.argv[1] == "restore-panel":
        try:
            saved = restore_panel_file(cfg, sys.argv[2])
        except ValueError as e:
            print(e)
            return 1
        if saved:
            print(f"banco atual guardado em {saved}")
        print(f"restaurado em {cfg.db_path}. Garanta que a chave mestra seja a mesma de quando o backup foi feito (data/master.key ou PANEL_MASTER_KEY).\n"
              "Em uma máquina nova, rode agora: python -m panel rebuild")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "offsite-restore":
        return kit.main(cfg, sys.argv[2:], restore_panel_file)
    if len(sys.argv) > 1 and sys.argv[1] == "rebuild":
        return rebuild(Visitor(cfg))
    if len(sys.argv) > 1 and sys.argv[1] == "metrics-token":
        p = Visitor(cfg)
        tok = p.monitoring.metrics_token()
        if len(sys.argv) > 2:
            fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(tok)
            os.chmod(sys.argv[2], 0o644)   # o Prometheus roda em container com outro usuário e precisa ler; o token só vale para /metrics
            print(f"token gravado em {sys.argv[2]}")
            first_access(p)                # se este comando criou o painel, a senha só aparece aqui
        else:
            print(tok)
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "lan":
        return lan(Visitor(cfg), sys.argv[2:])
    apart = cfg.background and cfg.routines_process
    p = (ScreensPanel if apart else Panel)(cfg)
    ok, ver = p.engine.available()
    if ok:
        p.engine.ensure_network()
    srv = serve(p)
    try:
        msrv = p.monitoring.metrics_listener = serve_metrics(p)
    except OSError as e:
        msrv = None
        print(f"Métricas (Prometheus) desligadas: a porta não abriu ({e})")
    if msrv:
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        print(f"Métricas (Prometheus) em http://{msrv.server_address[0]}:{msrv.server_port}/metrics — somente com o token de métricas")
    p.network.lan_start(srv)
    p.system.update_undone()
    p.monitoring.inbox_catch_up()
    if cfg.background:
        p.system.start_background()
        if not apart:
            threading.Thread(target=p.copies.rebuild_alert, daemon=True).start()
    print(f"Opsteira {__version__}  →  {'https' if getattr(srv, 'is_tls', False) else 'http'}://{cfg.bind}:{cfg.port}")
    print(f"Chave mestra dos segredos: {p.db.key_source or 'sem cifra'} · logs em {cfg.logs_dir}")
    print(f"Docker: {'ok ' + ver if ok else 'INDISPONÍVEL (o painel abre, mas as publicações vão falhar)'}")
    first_access(p)
    def stop(*_) -> None:
        print("\nencerrando...")
        p.stop_flag.set()
        p.machines.terminal_shutdown()
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    # uma versão em que as rotinas não abrem também é desfeita pelo vigia
    srv.service_actions = (lambda: p.routines.up.is_set() and guard.serving()) if apart else guard.serving
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop()
    if apart and leaving_work(cfg.data_dir):
        return 0
    if apart:
        p.routines.stop()
    p.system.wait_idle(20)   # deixa pipelines em andamento terminarem (até 20 s) antes de fechar
    try:
        p.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass
    return 0
