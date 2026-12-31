"""OpenBao e HashiCorp Vault (mesma API): motor KV versão 2, com token ou AppRole."""
import re
import urllib.parse
from typing import Any

from .base import ITEM_LIMIT, Provider, SecretVaultError, pick_field
from .net import HttpError, call, clean_url

PATH = re.compile(r"^[^/\s][^\r\n]{0,200}$")
MAX_DEPTH, MAX_LISTS = 6, 200


class OpenBaoProvider(Provider):
    kind = "openbao"
    can_write = True
    config_fields = ("url", "mount", "prefix", "namespace", "role_id")
    secret_fields = ("token", "secret_id")

    def __init__(self, config, secrets) -> None:
        super().__init__(config, secrets)
        self._token, self._cache = None, {}
        self._names: list[dict[str, Any]] | None = None

    @classmethod
    def validate(cls, config, secrets) -> None:
        clean_url(config.get("url"))
        for name, label in (("mount", "motor KV"), ("prefix", "pasta")):
            v = config.get(name) or ("secret" if name == "mount" else "")
            if v and (not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", v) or ".." in v):
                raise SecretVaultError(f"{label}: use letras, números, ponto, hífen e barra")
        if config.get("namespace") and not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", config["namespace"]):
            raise SecretVaultError("namespace: use letras, números, ponto, hífen e barra")
        if bool(config.get("role_id")) != bool(secrets.get("secret_id")):
            raise SecretVaultError("AppRole tem duas partes: role_id e secret_id")
        if not secrets.get("token") and not config.get("role_id"):
            raise SecretVaultError("informe um token ou um AppRole (role_id e secret_id)")

    # ---------------------------------------------------------------- sessão
    def _call(self, method, path, data=None):
        head = {"X-Vault-Token": self._token} if self._token else {}
        if self.config.get("namespace"):
            head["X-Vault-Namespace"] = self.config["namespace"]
        return call(method, f"{clean_url(self.config['url'])}/v1/{path}", head, data=data)

    def _login(self) -> None:
        if not self.config.get("role_id"):
            self._token = self.secrets["token"]
            return
        self._token = None
        try:
            self._token = self._call("POST", "auth/approle/login", {"role_id": self.config["role_id"], "secret_id": self.secrets["secret_id"]})["auth"]["client_token"]
        except HttpError as e:
            raise SecretVaultError("o cofre recusou o AppRole; confira o role_id e o secret_id" if e.status in (400, 403) else self._problem(e)) from None
        except (KeyError, TypeError):
            raise SecretVaultError("resposta inesperada do cofre ao entrar com o AppRole") from None

    def _api(self, method, path, data=None):
        for attempt in (1, 2):
            if not self._token:
                self._login()
            try:
                return self._call(method, path, data)
            except HttpError as e:
                if e.status == 403 and attempt == 1 and self.config.get("role_id"):
                    self._token = None      # o token do AppRole tem prazo: entra de novo, uma vez
                    continue
                if e.status == 404:
                    raise SecretVaultError("não encontrado", missing=True) from None
                raise SecretVaultError(self._problem(e)) from None

    @staticmethod
    def _problem(error) -> str:
        if error.status == 503:
            return "o cofre está lacrado (sealed); abra-o com as chaves de deslacre e tente de novo"
        if error.status == 403:
            return "o cofre negou o acesso; confira o token e a política que ele usa"
        return str(error)

    # ---------------------------------------------------------------- caminhos
    def _path(self, area, item="") -> str:
        mount = (self.config.get("mount") or "secret").strip("/")
        parts = [p for p in ((self.config.get("prefix") or "").strip("/"), item.strip("/")) if p]
        full = "/".join(parts)
        if ".." in full.split("/"):
            raise SecretVaultError("caminho inválido")
        return f"{mount}/{area}/" + urllib.parse.quote(full)

    def refresh(self) -> None:
        self._cache, self._names = {}, None

    def _values(self, item):
        if item not in self._cache:
            if not PATH.match(item):
                raise SecretVaultError("caminho inválido")
            try:
                data = self._api("GET", self._path("data", item))["data"]
            except SecretVaultError as e:
                raise SecretVaultError(f"o caminho «{item}» não existe no cofre", missing=True) if e.missing else e from None
            self._cache[item] = ({k: v if isinstance(v, str) else ("" if v is None else str(v)) for k, v in (data.get("data") or {}).items()}, (data.get("metadata") or {}).get("version", 0))
        return self._cache[item]

    # ---------------------------------------------------------------- interface
    def check(self) -> str:
        self._token = None
        self.refresh()
        n = len(self.items())
        return f"a entrada funcionou e {n} {'caminho está visível' if n == 1 else 'caminhos estão visíveis'}"

    def items(self):
        if self._names is None:
            out, stack, lists = [], [("", 0)], 0
            while stack and lists < MAX_LISTS and len(out) < ITEM_LIMIT:
                folder, depth = stack.pop()
                lists += 1
                try:
                    keys = self._api("GET", self._path("metadata", folder).rstrip("/") + "?list=true")["data"]["keys"]
                except SecretVaultError as e:
                    if e.missing:
                        continue
                    raise
                for k in keys:
                    if k.endswith("/"):
                        if depth < MAX_DEPTH:
                            stack.append((folder + k, depth + 1))
                    else:
                        out.append({"id": folder + k, "name": folder + k, "group": ""})
            self._names = sorted(out, key=lambda i: i["name"].lower())[:ITEM_LIMIT]
        return self._names

    def fields(self, item) -> list[Any]:
        return sorted(k for k, v in self._values(item)[0].items() if v)

    def read(self, item, field):
        return pick_field(item, field, self._values(item)[0])

    def write(self, item, values) -> None:
        self.refresh()
        try:
            current, version = self._values(item)
        except SecretVaultError as e:
            if not e.missing:
                raise
            current, version = {}, 0
        # `cas` impede que duas gravações ao mesmo tempo apaguem o campo uma da outra
        body = {"data": {**current, **values}, "options": {"cas": version}} if version else {"data": dict(values)}
        self._api("POST", self._path("data", item), body)
        self.refresh()
