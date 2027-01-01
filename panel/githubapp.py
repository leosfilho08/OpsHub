"""Conectar o GitHub por um botão: um GitHub App próprio desta instalação, criado e autorizado nas páginas do GitHub.

1. O navegador envia ao GitHub a ficha do aplicativo (nome, permissões, endereço de volta) e a pessoa confirma.
2. O GitHub volta com um código de uso único, que o painel troca pela chave do aplicativo.
3. A pessoa escolhe os repositórios na página do GitHub.
Daí em diante, cada acesso usa um token que vale 1 hora, criado com a chave. Ele fica só na memória, e só alcança os repositórios escolhidos.
A chave fica cifrada em `settings`. O token colado à mão continua valendo para o que o aplicativo não alcança."""
import json
import re
import secrets
import threading
import time
import urllib.parse
from typing import Any

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .area import Area
from .authbase import _b64url
from .github import API, urllib_transport

SITE = "https://github.com"
PERMISSIONS = {"contents": "write", "pull_requests": "write", "statuses": "write", "checks": "read", "actions": "read", "repository_hooks": "write", "metadata": "read"}
KEYS = ("github_app_id", "github_app_slug", "github_app_name", "github_app_owner", "github_app_owner_kind", "github_app_key")
OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
CODE = re.compile(r"^[A-Za-z0-9_-]{8,200}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,98}$")
BACK = "/#/integrations/codigo"
KEEP, RECHECK, AFTER_FAILURE = 300, 15, 60      # segundos que a lista vale; o mínimo entre duas buscas por um repositório novo; a pausa quando o GitHub não responde
PAGES = 10


class GitHubAppMixin(Area):
    def _gh_app_init(self) -> None:
        self._gh_mu, self._gh_seen = threading.RLock(), {}

    # ------------------------------------------------------------------ conectar
    def github_app_start(self, actor, owner, base) -> dict[str, Any]:
        """O endereço e a ficha que o navegador envia ao GitHub. `base`: o endereço por onde a pessoa abriu o painel, para onde ela volta."""
        self.require(actor, "admin")
        owner = str(owner or "").strip()
        if owner and not OWNER.match(owner):
            raise self.Error("nome da organização inválido: use o que aparece em github.com/nome", 400, {"field": "owner"})
        if self.db.setting("github_app_id"):
            raise self.Error("o GitHub já está conectado; desconecte antes de conectar outra conta", 409)
        base = (base or self.p.access._base_url()).rstrip("/")
        if not re.match(r"^https?://[^\s/]+$", base):
            raise self.Error("abra o painel pelo navegador para conectar", 400)
        state = self.p.access._ticket_new("ghapp", actor["id"], {}, 3600)
        sheet = {"name": f"Opsteira {secrets.token_hex(3)}", "url": base, "redirect_url": f"{base}/api/github/app/created", "setup_url": f"{base}/api/github/app/installed",
                 "setup_on_update": True, "public": False, "default_permissions": PERMISSIONS, "default_events": []}
        where = f"{SITE}/organizations/{owner}/settings/apps/new" if owner else f"{SITE}/settings/apps/new"
        return {"url": where + "?" + urllib.parse.urlencode({"state": state}), "manifest": json.dumps(sheet)}

    def github_app_created(self, code, state) -> str:
        """A volta do GitHub. Quem chega aqui não traz a sessão (vem de outro site): vale o `state`, de uso único. Devolve para onde ir."""
        def back(why) -> str:
            return f"{BACK}?e={urllib.parse.quote(why)}"
        t = self.p.access._ticket_get(state, "ghapp")
        who = self.db.one("SELECT username,role,disabled FROM users WHERE id=?", (t["user_id"],)) if t else None
        if not t or not self.p.access._ticket_use(t) or not who or who["disabled"] or who["role"] != "admin":
            return back("o pedido de conexão venceu; clique em Conectar de novo")
        if not CODE.match(str(code or "")):
            return back("o GitHub não concluiu a criação do aplicativo")
        if self.db.setting("github_app_id"):
            return back("o GitHub já está conectado")
        st, d = self._gh_call("POST", f"/app-manifests/{code}/conversions", "")
        owner = (d.get("owner") or {}) if isinstance(d, dict) else {}
        if st != 201 or not str(d.get("id", "")).isdigit() or not SLUG.match(str(d.get("slug", ""))) or not self._key(d.get("pem")):
            self.db.audit(who["username"], "github.app_falhou", "", f"o GitHub respondeu {st}")
            return back(f"o GitHub não entregou a chave do aplicativo (resposta {st}); tente de novo")
        for k, v in zip(KEYS, (str(d["id"]), d["slug"], str(d.get("name") or d["slug"])[:100], str(owner.get("login") or "")[:60], str(owner.get("type") or ""), d["pem"])):
            self.db.set_setting(k, v)
        self._gh_forget()
        self.db.audit(who["username"], "github.app_conectado", d["slug"], str(owner.get("login") or ""))
        return f"{SITE}/apps/{d['slug']}/installations/new"

    def github_app_remove(self, actor) -> dict[str, Any]:
        """Esquece a chave. Apagar o aplicativo no GitHub é com a pessoa: só ela pode."""
        self.require(actor, "admin")
        slug = self.db.setting("github_app_slug")
        for k in KEYS:
            self.db.set_setting(k, "")
        self._gh_forget()
        self.db.audit(actor["username"], "github.app_desconectado", slug)
        return {"ok": True}

    def github_app_state(self, actor) -> dict[str, Any]:
        """Como está a conexão, perguntado ao GitHub na hora."""
        self.require(actor, "admin")
        slug = self.db.setting("github_app_slug")
        if not self.db.setting("github_app_id"):
            return {"connected": False}
        self._gh_forget()
        organization, owner = self.db.setting("github_app_owner_kind") == "Organization", self.db.setting("github_app_owner")
        out = {"connected": True, "name": self.db.setting("github_app_name"), "owner": owner, "repos": None, "all": False, "problem": "",
               "install": f"{SITE}/apps/{slug}/installations/new", "manage": f"{SITE}/organizations/{owner}/settings/apps/{slug}" if organization else f"{SITE}/settings/apps/{slug}"}
        found = self._gh_installs()
        if found is None:
            out["problem"] = self._gh_seen.get("why") or "sem resposta do GitHub"
        elif found:
            out.update(repos=sum(len(self._gh_repos(i) or []) for i in found), all=all(i["all"] for i in found))
            out["install"] = f"{SITE}/organizations/{owner}/settings/installations/{found[0]['id']}" if organization else f"{SITE}/settings/installations/{found[0]['id']}"
        return out

    # ------------------------------------------------------------------ usar
    def github_app_token(self, owner, repo):
        """O token de 1 hora para este repositório, ou "" se o aplicativo não o alcança."""
        if not self.db.setting("github_app_id"):
            return ""
        with self._gh_mu:
            inst = next((i for i in self._gh_installs() or [] if i["login"].lower() == owner.lower()), None)
            if not inst:
                return ""
            name = f"{owner}/{repo}".lower()
            if not inst["all"] and name not in {r["full_name"].lower() for r in self._gh_repos(inst, name) or []}:
                return ""
            return self._gh_token(inst["id"])

    def github_app_repos(self) -> tuple[int, list[Any]]:
        """(código, repositórios que o aplicativo alcança)."""
        with self._gh_mu:
            found = self._gh_installs()
            lists = [self._gh_repos(i) for i in found or []]
        return 0 if found is None or None in lists else 200, [r for rows in lists for r in rows or []]

    # ------------------------------------------------------------------ conversa com o GitHub
    def _gh_forget(self) -> None:
        with self._gh_mu:
            self._gh_seen = {}

    @staticmethod
    def _key(pem):
        try:
            return serialization.load_pem_private_key(str(pem or "").encode(), None)
        except (ValueError, TypeError, UnsupportedAlgorithm):
            return None

    def _gh_call(self, method, path, token):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "opsteira-panel", **({"Authorization": f"Bearer {token}"} if token else {})}
        st, text, _ = (self.github_transport or urllib_transport)(method, API + path, headers, None)
        try:
            return st, json.loads(text) if text else {}
        except ValueError:
            return st, {}

    def _gh_jwt(self) -> str:
        now = int(time.time())
        body = ".".join(_b64url(json.dumps(x, separators=(",", ":")).encode()) for x in ({"alg": "RS256", "typ": "JWT"}, {"iat": now - 60, "exp": now + 540, "iss": self.db.setting("github_app_id")}))
        key = self._key(self.db.setting("github_app_key"))
        return f"{body}.{_b64url(key.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256()))}" if key else ""

    def _gh_failed(self, status) -> None:
        self._gh_seen["pause"] = time.time() + AFTER_FAILURE
        self._gh_seen["why"] = {0: "sem conexão com o GitHub", 401: "o GitHub não reconhece mais este aplicativo; desconecte e conecte de novo", 404: "o aplicativo foi apagado no GitHub; desconecte e conecte de novo"}.get(status, f"o GitHub respondeu {status}")

    def _gh_installs(self):
        """[{id, login, all}] ou None se o GitHub não respondeu. Depois de uma falha, espera um pouco antes de perguntar de novo."""
        app = self.db.setting("github_app_id")
        if self._gh_seen.get("app") != app:          # desconectado ou trocado pelo outro processo do painel
            self._gh_seen = {"app": app}
        seen = self._gh_seen
        if time.time() - seen.get("installs_at", 0) < KEEP:
            return seen["installs"]
        if time.time() < seen.get("pause", 0):
            return seen.get("installs")
        st, rows = self._gh_call("GET", "/app/installations?per_page=100", self._gh_jwt())
        if st != 200 or not isinstance(rows, list):
            self._gh_failed(st)
            return seen.get("installs")
        seen.update(installs_at=time.time(), installs=[{"id": int(r["id"]), "login": str((r.get("account") or {}).get("login") or ""), "all": r.get("repository_selection") == "all"} for r in rows if not r.get("suspended_at")])
        return seen["installs"]

    def _gh_token(self, inst):
        kept = self._gh_seen.setdefault("tokens", {}).get(inst)
        if kept and kept[1] > time.time():
            return kept[0]
        if time.time() < self._gh_seen.get("pause", 0):
            return ""
        st, d = self._gh_call("POST", f"/app/installations/{inst}/access_tokens", self._gh_jwt())
        if st != 201 or not d.get("token"):
            self._gh_failed(st)
            return ""
        self._gh_seen["tokens"][inst] = (d["token"], time.time() + 3000)        # vale 60 minutos; aos 50 o painel pede outro
        return d["token"]

    def _gh_repos(self, inst, wanted=""):
        """Os repositórios escolhidos. `wanted`: se ele não está na lista guardada, confere se foi acrescentado agora."""
        lists = self._gh_seen.setdefault("repos", {})
        at, rows = lists.get(inst["id"], (0, None))
        age = time.time() - at
        if rows is not None and age < KEEP and (not wanted or age < RECHECK or any(r["full_name"].lower() == wanted for r in rows)):
            return rows
        token, fresh = self._gh_token(inst["id"]), []
        for page in range(1, PAGES + 1):
            st, d = self._gh_call("GET", f"/installation/repositories?per_page=100&page={page}", token) if token else (0, {})
            if st != 200:
                if token:
                    self._gh_failed(st)
                return rows
            fresh += [r for r in d.get("repositories", []) if r.get("full_name")]
            if len(d.get("repositories", [])) < 100:
                break
        lists[inst["id"]] = (time.time(), fresh)
        return fresh
