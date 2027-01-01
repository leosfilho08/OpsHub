"""Bitwarden e Vaultwarden, com o mesmo protocolo dos aplicativos oficiais.

Preferimos falar o protocolo a instalar o programa `bw`: ele traz um Node.js inteiro (mais de 100 MB) e um processo por leitura.
O cofre é baixado cifrado e cada valor só é aberto quando alguém precisa dele.
"""
import re
import uuid
from typing import Any

from .. import legacy
from . import bwcrypto as crypto
from .base import ITEM_LIMIT, Provider, SecretVaultError, pick_field
from .net import HttpError, call, clean_url

CLOUD = {"us": ("https://identity.bitwarden.com", "https://api.bitwarden.com"), "eu": ("https://identity.bitwarden.eu", "https://api.bitwarden.eu")}
SECURE_NOTE, HIDDEN = 2, 1
UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
LINUX_CLI = "25"
CLIENT_HEADERS = {"Bitwarden-Client-Name": "cli", "Bitwarden-Client-Version": "2026.9.0", "Device-Type": LINUX_CLI}


def endpoints(config):
    """(identidade, api) da nuvem do Bitwarden ou de um servidor próprio."""
    region = config.get("region") or "self"
    if region in CLOUD:
        return CLOUD[region]
    base = clean_url(config.get("url"))
    return f"{base}/identity", f"{base}/api"


def _get(data, name, default=None):
    """Bitwarden e Vaultwarden variam entre `campo` e `Campo`."""
    return data.get(name, data.get(name[:1].upper() + name[1:], default)) if isinstance(data, dict) else default


class BitwardenProvider(Provider):
    kind = "bitwarden"
    can_write = True
    config_fields = ("region", "url", "email", "client_id")
    secret_fields = ("password", "client_secret")

    def __init__(self, config, secrets) -> None:
        super().__init__(config, secrets)
        self._token = self._private = None
        self._user_key: Any = None
        self._data: list[Any] | None = None
        self._org_keys = {}

    @classmethod
    def validate(cls, config, secrets) -> None:
        crypto.require_library()
        if config.get("region") not in ("us", "eu", "self"):
            raise SecretVaultError("escolha onde o cofre está: nuvem do Bitwarden ou servidor próprio")
        endpoints(config)
        if not re.fullmatch(r"[^\s@]+@[^\s@]+", config.get("email") or ""):
            raise SecretVaultError("informe o e-mail da conta do cofre")
        if not secrets.get("password"):
            raise SecretVaultError("informe a senha mestra da conta")
        if bool(config.get("client_id")) != bool(secrets.get("client_secret")):
            raise SecretVaultError("a chave de API tem duas partes: client_id e client_secret; preencha as duas ou nenhuma")
        if config.get("client_id") and not config["client_id"].startswith("user."):
            raise SecretVaultError("use a chave de API pessoal, cujo client_id começa com «user.»")

    # ---------------------------------------------------------------- sessão
    def _login(self) -> None:
        identity, _ = endpoints(self.config)
        email, password = self.config["email"].strip().lower(), self.secrets["password"]
        device = {"device_identifier": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{legacy.DEVICE}:{identity}:{email}")), "device_name": "Opsteira", "device_type": LINUX_CLI}
        try:
            if self.config.get("client_id"):
                answer = call("POST", f"{identity}/connect/token", CLIENT_HEADERS, form={
                    "grant_type": "client_credentials", "scope": "api", "client_id": self.config["client_id"], "client_secret": self.secrets["client_secret"], **device})
                key = crypto.master_key(password, *self._kdf_of(answer, email))
            else:
                key = crypto.master_key(password, email, self._kdf(call("POST", f"{identity}/accounts/prelogin", CLIENT_HEADERS, data={"email": email})))
                answer = call("POST", f"{identity}/connect/token", CLIENT_HEADERS, form={
                    "grant_type": "password", "scope": "api offline_access", "client_id": "cli", "username": email, "password": crypto.password_hash(key, password), **device})
        except HttpError as e:
            raise SecretVaultError(self._login_problem(e)) from None
        wrapped = _get(answer, "key") or _get(self._unlock(answer), "masterKeyEncryptedUserKey")
        if not _get(answer, "access_token") or not wrapped:
            raise SecretVaultError(crypto.NEW_FORMAT if _get(answer, "access_token") else "o cofre não aceitou a entrada")
        self._user_key = crypto.decrypt(wrapped, crypto.stretch(key))
        if len(self._user_key) != 64:
            raise SecretVaultError(crypto.NEW_FORMAT)
        self._token = answer["access_token"]

    @staticmethod
    def _unlock(answer):
        return _get(_get(answer, "userDecryptionOptions", {}), "masterPasswordUnlock") or {}

    @staticmethod
    def _kdf(data) -> dict[str, Any]:
        return {"type": int(_get(data, "kdf") or 0), "iterations": _get(data, "kdfIterations") or 600_000, "memory": _get(data, "kdfMemory"), "parallelism": _get(data, "kdfParallelism")}

    def _kdf_of(self, answer, email) -> tuple[Any, dict[str, Any]]:
        """(sal, derivação) informados na entrada por chave de API."""
        unlock = self._unlock(answer)
        k = _get(unlock, "kdf")
        if isinstance(k, dict):
            return _get(unlock, "salt") or email, {"type": int(_get(k, "kdfType") or 0), "iterations": _get(k, "iterations"), "memory": _get(k, "memory"), "parallelism": _get(k, "parallelism")}
        return email, self._kdf(answer)

    @staticmethod
    def _login_problem(error):
        body = error.body if isinstance(error.body, dict) else {}
        text = str(_get(_get(body, "errorModel", {}), "message") or body.get("error_description") or "")
        if _get(body, "twoFactorProviders") is not None or _get(body, "twoFactorProviders2"):
            return "esta conta pede verificação em duas etapas; preencha a chave de API pessoal (Configurações da conta, Segurança, Chaves), que dispensa o código"
        if "device" in text.lower() and "verif" in text.lower():
            return "o Bitwarden pediu para confirmar um aparelho novo por e-mail; preencha a chave de API pessoal, que dispensa essa confirmação"
        if "update your app" in text.lower():
            return crypto.NEW_FORMAT
        if error.status == 429:
            return "o cofre recebeu tentativas demais; espere alguns minutos e tente de novo"
        if error.status in (400, 401, 403):
            return "o cofre recusou a entrada; confira o e-mail, a senha mestra e a chave de API"
        return str(error)

    def _api(self, method, path, data=None):
        _, api = endpoints(self.config)
        for attempt in (1, 2):
            if not self._token:
                self._login()
            try:
                return call(method, f"{api}{path}", {**CLIENT_HEADERS, "Authorization": f"Bearer {self._token}"}, data=data)
            except HttpError as e:
                if e.status != 401 or attempt == 2:
                    raise
                self._token = None          # a sessão venceu: entra de novo, uma vez

    def refresh(self) -> None:
        self._data = None

    def _sync(self):
        if self._data is None:
            data = self._api("GET", "/sync?excludeDomains=true")
            profile = _get(data, "profile") or {}
            self._private, self._org_keys = _get(profile, "privateKey"), {}
            self._orgs = {_get(o, "id"): o for o in _get(profile, "organizations") or []}
            self._folders = {_get(f, "id"): _get(f, "name") for f in _get(data, "folders") or []}
            self._data = [c for c in _get(data, "ciphers") or [] if not _get(c, "deletedDate")]
        return self._data

    # ---------------------------------------------------------------- abrir itens
    def _org_key(self, org):
        if org not in self._org_keys:
            wrapped = _get(self._orgs.get(org) or {}, "key")
            if not wrapped:
                raise SecretVaultError("esta conta não tem mais acesso à organização do item")
            self._org_keys[org] = crypto.unwrap_rsa(wrapped, crypto.decrypt(self._private, self._user_key))
        return self._org_keys[org]

    def _key(self, cipher):
        org = _get(cipher, "organizationId")
        key = self._org_key(org) if org else self._user_key
        return crypto.decrypt(_get(cipher, "key"), key) if _get(cipher, "key") else key

    def _name(self, cipher):
        return crypto.decrypt_text(_get(cipher, "name"), self._key(cipher))

    def _find(self, item):
        found = []
        for c in self._sync():
            if UUID.match(item):
                if _get(c, "id", "").lower() == item.lower():
                    return c
                continue
            try:
                if self._name(c) == item:
                    found.append(c)
            except SecretVaultError:
                continue            # um item que não abre não impede o uso dos outros
        if len(found) > 1:
            raise SecretVaultError(f"há {len(found)} itens chamados «{item}» no cofre; escolha pelo botão de busca, que usa o identificador", missing=True)
        if not found:
            raise SecretVaultError(f"o item «{item}» não existe no cofre, ou esta conta não o vê", missing=True)
        return found[0]

    def _values(self, cipher) -> dict[Any, Any]:
        """{campo: texto cifrado}. Campos próprios do usuário vencem os padrões de mesmo nome."""
        key = self._key(cipher)
        login, ssh = _get(cipher, "login") or {}, _get(cipher, "sshKey") or {}
        uris = _get(login, "uris") or []
        out = {"senha": _get(login, "password"), "usuario": _get(login, "username"), "endereco": _get(uris[0], "uri") if uris else None,
               "notas": _get(cipher, "notes"), "chave-privada": _get(ssh, "privateKey")}
        for f in _get(cipher, "fields") or []:
            if _get(f, "name") and _get(f, "value"):
                out[crypto.decrypt_text(_get(f, "name"), key)] = _get(f, "value")
        return {k: v for k, v in out.items() if v}

    # ---------------------------------------------------------------- interface
    def check(self) -> str:
        self._token = self._data = None
        n = len(self._sync())
        return f"entrou como {self.config['email']} e encontrou {n} {'item' if n == 1 else 'itens'}"

    def items(self) -> list[Any]:
        out = []
        for c in self._sync()[:ITEM_LIMIT * 5]:
            try:
                org = _get(c, "organizationId")
                folder = self._folders.get(_get(c, "folderId"))
                out.append({"id": _get(c, "id"), "name": self._name(c),
                            "group": str(_get(self._orgs.get(org) or {}, "name") or "") if org else (crypto.decrypt_text(folder, self._user_key) if folder else "")})
            except SecretVaultError:
                continue
        return sorted(out, key=lambda i: i["name"].lower())[:ITEM_LIMIT]

    def fields(self, item) -> list[Any]:
        return sorted(self._values(self._find(item)))

    def read(self, item, field):
        cipher = self._find(item)
        return crypto.decrypt_text(pick_field(item, field, self._values(cipher)), self._key(cipher))

    def write(self, item, values) -> None:
        self.refresh()
        try:
            cipher = self._find(item)
        except SecretVaultError as e:
            if not e.missing or "há " in str(e):
                raise
            cipher = None
        key = self._key(cipher) if cipher else self._user_key
        fields = [f for f in (_get(cipher, "fields") or []) if crypto.decrypt_text(_get(f, "name"), key) not in values] if cipher else []
        fields += [{"name": crypto.encrypt(k, key), "value": crypto.encrypt(v, key), "type": HIDDEN} for k, v in values.items()]
        if cipher:
            body = {**cipher, "fields": fields, "lastKnownRevisionDate": _get(cipher, "revisionDate")}
            self._api("PUT", f"/ciphers/{_get(cipher, 'id')}", body)
        else:
            self._api("POST", "/ciphers", {"type": SECURE_NOTE, "name": crypto.encrypt(item, key), "notes": None, "favorite": False,
                                           "reprompt": 0, "secureNote": {"type": 0}, "fields": fields})
        self.refresh()


def register_account(base_url, email, password) -> None:
    """Cria a conta do painel em um Vaultwarden recém-instalado."""
    account = crypto.new_account(email, password)
    identity = f"{clean_url(base_url)}/identity"
    token = call("POST", f"{identity}/accounts/register/send-verification-email", CLIENT_HEADERS, data={"email": email, "name": "Opsteira", "receiveMarketingEmails": False})
    call("POST", f"{identity}/accounts/register/finish", CLIENT_HEADERS, data={**account, "emailVerificationToken": token})
