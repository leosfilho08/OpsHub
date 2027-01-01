"""Cifra dos arquivos que saem do servidor: AES-256-GCM em blocos de 1 MiB, com a chave tirada da senha da cópia.

O arquivo leva tudo o que é preciso para abrir, menos a senha: por isso a cópia pode ser lida em uma máquina nova, sem a chave mestra
do painel. Cada bloco tem o seu número e a marca de último; trocar, repetir ou cortar um bloco faz a leitura falhar.

    OPSBKP1\\n | sal (16) | prefixo (7) | bloco cifrado… (1 MiB + 16)"""
import functools
import hashlib
import os
import struct

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = InvalidTag = None      # type: ignore[assignment,misc]

MAGIC, SALT, PREFIX, CHUNK, TAG = b"OPSBKP1\n", 16, 7, 1 << 20, 16
HEADER = len(MAGIC) + SALT + PREFIX
MISSING = "instale a biblioteca de criptografia do Python (no Ubuntu: sudo apt install python3-cryptography) e reinicie o painel"


class CryptError(Exception):
    pass


@functools.lru_cache(maxsize=4)
def derive(passphrase, salt):
    """Lenta de propósito (cerca de 0,1 s e 32 MB): adivinhar a senha testando uma por uma fica caro."""
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 2 ** 20, dklen=32)


def _cipher(passphrase, salt):
    if AESGCM is None:
        raise CryptError(MISSING)
    return AESGCM(derive(passphrase, salt))


def _nonce(prefix, number, last):
    return prefix + struct.pack(">IB", number, last)


def sealed_size(size):
    return HEADER + size + TAG * max(1, -(-size // CHUNK))


class Sealed:
    """Lê `source` (arquivo aberto, com `size` bytes) já cifrado, sem gravar uma cópia no disco."""
    def __init__(self, source, size, passphrase, salt) -> None:
        prefix = os.urandom(PREFIX)
        self.size, self._source, self._left, self._prefix, self._number = sealed_size(size), source, size, prefix, 0
        self._cipher, self._ready, self._done = _cipher(passphrase, salt), bytearray(MAGIC + salt + prefix), False

    def read(self, n=-1) -> bytes:
        while not self._done and (n < 0 or len(self._ready) < n):
            piece = self._source.read(min(CHUNK, self._left))
            self._left -= len(piece)
            if self._left and not piece:
                raise CryptError("o arquivo mudou de tamanho durante a cópia")
            self._done = not self._left
            self._ready += self._cipher.encrypt(_nonce(self._prefix, self._number, self._done), piece, None)
            self._number += 1
        n = len(self._ready) if n < 0 else n
        out = bytes(self._ready[:n])
        del self._ready[:n]
        return out


def unseal(source, target, passphrase) -> None:
    """Decifra `source` em `target` (arquivos abertos). CryptError se a senha não serve ou se o arquivo foi alterado."""
    head = source.read(HEADER)
    if len(head) != HEADER or not head.startswith(MAGIC):
        raise CryptError("este arquivo não é uma cópia feita pela Opsteira")
    salt, prefix = head[len(MAGIC):-PREFIX], head[-PREFIX:]
    cipher, number, piece = _cipher(passphrase, salt), 0, _exactly(source, CHUNK + TAG)
    while True:
        after = _exactly(source, CHUNK + TAG)
        try:
            target.write(cipher.decrypt(_nonce(prefix, number, not after), piece, None))
        except InvalidTag:
            raise CryptError("a senha da cópia não é esta, ou o arquivo está danificado" if number == 0 else "o arquivo da cópia está danificado ou incompleto") from None
        if not after:
            return
        piece, number = after, number + 1


def _exactly(source, n) -> bytes:
    """Conexões de rede entregam aos pedaços; só devolve menos que `n` no fim do arquivo."""
    out = bytearray()
    while len(out) < n and (piece := source.read(n - len(out))):
        out += piece
    return bytes(out)
