"""Cofres externos: criptografia do Bitwarden, permissões, uso na publicação e o cofre hospedado pelo painel."""
import http.server
import json
import threading
import time

import pytest

from helpers import deploy as run_deploy, new_app
from panel.service import PanelError
from panel.secretvault import SecretVaultError, bwcrypto as bw, make_ref, net, parse_ref
from panel.secretvault.bitwarden import BitwardenProvider
from panel.secretvault.bwsm import SecretsManagerProvider
from panel.secretvault.openbao import OpenBaoProvider
from panel.secretvault.simulated import SimulatedProvider

pytest.importorskip("cryptography")


# ------------------------------------------------------------------ servidor HTTP de mentira
@pytest.fixture
def web():
    """Servidor local que responde por uma função `reply(method, path, headers, body) -> (status, json)`."""
    class H(http.server.BaseHTTPRequestHandler):
        def _go(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            srv.calls.append((self.command, self.path, body))
            status, data = srv.reply(self.command, self.path, self.headers, body)
            raw = json.dumps(data).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", data)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        do_GET = do_POST = do_PUT = _go

        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.calls, srv.url = [], f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


# ------------------------------------------------------------------ referência e endereço
def test_reference_round_trip():
    for item, field in (("Banco de produção", "senha"), ("a/b/c", "X#1"), ("50% #1", ""), ("af947d3f-f0fd-4482-818f-630526bc3b07", "TOKEN")):
        r = parse_ref(make_ref("meu-cofre", item, field))
        assert (r.vault, r.item, r.field) == ("meu-cofre", item, field)
    for bad in ("cofre://", "cofre://x", "cofre://Nome/x", "cofre://abc/ x", "cofre://abc/x#a\nb", "http://abc/x"):
        with pytest.raises(SecretVaultError):
            parse_ref(bad)


def test_vault_address_rules():
    assert net.clean_url("http://127.0.0.1:8200/") == "http://127.0.0.1:8200"
    for bad in ("http://169.254.169.254", "https://169.254.169.254/x", "http://8.8.8.8", "ftp://127.0.0.1", "https://user:x@127.0.0.1", "javascript:1", "", "https://127.0.0.1:port"):
        with pytest.raises(SecretVaultError):
            net.clean_url(bad)


def test_http_never_follows_redirect(web):
    web.reply = lambda *a: (302, web.url + "/outro")
    with pytest.raises(SecretVaultError):
        net.call("GET", web.url + "/a", {"Authorization": "Bearer x"})
    assert [c[1] for c in web.calls] == ["/a"]


# ------------------------------------------------------------------ criptografia, com os valores publicados pelo Bitwarden
def test_official_key_vectors():
    assert bw.b64(bw.shareable_key(b"67t9b5g67$%Dh89n", "test_key", "test")) == "F9jVQmrACGx9VUPjuzfMYDjr726JtL300Y3Yg+VYUnVQtQ1s8oImJ5xtp1KALC9h2nav04++1LDW4iFD+infng=="
    tid, secret, key = SecretsManagerProvider.parse_token("0.ec2c1d46-6a4b-4751-a310-af9601317f2d.C2IgxjjLF7qSshsbwe8JGcbM075YXw:X8vbvA0bduihIDe/qrzIQQ==")
    assert (tid, secret) == ("ec2c1d46-6a4b-4751-a310-af9601317f2d", "C2IgxjjLF7qSshsbwe8JGcbM075YXw")
    assert bw.b64(key) == "H9/oIRLtL9nGCQOVDjSMoEbJsjWXSOCb3qeyDt6ckzS3FhyboEDWyTP/CQfbIszNmAVg2ExFganG1FVFGXO/Jg=="


def test_encrypted_text_is_authenticated():
    key = bytes(range(64))
    text = bw.encrypt("olá ✓", key)
    assert bw.decrypt_text(text, key) == "olá ✓"
    head, data, mac = text.split("|")
    changed = bytearray(bw.unb64(data))
    changed[0] ^= 1
    for bad in (f"{head}|{bw.b64(bytes(changed))}|{mac}", "7.abc", "", text.replace("2.", "0.", 1)):
        with pytest.raises(SecretVaultError):
            bw.decrypt(bad, key)


def test_weak_key_derivation_is_refused():
    """Um servidor hostil não pode pedir poucas repetições para descobrir a senha mestra."""
    for kdf in ({"type": 0, "iterations": 1}, {"type": 0, "iterations": 10**9}, {"type": 1, "iterations": 3, "memory": 4096, "parallelism": 4}, {"type": 9, "iterations": 600000}):
        with pytest.raises(SecretVaultError):
            bw.master_key("x", "a@b", kdf)


# ------------------------------------------------------------------ Bitwarden contra um servidor que fala o protocolo
class FakeBitwarden:
    """Só o que o cliente usa: conta, entrada, sincronização e itens."""

    def __init__(self, password="senha mestra"):
        self.account = bw.new_account("ana@x.com", password, iterations=5000)
        self.ciphers, self.token, self.logins, self.answer = [], "t1", 0, None

    def __call__(self, method, path, headers, body):
        if path == "/identity/accounts/prelogin":
            return 200, {"kdf": 0, "kdfIterations": 5000}
        if path == "/identity/connect/token":
            self.logins += 1
            import urllib.parse
            f = dict(urllib.parse.parse_qsl(body))
            if self.answer:
                return self.answer
            if f["grant_type"] == "password" and f["password"] != self.account["masterPasswordHash"]:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": self.token, "Key": self.account["key"], "Kdf": 0, "KdfIterations": 5000}
        if headers.get("Authorization") != f"Bearer {self.token}":
            return 401, {}
        if path.startswith("/api/sync"):
            return 200, {"profile": {"privateKey": self.account["keys"]["encryptedPrivateKey"], "organizations": []}, "folders": [], "ciphers": self.ciphers}
        c = json.loads(body)
        if method == "POST":
            self.ciphers.append({**c, "id": f"00000000-0000-0000-0000-{len(self.ciphers):012d}", "revisionDate": "r1"})
        else:
            self.ciphers = [c if x["id"] == path.rsplit("/", 1)[1] else x for x in self.ciphers]
        return 200, c


def bitwarden(web, password="senha mestra", **config):
    secrets = {"password": password, **({"client_secret": "s"} if config.get("client_id") else {})}
    cfg = {"region": "self", "url": web.url, "email": "Ana@x.com", **config}
    BitwardenProvider.validate(cfg, secrets)
    return BitwardenProvider(cfg, secrets)


def test_bitwarden_reads_and_writes_without_losing_fields(web):
    web.reply = srv = FakeBitwarden()
    p = bitwarden(web)
    p.write("App", {"A": "1", "B": "dois"})
    p.write("App", {"B": "três", "C": "4"})
    assert len(srv.ciphers) == 1 and {f: p.read("App", f) for f in p.fields("App")} == {"A": "1", "B": "três", "C": "4"}
    assert "três" not in json.dumps(web.calls, ensure_ascii=False) and "senha mestra" not in json.dumps(web.calls, ensure_ascii=False)      # nada legível passa pela rede
    p.write("Outro", {"A": "9"})
    srv.ciphers[1]["name"] = srv.ciphers[0]["name"]
    p.refresh()
    with pytest.raises(SecretVaultError, match="há 2 itens"):
        p.read("App", "A")
    assert p.read(srv.ciphers[1]["id"], "A") == "9"
    srv.ciphers[0]["deletedDate"] = "2026"
    p.refresh()
    assert p.read("App", "A") == "9"


def test_bitwarden_renews_expired_session_once(web):
    web.reply = srv = FakeBitwarden()
    p = bitwarden(web, client_id="user.1")
    assert "0 itens" in p.check() and srv.logins == 1
    srv.token = "t2"
    p.refresh()
    assert p.items() == [] and srv.logins == 2


def test_bitwarden_explains_login_problems(web):
    web.reply = srv = FakeBitwarden()
    with pytest.raises(SecretVaultError, match="recusou a entrada"):
        bitwarden(web, "errada").check()
    for answer, text in (((400, {"TwoFactorProviders": ["0"], "TwoFactorProviders2": {"0": None}}), "duas etapas"), ((400, {"ErrorModel": {"Message": "New device verification required"}}), "aparelho novo"),
                         ((400, {"error_description": "Please update your app to continue using Bitwarden"}), "formato de criptografia mais novo"), ((429, {}), "tentativas demais"),
                         ((200, {"access_token": "t1", "Key": "7.AAAA", "Kdf": 0, "KdfIterations": 5000}), "formato de criptografia mais novo")):
        srv.answer = answer
        with pytest.raises(SecretVaultError, match=text):
            bitwarden(web).check()


def test_secrets_manager_reads_with_machine_token(web):
    import base64
    org_key = bytes(range(64))
    token = "0.ec2c1d46-6a4b-4751-a310-af9601317f2d.segredo:X8vbvA0bduihIDe/qrzIQQ=="
    key = SecretsManagerProvider.parse_token(token)[2]
    jwt = "x." + base64.urlsafe_b64encode(json.dumps({"organization": "org1"}).encode()).decode().rstrip("=") + ".x"

    def reply(method, path, headers, body):
        if path == "/identity/connect/token":
            return (200, {"access_token": jwt, "encrypted_payload": bw.encrypt(json.dumps({"encryptionKey": bw.b64(org_key)}), key)}) if "client_secret=segredo" in body and "api.secrets" in body else (400, {})
        if path == "/api/organizations/org1/secrets":
            return 200, {"secrets": [{"id": "s1", "key": bw.encrypt("TOKEN", org_key), "projects": [{"name": bw.encrypt("Loja", org_key)}]}]}
        return 200, {"id": "s1", "key": bw.encrypt("TOKEN", org_key), "value": bw.encrypt("abc", org_key), "note": ""}
    web.reply = reply
    p = SecretsManagerProvider({"region": "self", "url": web.url}, {"access_token": token})
    assert "1 segredo" in p.check() and p.items() == [{"id": "s1", "name": "TOKEN", "group": "Loja"}] and p.read("TOKEN", "") == "abc"
    with pytest.raises(SecretVaultError, match="não existe"):
        p.read("OUTRO", "")
    with pytest.raises(SecretVaultError, match="recusou o token"):
        SecretsManagerProvider(p.config, {"access_token": token.replace("segredo", "outro")}).check()


def test_openbao_lists_reads_and_merges(web):
    store = {"loja/prod": {"A": "1"}}

    def reply(method, path, headers, body):
        if headers.get("X-Vault-Token") != "t":
            return 403, {}
        path = path[len("/v1/kv/"):]
        if path.startswith("metadata"):
            folder = path[len("metadata"):].split("?")[0].strip("/")
            folder = folder + "/" if folder else ""
            keys = {k[len(folder):].split("/")[0] + ("/" if "/" in k[len(folder):] else "") for k in store if k.startswith(folder)}
            return (200, {"data": {"keys": sorted(keys)}}) if keys else (404, {})
        item = path[len("data/"):]
        if method == "POST":
            store[item] = json.loads(body)["data"]
            return 200, {}
        return (200, {"data": {"data": store[item], "metadata": {"version": 1}}}) if item in store else (404, {})
    web.reply = reply
    p = OpenBaoProvider({"url": web.url, "mount": "kv"}, {"token": "t"})
    assert p.items() == [{"id": "loja/prod", "name": "loja/prod", "group": ""}] and p.read("loja/prod", "") == "1"
    p.write("loja/prod", {"B": "2"})
    p.write("nova", {"C": "3"})
    assert store == {"loja/prod": {"A": "1", "B": "2"}, "nova": {"C": "3"}}
    with pytest.raises(SecretVaultError, match="caminho inválido"):
        p.read("../sys", "x")
    with pytest.raises(SecretVaultError, match="negou o acesso"):
        OpenBaoProvider(p.config, {"token": "errado"}).check()
    web.reply = lambda *a: (503, {"sealed": True})
    with pytest.raises(SecretVaultError, match="lacrado"):
        p.check()


# ------------------------------------------------------------------ painel
@pytest.fixture
def sim(panel, admin):
    """Cofre simulado «principal», com um item, ligado ao painel de teste."""
    panel.simulated_vaults = True
    SimulatedProvider.store, SimulatedProvider.offline, SimulatedProvider.reads = {"principal": {"Banco": {"senha": "s3cr&t$", "usuario": "ana"}}}, False, 0
    vid = panel.vault_create(admin, {"name": "principal", "kind": "simulado", "secrets": {"password": "x"}})["id"]
    yield vid
    SimulatedProvider.store, SimulatedProvider.offline = {}, False


REF = "cofre://principal/Banco#senha"


def app(panel, admin, repo, name="loja", **kw):
    return new_app(panel, admin, repo, name=name, **kw)


def deploy(panel, admin, aid):
    return run_deploy(panel, aid)


def dev_of(panel, admin, role="dev"):
    from helpers import ADMIN_PW
    panel.create_user(admin, role + "zinho", ADMIN_PW, role)
    return panel.auth(panel.login(role + "zinho", ADMIN_PW)[0])


def test_deploy_uses_value_and_panel_keeps_only_reference(panel, admin, repo, engine, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "DB_SENHA", "value": REF, "secret": True}, {"key": "X", "value": "1", "secret": False}])
    assert deploy(panel, admin, aid)["status"] == "success"
    env = next(c for c in engine.containers.values() if c["env"].get("DB_SENHA"))["env"]
    assert env["DB_SENHA"] == "s3cr&t$" and env["X"] == "1"
    row = next(r for r in panel.get_env(admin, aid) if r["key"] == "DB_SENHA")
    assert row["value"] == REF and row["vault"]
    dump = "\n".join(panel.db.conn.iterdump())
    assert "s3cr&t$" not in dump                       # nem no log, nem na cópia local (que é cifrada)
    assert any("segredo lido do cofre principal: DB_SENHA" in s["log"] for s in panel.db.q("SELECT log FROM stages"))


def test_missing_secret_stops_before_production(panel, admin, repo, engine, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "S", "value": REF}])
    assert deploy(panel, admin, aid)["status"] == "success"
    before = {n: c["image"] for n, c in engine.containers.items()}
    del SimulatedProvider.store["principal"]["Banco"]
    d = deploy(panel, admin, aid)
    assert d["status"] == "failed" and any("variável S" in s["log"] for s in d["stages"]) and {n: c["image"] for n, c in engine.containers.items()} == before
    with pytest.raises(PanelError, match="variável S"):       # item apagado: a cópia local não é usada
        panel.restart_app(admin, aid)


def test_vault_offline_uses_last_copy_with_warning(panel, admin, repo, engine, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "S", "value": REF}])
    assert deploy(panel, admin, aid)["status"] == "success"
    SimulatedProvider.offline = True
    log = []
    assert panel.runtime_env(aid, log.append)["S"] == "s3cr&t$" and "última cópia" in log[0]
    assert panel.db.one("SELECT 1 FROM alerts WHERE key=? AND resolved_at IS NULL", (f"vault:{sim}",))
    assert panel.check_vault_refs(admin, aid)[0]["ok"] is False           # o teste mostra o estado real do cofre
    SimulatedProvider.offline = False
    panel.runtime_env(aid)
    assert not panel.db.one("SELECT 1 FROM alerts WHERE key=? AND resolved_at IS NULL", (f"vault:{sim}",))
    panel.vault_update(admin, sim, {"keep_copy": False})
    SimulatedProvider.offline = True
    with pytest.raises(PanelError, match="não consegui ler S"):
        panel.runtime_env(aid)


def test_scheduled_jobs_do_not_hit_the_vault_every_minute(panel, admin, repo, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "S", "value": REF}])
    refreshed = []
    with panel._vault_open(panel._vault(sim)) as s:
        s.provider.refresh = lambda: refreshed.append(1)
    for _ in range(3):
        panel.runtime_env(aid, fresh=False)
    assert len(refreshed) == 1


def test_multiline_value_is_refused(panel, admin, repo, sim):
    SimulatedProvider.store["principal"]["Banco"]["pem"] = "a\nb"
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "S", "value": "cofre://principal/Banco#pem"}])
    with pytest.raises(PanelError, match="quebra de linha"):
        panel.runtime_env(aid)


def test_permissions(panel, admin, repo, sim):
    a1, a2 = app(panel, admin, repo), app(panel, admin, repo, "outra")
    dev, viewer = dev_of(panel, admin), dev_of(panel, admin, "viewer")
    assert [v["name"] for v in panel.vault_list(dev)] == ["principal"] and "config" not in panel.vault_list(dev)[0] and panel.vault_list(viewer) == []
    panel.vault_update(admin, sim, {"app_ids": [a1]})
    panel.set_env(dev, a1, [{"key": "S", "value": REF}])
    with pytest.raises(PanelError, match="não está liberado"):
        panel.set_env(dev, a2, [{"key": "S", "value": REF}])
    # atalho por grupo compartilhado ou pelo repositório também é barrado na hora de usar
    gid = panel.create_env_group(dev, "comum")
    panel.set_group_vars(dev, gid, [{"key": "G", "value": REF}])
    panel.attach_env_group(dev, a2, gid)
    with pytest.raises(PanelError, match="não está liberado"):
        panel.runtime_env(a2)
    panel.vault_update(admin, sim, {"dev_use": False})
    for call in (lambda: panel.vault_items(dev, sim), lambda: panel.vault_move(dev, a1, sim, ["S"]), lambda: panel.set_env(dev, a1, [{"key": "N", "value": REF}])):
        with pytest.raises(PanelError, match="administradores"):
            call()
    panel.set_env(dev, a1, [{"key": "S", "value": REF}, {"key": "OUTRA", "value": "1"}])          # a que já estava lá pode ficar
    assert panel.runtime_env(a1)["S"] == "s3cr&t$"
    panel.db.x("UPDATE apps SET repo_env=? WHERE id=?", (json.dumps({"T": REF}), a1))
    with pytest.raises(PanelError, match="opsteira.toml"):
        panel.runtime_env(a1)
    with pytest.raises(PanelError):
        panel.vault_create(dev, {"name": "abc", "kind": "simulado"})


def test_browse_shows_names_only(panel, admin, sim):
    items = panel.vault_items(admin, sim, "ban")
    fields = panel.vault_fields(admin, sim, "Banco")
    assert items[0]["name"] == "Banco" and {"name": "senha", "ref": REF} in fields and "s3cr&t$" not in json.dumps([items, fields])
    with pytest.raises(PanelError):
        panel.vault_fields(admin, sim, "nada")


def test_move_to_vault(panel, admin, repo, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "A", "value": "um"}, {"key": "B", "value": "dois"}])
    assert panel.vault_move(admin, aid, sim, ["A", "B", "NADA"])["moved"] == ["A", "B"]
    assert SimulatedProvider.store["principal"]["Opsteira: loja"] == {"A": "um", "B": "dois"} and panel.runtime_env(aid)["B"] == "dois"
    assert all(r["vault"] for r in panel.get_env(admin, aid))
    with pytest.raises(PanelError, match="ao menos uma"):
        panel.vault_move(admin, aid, sim, ["A"])
    panel.set_env(admin, aid, [{"key": "C", "value": "x"}])
    SimulatedProvider.offline = True
    with pytest.raises(PanelError):
        panel.vault_move(admin, aid, sim, ["C"])
    assert panel.effective_env(aid)["C"] == "x"


def test_delete_needs_no_usage_and_clears_copies(panel, admin, repo, sim):
    aid = app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "S", "value": REF}])
    panel.runtime_env(aid)
    with pytest.raises(PanelError, match="loja"):
        panel.vault_delete(admin, sim)
    assert panel.db.one("SELECT COUNT(*) n FROM vault_copies")["n"] == 1
    panel.set_env(admin, aid, [], ["S"])
    panel.prune_vault_copies()
    assert panel.db.one("SELECT COUNT(*) n FROM vault_copies")["n"] == 0
    panel.vault_delete(admin, sim)
    assert panel.vault_list(admin) == []


def test_stored_password_is_not_sent_to_another_server(panel, admin, web):
    web.reply = lambda *a: (200, {"data": {"keys": []}})
    vid = panel.vault_create(admin, {"name": "bao", "kind": "openbao", "config": {"url": web.url}, "secrets": {"token": "t"}})["id"]
    with pytest.raises(PanelError, match="digite as credenciais"):
        panel.vault_update(admin, vid, {"config": {"url": "http://127.0.0.1:9"}})
    panel.vault_update(admin, vid, {"config": {"url": web.url, "mount": "kv"}})
    view = panel.vault_list(admin)[0]
    assert view["filled"] == ["token"] and view["config"]["mount"] == "kv" and '"t"' not in json.dumps(view)
    assert '{"token"' not in "\n".join(panel.db.conn.iterdump())


def test_simulated_vault_is_not_offered_in_real_panel(panel, admin):
    with pytest.raises(PanelError, match="desconhecido"):
        panel.vault_create(admin, {"name": "falso", "kind": "simulado", "secrets": {"password": "x"}})


# ------------------------------------------------------------------ cofre hospedado
@pytest.fixture
def hosted(panel, admin, monkeypatch):
    registered = []
    monkeypatch.setattr(panel, "_hosted_wait", lambda port: True)
    monkeypatch.setattr(panel, "vault_register", lambda *a: registered.append((a, json.loads(panel.db.one("SELECT env FROM services")["env"])["SIGNUPS_ALLOWED"])), raising=False)
    monkeypatch.setattr(panel, "vault_client", SimulatedProvider, raising=False)
    panel.registered = registered
    return panel


def test_hosted_vault_life_cycle(hosted, admin, engine):
    p = hosted
    r = p.hosted_vault_install(admin, {"name": "cofre", "domain": "cofre.exemplo.com.br"})
    (args, signups) = p.registered[0]
    assert args[1:] == (r["email"], r["password"]) and signups == "true"
    box = engine.dbs["tb-svc-cofre"]
    assert box["env"]["SIGNUPS_ALLOWED"] == "false" and box["bind"] == "127.0.0.1" and box["env"]["DOMAIN"] == "https://cofre.exemplo.com.br" and "ADMIN_TOKEN" not in box["env"]
    view = p.vault_list(admin)[0]["hosted"]
    assert view["signups"] is False and view["domain"] == "cofre.exemplo.com.br"
    assert {"domain": "cofre.exemplo.com.br", "upstreams": ["tb-svc-cofre:80"], "health_path": "/alive"} in p.proxy_entries()
    p.hosted_vault_action(admin, r["id"], "signups", {"open": True})
    assert engine.dbs["tb-svc-cofre"]["env"]["SIGNUPS_ALLOWED"] == "true"
    assert p.hosted_vault_action(admin, r["id"], "reveal", {})["password"] == r["password"]
    p.vaults_tick()
    p.vaults_tick()
    bks = p.db.q("SELECT * FROM backups WHERE kind='service'")
    assert len(bks) == 1 and bks[0]["status"] == "ok"
    assert p.restore_backup(admin, bks[0]["id"], "cofre")["ok"]
    with pytest.raises(PanelError, match="Cofres de segredos"):
        p.service_remove(admin, view["service_id"])
    p.vault_delete(admin, r["id"], delete_data=True)
    assert "tb-svc-cofre" not in engine.dbs and ("vol-remove", "tb-svc-cofre-dados") in engine.history and not p.db.q("SELECT 1 FROM services")


def test_failed_install_leaves_nothing_behind(hosted, admin, engine, monkeypatch):
    def boom(*a):
        raise SecretVaultError("cadastro recusado")
    monkeypatch.setattr(hosted, "vault_register", boom, raising=False)
    with pytest.raises(PanelError, match="nada ficou para trás.*cadastro recusado"):
        hosted.hosted_vault_install(admin, {"name": "cofre"})
    assert not hosted.db.q("SELECT 1 FROM services") and not hosted.db.q("SELECT 1 FROM secret_vaults") and "tb-svc-cofre" not in engine.dbs


def test_domain_is_unique_between_apps_and_vault(hosted, admin, repo):
    app(hosted, admin, repo, domain="a.exemplo.com.br")
    with pytest.raises(PanelError, match="em uso"):
        hosted.hosted_vault_install(admin, {"name": "cofre", "domain": "a.exemplo.com.br"})
    hosted.hosted_vault_install(admin, {"name": "cofre", "domain": "b.exemplo.com.br"})
    with pytest.raises(PanelError, match="em uso"):
        app(hosted, admin, repo, "outra", domain="b.exemplo.com.br")
