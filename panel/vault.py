"""Criptografia em repouso dos segredos guardados no SQLite (senhas de bancos, variáveis, tokens, chaves).

- Algoritmo: AES-256-GCM (biblioteca `cryptography`, obrigatória). Sem ela, o painel não liga e diz o que instalar.
- Versões até a 2.4.1 usavam outra cifra ("enc:s1:") quando a biblioteca faltava. O painel ainda a lê, para passar esses valores ao AES-GCM
  na primeira vez que liga e para abrir backups antigos; nada mais é gravado com ela.
- A chave mestra vem de PANEL_MASTER_KEY (base64 de 32 bytes) ou do arquivo data/master.key (permissão 0600), criado no primeiro uso.
- Valores cifrados começam com "enc:". Quem lê o banco sem a chave (cópia do arquivo, backup, dump) vê apenas texto cifrado.
"""
import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from . import legacy

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except Exception:  # noqa: BLE001
    AESGCM = None       # type: ignore[assignment,misc]

WRONG_KEY = "não foi possível decifrar: a chave mestra não confere com a deste banco"
P_AES, P_OLD = "enc:v1:", "enc:s1:"
NEXT_KEY = "master.key.new"          # a chave que está entrando, enquanto a troca não termina
MISSING = "falta a biblioteca de criptografia do Python, usada para guardar os segredos (AES-256-GCM). Instale com: sudo apt install -y python3-cryptography (no Fedora: sudo dnf install -y python3-cryptography)"


class VaultError(Exception):
    pass


def available() -> bool:
    return AESGCM is not None


def require_aes() -> None:
    if not available():
        raise VaultError(MISSING)


def write_key(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def _b64(b) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Vault:
    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise VaultError("a chave mestra precisa ter 32 bytes (base64)")
        self.key = key
        self._k_enc = hmac.new(key, legacy.VAULT_ENC, hashlib.sha256).digest()
        self._k_mac = hmac.new(key, legacy.VAULT_MAC, hashlib.sha256).digest()

    # ---- chave
    @staticmethod
    def generate_key() -> str:
        return _b64(os.urandom(32))

    @classmethod
    def from_text(cls, text):
        try:
            return cls(_unb64(text.strip()))
        except Exception as e:  # noqa: BLE001
            raise VaultError("PANEL_MASTER_KEY inválida: use 32 bytes em base64 (gere com: python -m panel master-key --new)") from e

    @classmethod
    def load(cls, data_dir: Path, create=True):
        env = os.environ.get("PANEL_MASTER_KEY", "").strip()
        if env:
            return cls.from_text(env), "env"
        f = Path(data_dir) / "master.key"
        if f.exists():
            return cls.from_text(f.read_text()), "arquivo"
        if not create:
            return None, "ausente"
        key = cls.generate_key()
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(key + "\n")
        return cls.from_text(key), "arquivo (criada agora)"

    def text(self) -> str:
        """A chave no formato do arquivo master.key."""
        return _b64(self.key)

    # ---- uso
    @staticmethod
    def is_sealed(v) -> bool:
        return isinstance(v, str) and v.startswith((P_AES, P_OLD))

    def seal(self, text: str) -> str:
        if text is None or text == "" or self.is_sealed(text):
            return text
        require_aes()
        nonce = os.urandom(12)
        return P_AES + _b64(nonce + AESGCM(self.key).encrypt(nonce, text.encode(), None))

    def open(self, token: str) -> str:
        if not self.is_sealed(token):
            return token
        try:
            if token.startswith(P_AES):
                require_aes()
                b = _unb64(token[len(P_AES):])
                return AESGCM(self.key).decrypt(b[:12], b[12:], None).decode()
            b = _unb64(token[len(P_OLD):])
            nonce, ct, tag = b[:16], b[16:-32], b[-32:]
            if not hmac.compare_digest(tag, hmac.new(self._k_mac, nonce + ct, hashlib.sha256).digest()):
                raise VaultError(WRONG_KEY)
            return bytes(a ^ c for a, c in zip(ct, self._stream(nonce, len(ct)))).decode()
        except VaultError:
            raise
        except Exception as e:  # noqa: BLE001
            raise VaultError(WRONG_KEY) from e

    # ---- assinatura de atestados (integridade entre build e deploy). Chave derivada: nunca usa a chave mestra diretamente
    def sign(self, data: bytes) -> str:
        return _b64(hmac.new(hmac.new(self.key, legacy.VAULT_ATTEST, hashlib.sha256).digest(), data, hashlib.sha256).digest())

    def verify(self, data: bytes, sig: str) -> bool:
        return bool(sig) and hmac.compare_digest(self.sign(data), sig)

    def _stream(self, nonce, n):
        out, ctr = b"", 0
        while len(out) < n:
            out += hmac.new(self._k_enc, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
            ctr += 1
        return out[:n]


def new_secret(n=24) -> str:
    return secrets.token_urlsafe(n)
