"""Modo demonstração: Docker simulado + repositório de exemplo + histórico de publicações, para conhecer a interface sem Docker."""
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import visits
from .api import serve
from .config import Config
from .service import Panel
from .simulated import SimulatedEngine, SimulatedTofu

PASSWORD = "Demo-Painel-123"


def _git(cwd, *a) -> None:
    env = {"GIT_AUTHOR_NAME": "Ana Souza", "GIT_AUTHOR_EMAIL": "ana@x", "GIT_COMMITTER_NAME": "Ana Souza", "GIT_COMMITTER_EMAIL": "ana@x", "PATH": os.environ["PATH"], "HOME": str(cwd)}
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, env=env)


def seed(p: Panel, repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "Dockerfile").write_text("FROM node:22-alpine\nHEALTHCHECK CMD true\nUSER node\nCMD [\"node\", \"server.js\"]\n")

    def commit(msg, author="Ana Souza", **files) -> None:
        for k, v in files.items():
            (repo / k).write_text(v)
        (repo / "CHANGELOG").write_text(msg)
        _git(repo, "add", "-A")
        subprocess.run(["git", "-c", f"user.name={author}", "-c", "user.email=x@x", "commit", "-q", "-m", msg], cwd=repo, check=True, capture_output=True)

    admin = p.access.auth(p.access.login("admin", PASSWORD)[0])
    commit("Primeira versão da API")
    aid = p.apps.create_app(admin, {"name": "api-pedidos", "repo_url": str(repo), "container_port": 3000, "test_image": "node:22-alpine", "test_command": "npm test"})
    db = p.data.create_database(admin, "pedidos-db", "postgres")
    p.data.link_database(admin, aid, db)
    p.apps.set_env(admin, aid, [{"key": "LOG_LEVEL", "value": "info", "secret": False}, {"key": "JWT_SECRET", "value": "demo-segredo", "secret": True}])

    def run() -> int:
        did = p.deploys.start_deploy("demo", aid)
        p.system.wait_idle(60, paused_ok=True)
        return did
    run()
    commit("Ajusta logs de entrada\n\nTroca console.log por um logger com nível configurável.", "Dora Alves", **{"src_logger.js": "module.exports = (n) => console.log(n)\n"})
    commit("Documenta variáveis de ambiente", "Dora Alves", **{"README.md": "# api-pedidos\n\nVariáveis: LOG_LEVEL, JWT_SECRET\n", "package.json": '{"name": "api-pedidos", "scripts": {"test": "vitest run"}}\n'})
    commit("Adiciona endpoint de relatórios", "Bruno Lima", **{"relatorios.js": "exports.get = () => []\n", "rotas.js": "require('./relatorios')\n"}); run()
    commit("Quebra o health check sem querer", "Bruno Lima", BREAK="1"); run()      # falha no candidato: produção intacta
    commit("Corrige o health check", "Ana Souza"); (repo / "BREAK").unlink(); _git(repo, "add", "-A"); commit("Remove flag de erro"); run()
    commit("Nova versão do cálculo de frete", "Carla Dias"); run()
    p.deploys.start_rollback(admin, aid); p.system.wait_idle(60, paused_ok=True)                                       # rollback manual para a versão anterior
    p.data.create_database(admin, "cache", "redis")
    seed_tests(p, admin, aid)
    seed_phase2(p, admin, repo.parent / "repo-site")
    seed_phase3(p, admin, aid, db)
    for _ in range(4):
        p.system.sample_once()


def seed_tests(p: Panel, admin, aid) -> None:
    """Aba Testes: um do repositório, um pronto e um que só avisa, com alguns resultados."""
    unit = p.testing.test_save(admin, aid, {"name": "Testes da API", "source": "app", "image": "node:22-alpine", "command": "npm ci && npx vitest run --reporter=default --reporter=junit --outputFile.junit=$REPORT_DIR/junit.xml", "locked": True})
    p.testing.test_save(admin, aid, {"name": "Saúde responde", "source": "ready", "kind": "page", "config": {"pages": [{"path": "/health"}]}, "moment": "after", "schedule": "0 7 * * *"})
    p.testing.test_save(admin, aid, {"name": "Tempo de resposta", "source": "ready", "kind": "speed", "config": {"path": "/health", "max_ms": 500}, "blocking": False})
    p.testing.test_save(admin, aid, {"command": "npx vitest run --reporter=junit; exit 1"}, unit)
    for _ in range(2):
        p.testing.start_tests(admin, aid)
        while p.db.one("SELECT 1 FROM test_runs WHERE status IN ('queued','running')"):
            time.sleep(0.05)
        p.testing.test_save(admin, aid, {"command": "npm ci && npx vitest run --reporter=default --reporter=junit --outputFile.junit=$REPORT_DIR/junit.xml"}, unit)


def seed_phase2(p: Panel, admin, repo: Path) -> None:
    """Fase 2: segundo app com 3 réplicas em 2 servidores, domínio com HTTPS, estágios do repositório e aprovação."""
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "Dockerfile").write_text("FROM nginx:alpine\nHEALTHCHECK CMD true\nUSER nginx\n")
    (repo / "opsteira.toml").write_text('[deploy]\napproval = true\n\n[[stage]]\nname = "lint"\nimage = "node:22-alpine"\ncommand = "npm run lint"\n\n'
                                        '[[stage]]\nname = "acessibilidade"\nimage = "node:22-alpine"\ncommand = "npx pa11y-ci"\nallow_failure = true\n')

    def commit(msg, author) -> None:
        (repo / "CHANGELOG").write_text(msg)
        _git(repo, "add", "-A")
        subprocess.run(["git", "-c", f"user.name={author}", "-c", "user.email=x@x", "commit", "-q", "-m", msg], cwd=repo, check=True, capture_output=True)

    def wait_pending(did) -> None:
        end = time.time() + 30
        while time.time() < end and p.deploys.deployment_view(did)["approval"] != "pending":
            time.sleep(0.1)

    s1 = p.machines.add_server(admin, "srv-recife", "127.0.0.1", "deploy", 22)
    s2 = p.machines.add_server(admin, "srv-natal", "127.0.0.1", "deploy", 22)
    try:   # cluster Kubernetes simulado (kubectl de mentira), só para a equipe ver o fluxo na interface
        p.machines.add_cluster(admin, {"name": "k8s-lab", "context": "kind-opsteira", "namespace": "opsteira", "load_mode": "none", "ingress_class": "nginx"})
    except Exception:  # noqa: BLE001
        pass
    commit("Site novo com página de matrículas", "Carla Dias")
    aid = p.apps.create_app(admin, {"name": "site-institucional", "repo_url": str(repo), "container_port": 80, "replicas": 3, "server_ids": [s1, s2], "domain": "site.exemplo.localhost"})
    p.machines.proxy_configure(admin, True, 8080, 8443, "ti@exemplo.com.br")
    did = p.deploys.start_deploy("demo", aid)
    wait_pending(did)
    p.deploys.approve_deployment(admin, did, True)
    p.system.wait_idle(60, paused_ok=True)
    commit("Atualiza banner de matrículas 2027", "Ana Souza")
    did = p.deploys.start_deploy("demo", aid)          # fica aguardando aprovação para mostrar a tela
    wait_pending(did)


def seed_environments(p: Panel, admin, repo: Path) -> None:
    """Ambiente de teste da api-pedidos, com duas mudanças já no teste e ainda não na produção."""
    aid = p.db.one("SELECT id FROM apps WHERE name='api-pedidos'")["id"]
    tid = p.apps.test_env_create(admin, aid, {"db": "postgres", "memory": "256m", "deploy": False})["id"]
    for msg, author in (("Filtro por período nos relatórios", "Bruno Lima"), ("Corrige o total do pedido com desconto", "Ana Souza")):
        (repo / "CHANGELOG").write_text(msg)
        _git(repo, "add", "-A")
        subprocess.run(["git", "-c", f"user.name={author}", "-c", "user.email=x@x", "commit", "-q", "-m", msg], cwd=repo, check=True, capture_output=True)
    p.apps.set_env(admin, tid, [{"key": "LIMITE_DESCONTO", "value": "30", "secret": False}])
    p.deploys.start_deploy("demo", tid)
    p.system.wait_idle(60, paused_ok=True)


def seed_phase3(p: Panel, admin, aid, db) -> None:
    """Fase 3: backups, grupo de variáveis, volume e alertas para mostrar nas telas."""
    p.copies.backup_database(admin, db)
    p.copies.backup_database(admin, db)
    p.copies.backup_panel_now(admin)
    g = p.apps.create_env_group(admin, "smtp-institucional", "Servidor de e-mail usado pelas aplicações")
    gid = g["id"] if isinstance(g, dict) else g
    p.apps.set_group_vars(admin, gid, [{"key": "SMTP_HOST", "value": "smtp.exemplo.com.br", "secret": False}, {"key": "SMTP_PASSWORD", "value": "segredo", "secret": True}], [])
    p.apps.attach_env_group(admin, aid, gid)
    p.apps.set_volumes(admin, aid, [{"name": "uploads", "path": "/app/uploads"}])
    p.monitoring.set_thresholds(admin, {"alert_cpu": 80})


def seed_phase4(p: Panel, admin) -> None:
    """Dados de exemplo das telas de GitHub, Ansible e Verificações (sem rede)."""
    import json
    now = time.time()
    for a in p.db.q("SELECT id FROM apps"):
        p.db.x("INSERT OR REPLACE INTO gh_state(app_id,data,updated_at) VALUES(?,?,?)", (a["id"], json.dumps({"success_ratio": 0.92, "running": 1, "open_pulls": 3, "runs": 25,
               "last": {"conclusion": "success", "name": "CI", "html_url": "https://github.com", "head_sha": "abc1234"}}), now))
    for i, (failed, check, chg) in enumerate([(0, 0, 4), (0, 1, 2), (0, 0, 0)]):
        p.ansible.ansible_report(admin, {"playbook": "site.yml", "started_at": now - (3 - i) * 86400, "duration": 48.2, "check_mode": bool(check), "ok": 64, "changed": chg, "failed": failed,
                                 "unreachable": 0, "skipped": 3, "hosts": [{"name": "painel", "ok": 40, "changed": chg, "failed": 0, "unreachable": 0, "skipped": 1}, {"name": "worker-1", "ok": 24, "changed": 0, "failed": 0, "unreachable": 0, "skipped": 2}], "failures": []})
    p.engine.ext.update({"nginx-legado": {"image": "nginx:1.27", "state": "running", "ports": "0.0.0.0:8080->80/tcp"}, "portainer": {"image": "portainer/portainer-ce", "state": "paused", "ports": ""}, "teste-antigo": {"image": "redis:7", "state": "exited"}})
    p.monitoring.listen_reader = lambda: [("0.0.0.0", 4444)]
    p.monitoring.run_checks()


def seed_phase5(p: Panel, admin, tmp: Path) -> None:
    """Fase 5/6: cron, worker, canário, cliente com status público e uso, e um workspace de infraestrutura simulado."""
    from .infra import PROJECT_INFRA
    cron = p.apps.starter_create(admin, "python-cron", {"name": "relatorio-noturno", "deploy": True})
    p.system.wait_idle(60, paused_ok=True)
    try:
        p.testing.run_job(cron["app_id"], "manual", "demo", wait=True)
    except Exception:  # noqa: BLE001
        pass
    wk = p.apps.starter_create(admin, "node-worker", {"name": "fila-emails", "deploy": True})
    p.system.wait_idle(60, paused_ok=True)
    # horário para publicar: um commit que chegou fora dele e espera na fila
    p.testing.set_timezone(admin, "America/Sao_Paulo")
    p.apps.update_app(admin, wk["app_id"], {"deploy_window": "seg-sex 08:00-18:00"})
    p.deploys._enqueue(p.apps.get_app(wk["app_id"]), trigger="poll", actor="github-poll", seen="4f2a91c7e0b35d68", msg="Envia o aviso de matrícula em lotes")
    p.apps.starter_create(admin, "node-compose", {"name": "mural-turma", "deploy": True})
    p.system.wait_idle(60, paused_ok=True)
    api_id = p.db.one("SELECT id FROM apps WHERE name='api-pedidos'")["id"]
    site_id = p.db.one("SELECT id FROM apps WHERE name='site-institucional'")["id"]
    for name, tags in (("api-pedidos", ["Loja", "Backend"]), ("site-institucional", ["Colégio Exemplo"]), ("fila-emails", ["Backend"])):
        p.db.x("UPDATE apps SET tags=? WHERE name=?", (json.dumps(p.apps.clean_tags(tags), ensure_ascii=False), name))
    c = p.orgs.client_create(admin, {"name": "Colégio Exemplo", "title": "Colégio Exemplo · Serviços digitais", "price_cpu_h": 0.12, "price_gb_h": 0.05, "price_backup_gb": 0.4, "max_apps": 5, "separated": False})
    p.orgs.client_update(admin, c["id"], {"apps": [api_id, site_id, cron["app_id"]]})
    p.access.create_user(admin, "cliente", PASSWORD, "dev", client_id=c["id"], org_admin=True)       # Responsável: entra com a mesma senha, só enxerga o Colégio Exemplo e cuida das pessoas dele
    p.access.create_user(admin, "ana.souza", PASSWORD, "dev", client_id=c["id"])
    p.access.create_user(admin, "bia.lima", PASSWORD, "viewer", client_id=c["id"])
    now = time.time()
    for a in (p.apps.get_app(api_id), p.apps.get_app(site_id)):
        for d in range(30):
            for hrs in range(24):
                ts = now - d * 86400 - hrs * 3600
                down = (d == 9 and hrs < 3 and a["id"] == api_id)
                for _ in range(10):
                    p.orgs._usage_add(a, ts, 18.0 + (hrs % 6) * 4, 210.0 + (hrs % 8) * 12, 0 if down else 1, 1, 22.0)
    p.db.x("INSERT INTO alerts(key,severity,title,detail,since,resolved_at) VALUES(?,?,?,?,?,?)", (f"app.down:{api_id}", "critical", "x", "y", now - 9 * 86400 - 3 * 3600, now - 9 * 86400))
    p.apps.update_app(admin, site_id, {"strategy": "canary"})
    p.cloud.infra_runner = SimulatedTofu()
    p.cloud.infra_bin_override = "/usr/bin/tofu"
    root = PROJECT_INFRA / "tofu"
    if root.is_dir():
        w = p.cloud.infra_create(admin, {"name": "laboratorio", "path": str(root), "var_file": "envs/floci.tfvars"})
        p.cloud.infra_set_vars(admin, w["id"], {"values": {"ssh_public_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAADEMO demo@opsteira", "worker_count": "1"}})
    p.db.set_setting("public_url", "http://127.0.0.1:" + str(p.cfg.port))
    p.network.cert_fn = lambda host, ip, port: {"ok": True, "issuer": "Let's Encrypt", "issued_at": time.time() - 28 * 86400, "expires_at": time.time() + 62 * 86400}
    p.network.certs_tick()


def seed_catalog(p: Panel, admin, tmp: Path) -> None:
    """Armazenamento e catálogo: um 'disco' de mentira (discos reais não existem na demonstração) e as lojas de exemplo dos testes."""
    from . import catalog, catalogspec, storage
    disk = tmp / "ssd-demo"
    disk.mkdir()
    mounts = tmp / "mounts"
    mounts.write_text(f"/dev/nvme0n1p2 / ext4 rw 0 0\n/dev/sdb1 {disk} ext4 rw 0 0\n")
    storage.PROC_MOUNTS = str(mounts)
    storage.FORBIDDEN = tuple(f for f in storage.FORBIDDEN if f != "/tmp")
    storage.TEMPORARY = ("/var/tmp",)         # o disco de mentira mora em /tmp
    lid = p.machines.storage_add(admin, {"name": "ssd-demo", "path": str(disk), "note": "disco de demonstração"})
    fx = Path(__file__).resolve().parent.parent / "tests" / "panel" / "fixtures"
    if (fx / "portainer-templates.json").is_file():
        import json
        for src in p.db.q("SELECT * FROM catalog_sources WHERE name IN ('portainer-oficial','casaos-oficial')"):
            if src["kind"] == "portainer":
                p.catalog._catalog_store(src["id"], catalog.parse_portainer(json.loads((fx / "portainer-templates.json").read_text())))
            else:
                items = []
                for f in sorted((fx / "casaos").glob("*.yml")):
                    spec = catalogspec.normalize_compose(catalog.miniyaml.load(f.read_text()), f.stem)
                    items.append((catalog.slug(f.stem), spec))
                p.catalog._catalog_store(src["id"], items)
    it = next(i for i in p.catalog.catalog_search("MariaDB") if i["source"] == "embutido")
    p.catalog.catalog_install(admin, it["id"], {"name": "mariadb-loja", "storage_id": lid})
    it = next(i for i in p.catalog.catalog_search("Valkey") if i["source"] == "embutido")
    p.catalog.catalog_install(admin, it["id"], {"name": "valkey-loja", "storage_id": lid})
    p.data.create_database(admin, "pg-analytics", "postgres", storage_id=lid)
    p.engine.shared["pull_delay"] = 0.6         # daqui em diante, instalar mostra o andamento como na vida real


def seed_access(p: Panel) -> None:
    """Login: e-mail do admin confirmado, SMTP de mentira (sem envio real) e Google habilitado só para mostrar a tela."""
    p.db.x("UPDATE users SET email='admin@empresa.com.br', email_verified=1 WHERE username='admin'")
    p.db.set_setting("smtp_host", "smtp.demo.invalid")
    p.db.set_setting("smtp_from", "painel@empresa.com.br")
    p.db.set_setting("google_client_id", "123456789012-demo.apps.googleusercontent.com")
    p.db.set_setting("google_client_secret", "demo-secret")
    p.db.set_setting("google_domains", "empresa.com.br")
    p.db.set_setting("google_enabled", "1")


def seed_secops(p: Panel, admin) -> None:
    """DevSecOps de demonstração: exceção com validade, registry, perfil seccomp e política por aplicação."""
    p.engine.shared["registries"] = {"ghcr.io": ("demo-bot", "token-demo")}
    p.security.registry_add(admin, {"name": "GitHub Container Registry", "host": "ghcr.io", "username": "demo-bot", "password": "token-demo"})
    p.security.registry_test(admin, p.db.one("SELECT id FROM registries")["id"])
    p.security.seccomp_put(admin, "web-estrito", {"defaultAction": "SCMP_ACT_ERRNO", "syscalls": [{"names": ["read", "write", "close", "exit_group", "futex", "epoll_wait", "accept4", "socket"], "action": "SCMP_ACT_ALLOW"}]})
    p.security.waiver_add(admin, {"fingerprint": "sca:CVE-2021-23337:lodash@4.17.20", "reason": "sem correção compatível com a versão do Node em uso; migração planejada", "days": 14})
    p.security.waiver_add(admin, {"fingerprint": "tags:MUTABLE-TAG:node:latest", "reason": "imagem de teste interna; será fixada na próxima sprint", "days": 5})
    a = p.db.one("SELECT id FROM apps ORDER BY id LIMIT 1")
    if a:
        p.security.set_sec_policy_app(admin, a["id"], {"preset": "strict", "runtime": {"read_only": True, "tmpfs": ["/var/cache"]}})


def seed_vault(p: Panel, admin) -> None:
    """Cofre de mentira com alguns itens e uma variável da primeira aplicação guardada nele."""
    from .secretvault.simulated import SimulatedProvider
    p.simulated_vaults, p.vaults.vault_client = True, SimulatedProvider
    vars(p.vaults).update(vault_register=lambda *a: None, _hosted_wait=lambda port: True)
    SimulatedProvider.store["cofre-da-equipe"] = {"Banco de produção": {"usuario": "app", "senha": "demo-senha"}, "API de pagamentos": {"token": "demo-token"}, "SMTP": {"usuario": "avisos", "senha": "demo-smtp"}}
    a = p.db.one("SELECT id FROM apps ORDER BY id LIMIT 1")
    p.vaults.vault_create(admin, {"name": "cofre-da-equipe", "kind": "simulado", "secrets": {"password": "demo"}, "app_ids": [a["id"]] if a else []})
    if a:
        p.apps.set_env(admin, a["id"], [{"key": "PAGAMENTOS_TOKEN", "value": "cofre://cofre-da-equipe/API de pagamentos#token", "secret": True}])


def seed_logs(p: Panel) -> None:
    """Linhas de log das últimas horas, com o mesmo pedido passando por mais de uma aplicação, para mostrar a busca."""
    now = time.time()
    for a in p.db.q("SELECT id,name,slug FROM apps WHERE current_deployment_id IS NOT NULL AND kind='web'"):
        name = f"tb-{a['slug']}"
        for i in range(90):
            n = 4100 + i
            p.engine.write_log(name, f"INFO GET /pedidos/{n} 200 {12 + (n * a['id']) % 40} ms", now - 21600 + i * 239 + a["id"])
        p.engine.write_log(name, "WARN fila de e-mails com 128 mensagens", now - 3100 + a["id"])
        p.engine.write_log(name, "ERROR pedido 4187: conexão recusada pelo banco (tentativa 1 de 3)", now - 540 + a["id"])
        p.engine.write_log(name, "INFO pedido 4187 gravado na segunda tentativa", now - 535 + a["id"])


def seed_visits(p: Panel) -> None:
    """Acessos de vários países nas aplicações com domínio, para o globo do Monitoramento."""
    p.db.set_setting("proxy_enabled", "1")
    today = visits.local_day(time.time())
    came = {"BR": 1840, "US": 960, "PT": 512, "DE": 341, "AR": 298, "GB": 260, "IN": 214, "FR": 180, "JP": 122, "CA": 95, "AU": 61, "ZA": 38, "local": 74, "": 9}
    for a in p.db.q("SELECT id FROM apps WHERE domain!=''"):
        p.db.many("INSERT OR REPLACE INTO app_countries(app_id,day,country,hits) VALUES(?,?,?,?)",
                  [(a["id"], today - back, c, 1 + n * (7 + (a["id"] + back) % 5) // 70) for back in range(30) for c, n in came.items()])


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="tb-demo-"))
    os.environ["PANEL_ADMIN_PASSWORD"] = PASSWORD
    cfg = Config(data_dir=tmp / "data", allow_local_repos=True, port_base=24100, background=False,
                 port=int(os.environ.get("PANEL_PORT", "8090")))
    p = Panel(cfg, SimulatedEngine())
    p.health_timeout = 5
    print("Preparando dados de demonstração (alguns segundos)...")
    seed(p, tmp / "repo-demo")
    seed_phase4(p, p.db.one("SELECT * FROM users WHERE role='admin'") and {"username": "admin", "role": "admin"})
    p.db.set_setting("grafana_url", "")
    seed_phase5(p, {"username": "admin", "role": "admin"}, tmp)
    seed_catalog(p, {"username": "admin", "role": "admin"}, tmp)
    seed_secops(p, {"username": "admin", "role": "admin"})
    seed_access(p)
    seed_vault(p, {"username": "admin", "role": "admin"})
    seed_environments(p, {"username": "admin", "role": "admin"}, tmp / "repo-demo")
    seed_logs(p)
    seed_visits(p)
    srv = serve(p)
    p.system.start_background()
    print(f"\nModo DEMONSTRAÇÃO (Docker simulado)  →  http://{cfg.bind}:{cfg.port}\nUsuário: admin   Senha: {PASSWORD}\nCtrl+C para sair.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        p.stop_flag.set()
        p.engine.shutdown()
