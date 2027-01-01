"""Diagnóstico de erros do pipeline (rede/DNS/proxy…), repetição de falhas passageiras, teste de conexão e central de notificações."""
import itertools
import json
import threading
import time

import pytest

from helpers import ADMIN_PW, new_app, deploy
from panel import diagnose, gitops, inbox, problems
from panel.imagescan import origins
from panel.inbox import settle_problems
from panel.service import PanelError

CASE_PROXY = "✘ erro inesperado: GitError: fatal: unable to access 'https://***@github.com/leosfilho08/Calculadora-WebDeploy/': Could not resolve host: Rede10"


@pytest.fixture(autouse=True)
def _no_wait(panel):
    panel.retry_delays = (0, 0, 0)


@pytest.fixture
def dev(panel, admin):
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    return panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])


@pytest.fixture
def viewer(panel, admin):
    panel.create_user(admin, "view1", "View-Senha-12345", "viewer")
    return panel.auth(panel.login("view1", "View-Senha-12345")[0])


# ------------------------------------------------------------------ diagnóstico
def test_erro_da_captura_de_tela_agora_e_reconhecido():
    r = diagnose.analyze("source", CASE_PROXY)
    assert r["matched"] == "net_dns" and r["category"] == "rede" and r["transient"] is True
    assert "Rede10" in r["cause"] and "PROXY" in r["cause"] and "github.com" in r["cause"]
    assert any("http.proxy" in f for f in r["fix"])
    assert r["summary"].startswith("Código falhou:") and "Rede10" in r["summary"]
    assert r["first_error"].startswith("fatal: unable to access")
    assert "***@" in " ".join(r["evidence"])                              # o token continua mascarado


def test_dockerfile_ausente_e_reconhecido():
    r = diagnose.analyze("preflight", "✔ 1 destino(s)\n✘ Dockerfile não encontrado: Dockerfile (pasta .); confira a configuração da pipeline")
    assert r["matched"] == "no_dockerfile" and r["category"] == "configuração" and r["transient"] is False


def test_dns_puro_nao_acusa_proxy():
    r = diagnose.analyze("source", "fatal: unable to access 'https://github.com/a/b/': Could not resolve host: github.com")
    assert r["matched"] == "net_dns" and "PROXY" not in r["cause"] and "github.com" in r["cause"]


@pytest.mark.parametrize("stage,log,rid,transient", [
    ("source", "fatal: unable to access 'https://github.com/a/b/': Failed to connect to github.com port 443: Connection timed out", "net_timeout", True),
    ("source", "error: RPC failed; curl 56 GnuTLS recv error\nfatal: early EOF", "net_timeout", True),
    ("source", "fatal: unable to access 'https://x/': The requested URL returned error: 503", "net_timeout", True),
    ("source", "fatal: unable to access 'https://x/': SSL certificate problem: unable to get local issuer certificate", "net_tls", False),
    ("source", "fatal: Remote branch release not found in upstream origin", "git_branch", False),
    ("build", "docker: Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", "docker_daemon", False),
    ("source", "remote: HTTP Basic: Access denied\nfatal: Authentication failed for 'https://gitlab.com/a/b.git/'", "git_auth", False),
    ("test", "FAIL src/app.test.js\nTests: 2 failed", "test_failed", False),
])
def test_novas_regras(stage, log, rid, transient):
    r = diagnose.analyze(stage, log)
    assert r["matched"] == rid and r["transient"] is transient and r["summary"] and r["fix"]


def test_resumo_mesmo_sem_regra_aponta_a_linha_do_erro():
    r = diagnose.analyze("build", "Step 1/4\nStep 2/4\nerror: algo muito estranho aconteceu aqui\nlimpando")
    assert r["matched"] is None and "algo muito estranho" in r["summary"] and "algo muito estranho" in r["first_error"]
    assert diagnose.analyze("build", "")["summary"] == "Build falhou; não encontrei a linha do erro no log."


def test_segredos_nunca_aparecem_no_resumo():
    tok = "ghp_" + "a" * 36
    r = diagnose.analyze("source", f"fatal: Authentication failed token={tok} password=abc123456")
    blob = json.dumps(r)
    assert tok not in blob and "abc123456" not in blob


def test_transitorio_so_para_falha_de_rede():
    assert diagnose.is_transient("Could not resolve host: x") and diagnose.is_transient("Connection reset by peer")
    assert not diagnose.is_transient("Authentication failed") and not diagnose.is_transient("SyntaxError: x")


# ------------------------------------------------------------------ repetição só de falha passageira
def test_falha_passageira_de_rede_e_repetida_e_o_deploy_passa(panel, admin, repo, monkeypatch):
    real, calls = gitops.sync, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) < 3:
            raise gitops.GitError("fatal: unable to access 'https://***@github.com/x/y/': Could not resolve host: github.com")
        return real(*a, **k)
    monkeypatch.setattr(gitops, "sync", flaky)
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success" and len(calls) == 3
    log = [s for s in d["stages"] if s["name"] == "source"][0]["log"]
    assert "falha passageira de rede" in log and "tentando de novo (2/3)" in log and "tentando de novo (3/3)" in log


def test_erro_de_verdade_nao_e_repetido(panel, admin, repo, monkeypatch):
    calls = []

    def bad(*a, **k):
        calls.append(1)
        raise gitops.GitError("fatal: Authentication failed for 'https://***@github.com/x/y/'")
    monkeypatch.setattr(gitops, "sync", bad)
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "failed" and len(calls) == 1


def test_rede_fora_do_ar_falha_depois_das_tentativas_com_diagnostico(panel, admin, repo, monkeypatch):
    calls = []

    def down(*a, **k):
        calls.append(1)
        raise gitops.GitError(CASE_PROXY.split("GitError: ")[1])
    monkeypatch.setattr(gitops, "sync", down)
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "failed" and len(calls) == 3
    diag = panel.diagnosis_for(d["id"])
    assert diag["matched"] == "net_dns" and "Rede10" in diag["summary"]
    full = [s for s in d["stages"] if s["name"] == "source"][0]["log"]
    assert "Could not resolve host: Rede10" in full                        # o log completo continua exposto
    assert full.count("tentando de novo") == 2


# ------------------------------------------------------------------ teste de conexão do repositório
def test_net_check_aponta_proxy_que_nao_resolve(panel, admin, dev, viewer, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://github.com/a/b.git' WHERE id=?", (aid,))
    seen = {}

    def resolve(host):
        seen.setdefault("hosts", []).append(host)
        if host == "rede10":
            raise OSError("Name or service not known")
        return ["140.82.112.3"]
    monkeypatch.setattr(panel, "_net_resolve", resolve)
    monkeypatch.setattr(panel, "_net_connect", lambda h, p: True)
    monkeypatch.setattr(panel, "_net_proxies", lambda: [{"source": "git config http.proxy", "value": "http://***@rede10:3128", "raw": "http://user:senha@rede10:3128"}])
    r = panel.net_check(dev, aid)
    assert r["host"] == "github.com" and r["steps"][0]["ok"] and "rede10" in r["verdict"]
    assert r["proxies"][0]["resolves"] is False and "senha" not in json.dumps(r)             # credenciais do proxy mascaradas
    assert any("unset http.proxy" in a for a in r["advice"])
    with pytest.raises(PanelError):
        panel.net_check(viewer, aid)
    assert any(a["action"] == "diagnostico.rede" for a in panel.audit_log())


def test_net_check_distingue_dns_de_sem_internet(panel, admin, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://github.com/a/b.git' WHERE id=?", (aid,))
    monkeypatch.setattr(panel, "_net_proxies", lambda: [])
    monkeypatch.setattr(panel, "_net_resolve", lambda h: (_ for _ in ()).throw(OSError("falhou")))
    monkeypatch.setattr(panel, "_net_connect", lambda h, p: True)
    assert "DNS" in panel.net_check(admin, aid)["verdict"]
    monkeypatch.setattr(panel, "_net_connect", lambda h, p: (_ for _ in ()).throw(OSError("sem rota")))
    assert "sem acesso à internet" in panel.net_check(admin, aid)["verdict"]
    monkeypatch.setattr(panel, "_net_resolve", lambda h: ["1.2.3.4"])

    def only_cloudflare(h, p):
        if h != "1.1.1.1":
            raise OSError("filtrado")
        return True
    monkeypatch.setattr(panel, "_net_connect", only_cloudflare)
    assert "não abre" in panel.net_check(admin, aid)["verdict"]


def test_net_check_so_testa_servidores_de_rede_validos(panel, admin, repo):
    aid = new_app(panel, admin, repo)                                       # repositório local
    with pytest.raises(PanelError):
        panel.net_check(admin, aid)
    for bad in ("http://127.0.0.1/x", "http://169.254.169.254/latest", "https://a..b/x", "file:///etc/passwd", ""):
        assert diagnose.repo_host(bad) is None


def test_net_check_nao_trava_com_dns_lento(panel, admin, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://github.com/a/b.git' WHERE id=?", (aid,))
    monkeypatch.setattr(panel, "_net_proxies", lambda: [])
    monkeypatch.setattr(diagnose, "_with_timeout", lambda fn, s: (_ for _ in ()).throw(TimeoutError("sem resposta")))
    t0 = time.time()
    r = panel.net_check(admin, aid)
    assert time.time() - t0 < 3 and not r["steps"][0]["ok"]


# ------------------------------------------------------------------ central de notificações
def items(panel, user, **kw):
    return panel.inbox_list(user, **kw)["items"]


def test_deploy_ok_e_falha_viram_notificacoes_com_link(panel, admin, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    it = items(panel, admin)[0]
    assert it["event"] == "deploy.success" and it["severity"] == "success" and it["link"] == f"#/apps/{aid}/pipelines/{d['id']}" and it["app_name"] == "demo-app"
    repo.commit("quebra", **{"opsteira.toml": "[app]\nport = 99999\n"})
    d2 = deploy(panel, aid)
    assert d2["status"] == "failed"
    it = items(panel, admin)[0]
    assert it["severity"] == "critical" and "falhou" in it["title"] and "Falhou em: Código" in it["body"] and "Causa provável" in it["body"]
    assert it["body"].count("Falhou em") == 1


def test_passou_com_avisos_pede_atencao(panel, admin, repo):
    repo.commit("c", **{"opsteira.toml": '[[stage]]\nname="lint"\nimage="x"\ncommand="exit 1"\nallow_failure=true\n'})
    d = deploy(panel, new_app(panel, admin, repo))
    assert d["status"] == "success"
    it = items(panel, admin)[0]
    assert it["event"] == "deploy.attention" and it["severity"] == "warning" and it["title"] == "A etapa lint deixou avisos" and it["link"].endswith(f"/pipelines/{d['id']}")


# ------------------------------------------------------------------ aviso repetido não é novidade
NOLOCK = "⚠ [SCA medium] package.json sem lockfile: as versões instaladas mudam a cada build — . → faça commit"
PIN = "⚠ [PIN low] imagem base sem digest: node:22-alpine — Dockerfile:1"


@pytest.mark.parametrize("name,log,before,known", [
    ("scan", NOLOCK, NOLOCK, True),
    ("scan", PIN, NOLOCK + "\n" + PIN, True),                                                      # um deles foi resolvido
    ("scan", NOLOCK + "\n" + PIN, NOLOCK, False),                                                  # apareceu mais um
    ("scan", "⚠ [SCA high] lodash 4.17.0: Prototype Pollution — .", "⚠ [SCA high] lodash 4.17.0: Prototype Pollution — .", False),
    ("scan", "⚠ [SECRETS high] possível segredo — a.py", "⚠ [SECRETS high] possível segredo — a.py", False),
    ("scan", "⚠ a varredura não rodou", "⚠ a varredura não rodou", False),
    ("lint", PIN, PIN, False),                                                                     # etapa que fala desta versão
    ("scan", "✔ tudo certo", "✔ tudo certo", False),
])
def test_o_que_conta_como_aviso_repetido(name, log, before, known):
    assert problems.seen_before(name, log, before) is known


def test_publicacao_que_so_repete_avisos_sai_como_sucesso(panel, admin, repo):
    repo.commit("node", **{"package.json": '{"name":"x","dependencies":{"a":"1.0.0"}}'})
    aid = new_app(panel, admin, repo)
    first, second = deploy(panel, aid), deploy(panel, aid)
    known = [panel.db.one("SELECT known FROM stages WHERE deployment_id=? AND name='scan' AND status='warning'", (d["id"],))["known"] for d in (first, second)]
    assert known == [0, 1]
    it = next(i for i in items(panel, admin) if i["event"] == "deploy.success")
    assert "Os avisos são os mesmos da versão anterior" in it["body"] and it["link"].endswith(f"/pipelines/{second['id']}")
    assert panel.db.q("SELECT 1 FROM inbox WHERE app_id=? AND event='deploy.attention' AND settled_at IS NULL", (aid,))        # o problema continua na lista
    assert len(items(panel, admin, filt="attention")) == panel.inbox_count(admin)["attention"] > 0


# ------------------------------------------------------------------ um aviso por problema
def problem(panel, app, code="imagem-base", body="openssl"):
    panel.notifier.send("deploy.attention", "Publicação", "x", link=f"#/apps/{app}/pipelines/1", app_id=app, problems={code: (problems.title(code, code), body)})


@pytest.fixture
def two_apps(panel, admin, repo):
    return new_app(panel, admin, repo), new_app(panel, admin, repo, name="outra-app")


def test_mesmo_problema_em_varias_aplicacoes_e_um_aviso_so(panel, admin, dev, two_apps):
    a, b = two_apps
    for _ in range(3):
        problem(panel, a)
        problem(panel, b)
    problem(panel, a, "pacote", "lodash")
    assert panel.inbox_count(admin)["attention"] == 2
    base = next(i for i in items(panel, admin) if i["problem"] == "imagem-base")
    assert {e["app_name"]: e["count"] for e in base["each"]} == {"demo-app": 3, "outra-app": 3} and len(base["ids"]) == 2
    panel.inbox_mark(admin, {"ids": base["ids"]})
    problem(panel, a)
    assert panel.inbox_count(admin)["attention"] == 1 and panel.inbox_count(dev)["attention"] == 2          # quem já leu não lê de novo
    settle_problems(panel.db, a, keep={"pacote": 1})
    left = [i for i in items(panel, admin) if not i["settled_at"]]
    assert {(i["problem"], i["app_name"]) for i in left} == {("imagem-base", "outra-app"), ("pacote", "demo-app")}


def test_organizacao_nao_ve_a_aplicacao_da_outra_no_mesmo_problema(panel, admin, two_apps):
    a, b = two_apps
    cid = panel.client_create(admin, {"name": "Padaria"})["id"]
    panel.db.x("UPDATE apps SET client_id=? WHERE id=?", (cid, a))
    problem(panel, a)
    problem(panel, b)
    [it] = items(panel, {"username": "cli", "role": "viewer", "client_id": cid})
    assert it["app_name"] == "demo-app" and "each" not in it and "outra-app" not in str(it)


def test_publicacoes_sem_ressalva_ficam_juntas_e_a_pagina_nao_repete(panel, admin, two_apps):
    for n in range(4):
        inbox.record(panel.db, "deploy.success", f"Publicação #{n}", app_id=two_apps[n % 2], problem="publicou:2026-12-26")
        inbox.record(panel.db, "preview", f"p{n}")
    p1 = panel.inbox_list(admin, limit=2)
    p2 = panel.inbox_list(admin, limit=9, before=p1["items"][-1]["id"])
    titles = [i["title"] for i in p1["items"] + p2["items"]]
    assert titles == ["p3", "Publicação #3", "p2", "p1", "p0"] and p1["more"] and not p2["more"]


def test_varredura_diz_se_a_falha_e_da_imagem_base():
    vuln = {"VulnerabilityID": "CVE-1"}
    out = lambda *rs: json.dumps({"Results": list(rs)})  # noqa: E731
    system, npm = {"Class": "os-pkgs", "Vulnerabilities": [vuln]}, {"Class": "lang-pkgs", "Vulnerabilities": [{**vuln, "PkgPath": "usr/local/lib/node_modules/npm/node_modules/tar/package.json"}]}
    own = {"Class": "lang-pkgs", "Vulnerabilities": [{**vuln, "PkgPath": "app/node_modules/lodash/package.json"}]}
    assert origins(out(system, npm)) == {"base"} and origins(out(own)) == {"pacote"} and origins(out(system, own)) == {"base", "pacote"}
    assert origins(out({"Class": "os-pkgs"})) == set()


def test_atualizar_a_imagem_base_vale_para_uma_publicacao(panel, admin, repo, monkeypatch):
    asked = []
    real = panel.ensure_base_image
    monkeypatch.setattr(panel, "ensure_base_image", lambda *a, fresh=False, **k: (asked.append(fresh), real(*a, fresh=fresh, **k))[1])
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.base_update(admin, aid)
    panel.wait_idle(40)
    deploy(panel, aid)
    assert asked and [k for k, g in itertools.groupby(asked)] == [False, True, False]


def test_leitura_por_usuario_filtros_e_contagem(panel, admin, dev):
    for i in range(3):
        inbox.record(panel.db, "deploy.failed", f"falha {i}", "x", "#/apps/1", app_id=None)
    inbox.record(panel.db, "deploy.success", "ok", "", "")
    assert panel.inbox_count(admin) == {"unread": 4, "critical": 3, "warning": 0, "attention": 3}
    ids = [i["id"] for i in items(panel, admin, filt="critical")]
    assert len(ids) == 3 and len(items(panel, admin, filt="success")) == 1
    panel.inbox_mark(admin, {"ids": ids[:1]})
    assert panel.inbox_count(admin)["unread"] == 3 and panel.inbox_count(dev)["unread"] == 4       # cada usuário tem a sua leitura
    assert len(items(panel, admin, filt="unread")) == 3
    panel.inbox_mark(admin, {"all": True})
    assert panel.inbox_count(admin)["unread"] == 0
    panel.inbox_mark(admin, {"ids": ids[:1], "unread": True})
    assert panel.inbox_count(admin)["unread"] == 1
    assert [i["title"] for i in items(panel, admin, q="falha 1")] == ["falha 1"]
    assert len(items(panel, admin, q="%")) == 0                                                       # % e _ não viram curinga
    for bad in ({"ids": "x"}, {"ids": [1, "2"]}, {"ids": [True]}, {"ids": list(range(300))}):
        with pytest.raises(PanelError):
            panel.inbox_mark(admin, bad)


def test_paginacao(panel, admin):
    for i in range(7):
        inbox.record(panel.db, "preview", f"p{i}", "")
    p1 = panel.inbox_list(admin, limit=3)
    assert len(p1["items"]) == 3 and p1["more"] is True
    p2 = panel.inbox_list(admin, before=p1["items"][-1]["id"], limit=10)
    assert len(p2["items"]) == 4 and p2["more"] is False


def test_repeticao_agrupa_e_volta_a_nao_lida(panel, admin):
    inbox.record(panel.db, "alert.firing", "CPU alta", "70%")
    i1 = items(panel, admin)[0]["id"]
    panel.inbox_mark(admin, {"ids": [i1]})
    inbox.record(panel.db, "alert.firing", "CPU alta", "85%")
    its = items(panel, admin)
    assert len(its) == 1 and its[0]["count"] == 2 and its[0]["read"] is False and its[0]["body"] == "85%"


def test_papel_minimo_esconde_itens_sensiveis(panel, admin, dev, viewer):
    inbox.record(panel.db, "infra.failed", "Infra falhou", "x")
    inbox.record(panel.db, "deploy.success", "ok", "")
    assert [i["event"] for i in items(panel, viewer)] == ["deploy.success"]
    assert len(items(panel, dev)) == 2 and panel.inbox_count(viewer)["unread"] == 1
    panel.inbox_mark(viewer, {"all": True})
    assert panel.inbox_count(dev)["unread"] == 2                                                      # marcar tudo de um não afeta o outro
    iid = items(panel, dev, filt="critical")[0]["id"]
    panel.inbox_mark(viewer, {"ids": [iid]})                                                          # viewer não consegue "ler" o que não vê
    assert panel.inbox_count(dev)["unread"] == 2


def test_seguranca_do_conteudo(panel, admin):
    tok = "ghp_" + "b" * 36
    inbox.record(panel.db, "deploy.failed", f"x {tok}", f"senha password=abc12345 token {tok}", "javascript:alert(1)")
    inbox.record(panel.db, "deploy.failed", "y", "z", "//evil.example/x")
    inbox.record(panel.db, "deploy.failed", "w", "z" * 5000, "#/apps/1/pipelines/9")
    its = {i["title"]: i for i in items(panel, admin)}
    t0 = next(i for i in items(panel, admin) if i["title"].startswith("x "))
    assert tok not in json.dumps(items(panel, admin)) and "abc12345" not in t0["body"] and t0["link"] == ""
    assert its["y"]["link"] == "" and its["w"]["link"] == "#/apps/1/pipelines/9" and len(its["w"]["body"]) <= 1200
    for bad in ("#/../../x", "#/a b", "#/a?x=1", "http://x", "#/<script>"):
        assert not inbox.LINK_RX.fullmatch(bad)


def test_notificar_nunca_derruba_quem_chama(panel, monkeypatch):
    monkeypatch.setattr(panel.db, "x", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("banco indisponível")))
    assert inbox.record(panel.db, "deploy.failed", "x") is None
    panel.notifier.send("deploy.failed", "x", "y")                                                     # não levanta


def test_limpar_so_admin(panel, admin, dev):
    inbox.record(panel.db, "preview", "a")
    with pytest.raises(PanelError):
        panel.inbox_clear(dev)
    panel.inbox_clear(admin)
    assert items(panel, admin) == []


def test_alertas_e_backup_chegam_com_link(panel, admin):
    panel.set_alert("ansible.failed", True, "critical", "Última execução do Ansible falhou", "x")
    it = items(panel, admin)[0]
    assert it["severity"] == "critical" and it["link"] == "#/ansible"
    panel.set_alert("sec:abc", True, "warning", "Achado", "y")
    assert items(panel, admin)[0]["link"] == "#/checks"
    panel.set_alert("ansible.failed", False)
    assert items(panel, admin)[0]["event"] == "alert.resolved" and items(panel, admin)[0]["severity"] == "success"


def test_http_rotas(panel, admin, viewer):
    import urllib.request
    from panel.api import serve
    inbox.record(panel.db, "deploy.failed", "falhou", "corpo", "#/apps/1")
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def call(user, pw, method, path, body=None):
            tok = panel.login(user, pw)[0]
            req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
        s, b = call("view1", "View-Senha-12345", "GET", "/api/inbox?filter=critical&limit=5")
        assert s == 200 and b["items"][0]["title"] == "falhou" and b["counts"]["unread"] == 1
        assert call("view1", "View-Senha-12345", "GET", "/api/inbox/count")[1]["critical"] == 1
        assert call("view1", "View-Senha-12345", "POST", "/api/inbox/read", {"all": True})[1]["unread"] == 0
        assert call("view1", "View-Senha-12345", "DELETE", "/api/inbox")[0] == 403
        assert call("view1", "View-Senha-12345", "POST", "/api/apps/1/net-check")[0] == 403
        assert call("admin", ADMIN_PW, "DELETE", "/api/inbox")[0] == 200
    finally:
        srv.shutdown()
        srv.server_close()


# ------------------------------------------------------------------ o que já se resolveu sai do número
def attention(panel, user):
    return panel.inbox_count(user)["attention"]


@pytest.mark.parametrize("choice", ["approve", "reject"])
def test_decided_approval_leaves_the_count(panel, admin, repo, choice):
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("teste", aid)
    end = time.time() + 20
    while attention(panel, admin) != 1 and time.time() < end:
        time.sleep(0.05)
    panel.approve_deployment(admin, did, choice == "approve")
    panel.wait_idle(40)
    old = next(i for i in panel.inbox_list(admin)["items"] if i["event"] == "approval")
    assert old["settled_at"] and not old["read"]                          # continua na lista, para quem quiser ver
    assert attention(panel, admin) == (0 if choice == "approve" else 1)   # a rejeição gera o próprio aviso de falha
    assert old["id"] not in [i["id"] for i in panel.inbox_list(admin, "unread")["items"]]


def test_solved_alert_leaves_the_count_and_comes_back_if_it_returns(panel, admin):
    fire = lambda on: panel.set_alert("host.cpu", on, "critical", "CPU alta", "97%")  # noqa: E731
    fire(True)
    assert panel.inbox_count(admin)["critical"] == 1
    fire(False)
    assert panel.inbox_count(admin) == {"unread": 1, "critical": 0, "warning": 0, "attention": 0}      # só o "Resolvido", que é informativo
    fire(True)
    assert panel.inbox_count(admin)["critical"] == 1


def test_new_result_replaces_the_old_failure(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    other = new_app(panel, admin, repo, name="outra")
    for app in (aid, other):
        panel.notifier.send("deploy.failed", f"Publicação de {app} falhou", app_id=app, about=f"deploy:{app}")
    assert attention(panel, admin) == 2
    deploy(panel, aid)
    assert attention(panel, admin) == 1                                    # a falha da outra aplicação continua pedindo atenção
    panel.delete_app(admin, other)
    assert attention(panel, admin) == 0


def test_start_up_settles_what_was_recorded_before(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    done = panel.db.x("INSERT INTO deployments(app_id,status,trigger,started_at) VALUES(?,'success','manual',?)", (aid, time.time()))
    waiting = panel.db.x("INSERT INTO deployments(app_id,status,trigger,started_at) VALUES(?,'waiting','manual',?)", (aid, time.time()))
    for did in (done, waiting):
        inbox.record(panel.db, "approval", f"Aprovação necessária: #{did}", link=f"#/apps/{aid}/pipelines/{did}", app_id=aid)
    for title, over in (("Disco cheio", time.time()), ("Memória alta", None)):
        panel.db.x("INSERT INTO alerts(key,severity,title,detail,since,resolved_at) VALUES(?,?,?,'',?,?)", (title, "warning", title, time.time(), over))
        inbox.record(panel.db, "alert.firing", title)
    inbox.record(panel.db, "backup.failed", "Backup falhou")
    panel.inbox_catch_up()
    assert {i["title"] for i in panel.inbox_list(admin)["items"] if not i["settled_at"]} == {f"Aprovação necessária: #{waiting}", "Memória alta", "Backup falhou"}
