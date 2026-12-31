"""Criptografia do Bitwarden, conforme o documento público de segurança e os clientes de código aberto.

O servidor nunca vê a senha mestra nem os segredos: tudo é aberto aqui, na memória do painel.
"""
import base64
import binascii
import hashlib
import hmac
import os
from typing import Any

from .base import SecretVaultError

try:
    from cryptography.exceptions import InvalidKey, UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7
except Exception:  # noqa: BLE001  (biblioteca opcional do painel)
    Cipher = None       # type: ignore[assignment,misc]

PBKDF2, ARGON2ID = 0, 1
AES_CBC_HMAC, RSA_SHA256, RSA_SHA1 = "2", "3", "4"
NEW_FORMAT = "este cofre usa o formato de criptografia mais novo do Bitwarden, que o painel ainda não lê"


def require_library() -> None:
    if Cipher is None:
        raise SecretVaultError("para usar o Bitwarden, instale a biblioteca de criptografia do Python (no Ubuntu: sudo apt install python3-cryptography) e reinicie o painel")


def b64(raw) -> str:
    return base64.b64encode(raw).decode()


def unb64(text):
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise SecretVaultError("o cofre devolveu um dado que não consegui ler") from None


# ------------------------------------------------------------------ chaves
def hkdf_expand(key, info, size):
    out, block, n = b"", b"", 1
    while len(out) < size:
        block = hmac.new(key, block + info.encode() + bytes([n]), hashlib.sha256).digest()
        out, n = out + block, n + 1
    return out[:size]


def master_key(password, salt, kdf):
    """kdf: {"type", "iterations", "memory", "parallelism"}. Os limites evitam que um servidor hostil enfraqueça ou trave a conta."""
    salt, password, rounds = salt.strip().lower().encode(), password.encode(), int(kdf["iterations"])
    if kdf["type"] == PBKDF2:
        if not 5000 <= rounds <= 2_000_000:
            raise SecretVaultError("o cofre pediu um número de repetições fora do esperado para a senha mestra")
        return hashlib.pbkdf2_hmac("sha256", password, salt, rounds)
    if kdf["type"] != ARGON2ID:
        raise SecretVaultError("o cofre usa uma derivação de senha que o painel não conhece")
    memory, lanes = int(kdf.get("memory") or 0), int(kdf.get("parallelism") or 0)
    if not (2 <= rounds <= 10 and 15 <= memory <= 1024 and 1 <= lanes <= 16):
        raise SecretVaultError("o cofre pediu parâmetros do Argon2id fora do esperado")
    try:
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
        return Argon2id(salt=hashlib.sha256(salt).digest(), length=32, iterations=rounds, lanes=lanes, memory_cost=memory * 1024).derive(password)
    except (ImportError, UnsupportedAlgorithm):
        raise SecretVaultError("esta conta usa Argon2id, que a versão instalada da biblioteca de criptografia não tem; atualize-a ou troque a conta para PBKDF2") from None


def password_hash(key, password) -> str:
    """O que o servidor recebe no lugar da senha."""
    return b64(hashlib.pbkdf2_hmac("sha256", key, password.encode(), 1))


def stretch(key):
    return hkdf_expand(key, "enc", 32) + hkdf_expand(key, "mac", 32)


def shareable_key(secret, name, info):
    return hkdf_expand(hmac.new(f"bitwarden-{name}".encode(), secret, hashlib.sha256).digest(), info, 64)


# ------------------------------------------------------------------ textos cifrados
def decrypt(text, key):
    """Abre um texto cifrado do tipo 2 (AES-256-CBC com HMAC-SHA256), conferindo a assinatura antes."""
    kind, _, rest = str(text or "").partition(".")
    if kind != AES_CBC_HMAC:
        raise SecretVaultError(NEW_FORMAT)
    parts = rest.split("|")
    if len(parts) != 3 or len(key) != 64:
        raise SecretVaultError(NEW_FORMAT)
    iv, data, mac = (unb64(p) for p in parts)
    if not hmac.compare_digest(hmac.new(key[32:], iv + data, hashlib.sha256).digest(), mac):
        raise SecretVaultError("não consegui abrir o cofre com esta senha mestra")
    try:
        d = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).decryptor()
        u = PKCS7(128).unpadder()
        return u.update(d.update(data) + d.finalize()) + u.finalize()
    except ValueError:
        raise SecretVaultError("o cofre devolveu um dado que não consegui ler") from None


def decrypt_text(text, key) -> str:
    return decrypt(text, key).decode("utf-8", "replace") if text else ""


def encrypt(raw, key) -> str:
    raw = raw.encode() if isinstance(raw, str) else raw
    iv, p = os.urandom(16), PKCS7(128).padder()
    e = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    data = e.update(p.update(raw) + p.finalize()) + e.finalize()
    return f"{AES_CBC_HMAC}.{b64(iv)}|{b64(data)}|{b64(hmac.new(key[32:], iv + data, hashlib.sha256).digest())}"


def unwrap_rsa(text, private_der):
    """Chave de uma organização, cifrada com a chave pública da conta."""
    kind, _, rest = str(text or "").partition(".")
    if kind not in (RSA_SHA1, RSA_SHA256):
        raise SecretVaultError(NEW_FORMAT)
    # O protocolo do Bitwarden usa SHA-1 no OAEP, onde as fraquezas conhecidas dele (colisões) não se aplicam.
    algo = hashes.SHA1() if kind == RSA_SHA1 else hashes.SHA256()  # nosec B303
    try:
        key: Any = serialization.load_der_private_key(private_der, None)
        return key.decrypt(unb64(rest.split("|")[0]), padding.OAEP(padding.MGF1(algo), algo, None))
    except (ValueError, InvalidKey):
        raise SecretVaultError("não consegui abrir a chave da organização") from None


# ------------------------------------------------------------------ conta nova
def new_account(email, password, iterations=600_000) -> dict[str, Any]:
    """Tudo que o servidor precisa para criar uma conta, sem revelar a senha a ele."""
    require_library()
    kdf = {"type": PBKDF2, "iterations": iterations}
    mk = master_key(password, email, kdf)
    user_key = os.urandom(64)
    pair = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = pair.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = pair.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return {"email": email, "kdf": PBKDF2, "kdfIterations": iterations, "masterPasswordHash": password_hash(mk, password), "key": encrypt(user_key, stretch(mk)),
            "keys": {"publicKey": b64(public), "encryptedPrivateKey": encrypt(private, user_key)}}
