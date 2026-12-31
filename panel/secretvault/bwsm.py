"""Bitwarden Secrets Manager: feito para máquinas, com um token de acesso por projeto (sem senha mestra)."""
import base64
import json
import re
from typing import Any

from . import bwcrypto as crypto
from .base import ITEM_LIMIT, Provider, SecretVaultError
from .bitwarden import CLIENT_HEADERS, UUID, endpoints
from .net import HttpError, call

TOKEN = re.compile(r"^0\.([0-9a-f-]{36})\.([^:\s]+):([A-Za-z0-9+/=]+)$")
VALUE, NOTE = "valor", "nota"


class SecretsManagerProvider(Provider):
    kind = "bwsm"
    config_fields = ("region", "url")
    secret_fields = ("access_token",)

    def __init__(self, config, secrets) -> None:
        super().__init__(config, secrets)
        self._token = self._org = self._key = None
        self._list: list[dict[str, Any]] | None = None

    @classmethod
    def validate(cls, config, secrets) -> None:
        crypto.require_library()
        if config.get("region") not in ("us", "eu", "self"):
            raise SecretVaultError("escolha onde o cofre está: nuvem do Bitwarden ou servidor próprio")
        endpoints(config)
        cls.parse_token(secrets.get("access_token") or "")

    @staticmethod
    def parse_token(text) -> tuple[Any, Any, Any]:
        """(id, segredo, chave) de um token no formato 0.<id>.<segredo>:<semente>."""
        m = TOKEN.match(text.strip())
        seed = crypto.unb64(m.group(3)) if m else b""
        if len(seed) != 16:
            raise SecretVaultError("token de acesso inválido; copie o texto inteiro, que começa com «0.»")
        return m.group(1), m.group(2), crypto.shareable_key(seed, "accesstoken", "sm-access-token")      # type: ignore[union-attr]

    def _login(self) -> None:
        identity, _ = endpoints(self.config)
        token_id, secret, key = self.parse_token(self.secrets["access_token"])
        try:
            answer = call("POST", f"{identity}/connect/token", CLIENT_HEADERS, form={"scope": "api.secrets", "client_id": token_id, "client_secret": secret, "grant_type": "client_credentials"})
        except HttpError as e:
            raise SecretVaultError("o Bitwarden recusou o token de acesso; confira se ele não venceu nem foi revogado" if e.status in (400, 401) else str(e)) from None
        try:
            self._key = crypto.unb64(json.loads(crypto.decrypt(answer["encrypted_payload"], key))["encryptionKey"])
            claims = answer["access_token"].split(".")[1]
            self._org = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["organization"]
        except (KeyError, IndexError, ValueError, TypeError):
            raise SecretVaultError("resposta inesperada do Bitwarden Secrets Manager") from None
        self._token = answer["access_token"]

    def _api(self, path):
        _, api = endpoints(self.config)
        for attempt in (1, 2):
            if not self._token:
                self._login()
            try:
                return call("GET", api + path.replace("{org}", str(self._org)), {**CLIENT_HEADERS, "Authorization": f"Bearer {self._token}"})
            except HttpError as e:
                if e.status != 401 or attempt == 2:
                    raise
                self._token = None

    def refresh(self) -> None:
        self._list = None

    def _secrets(self):
        if self._list is None:
            self._list = [{"id": s["id"], "name": crypto.decrypt_text(s["key"], self._key), "group": ", ".join(crypto.decrypt_text(p["name"], self._key) for p in s.get("projects") or [])}
                          for s in self._api("/organizations/{org}/secrets").get("secrets") or []]
        return self._list

    def check(self) -> str:
        self._token = self._list = None
        n = len(self._secrets())
        return f"o token é válido e enxerga {n} {'segredo' if n == 1 else 'segredos'}"

    def items(self) -> list[Any]:
        return sorted(self._secrets(), key=lambda i: i["name"].lower())[:ITEM_LIMIT]

    def _detail(self, item) -> dict[Any, Any]:
        found = [s for s in self._secrets() if s["id"] == item] if UUID.match(item) else [s for s in self._secrets() if s["name"] == item]
        if not found:
            raise SecretVaultError(f"o segredo «{item}» não existe, ou o token não tem acesso ao projeto dele", missing=True)
        if len(found) > 1:
            raise SecretVaultError(f"há {len(found)} segredos chamados «{item}»; escolha pelo botão de busca, que usa o identificador", missing=True)
        s = self._api(f"/secrets/{found[0]['id']}")
        return {VALUE: s.get("value"), NOTE: s.get("note")}

    def fields(self, item) -> list[Any]:
        return [VALUE]

    def read(self, item, field):
        text = self._detail(item).get(field or VALUE)
        value = crypto.decrypt_text(text, self._key) if text else ""
        if not value:
            raise SecretVaultError(f"o segredo «{item}» não tem «{field or VALUE}» preenchido", missing=True)
        return value
