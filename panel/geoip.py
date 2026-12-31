"""De que país é um endereço, sem perguntar a ninguém: a tabela vem com o painel (panel/geodata) e só ocupa memória enquanto é usada.

O endereço chega aqui já cortado pelo proxy (proxy.py apaga o fim dele), o que basta para o país e não diz quem foi.
Para trocar a tabela por uma mais nova: scripts/geo/build.py."""
import array
import ipaddress
import lzma
import sys
from bisect import bisect_right
from pathlib import Path

FILE = Path(__file__).resolve().parent / "geodata" / "ips.xz"
DATA_FROM = "12/2026"
LOCAL, UNKNOWN = "local", ""      # rede de casa ou da empresa; e endereço que a tabela não conhece
NOBODY = "ZZ"


class Countries:
    """A tabela aberta. Fica com quem a criou: quando ele termina, a memória volta."""

    def __init__(self, file=FILE) -> None:
        raw = lzma.decompress(file.read_bytes())
        n = int.from_bytes(raw[:2], "little")
        self.names = [raw[2 + 2 * i:4 + 2 * i].decode() for i in range(n)]
        self.tables, at = {}, 2 + 2 * n
        for version in (4, 6):
            size = int.from_bytes(raw[at:at + 4], "little")
            planes = bytearray(8 * size)
            for i in range(8):
                planes[i::8] = raw[at + 4 + i * size:at + 4 + (i + 1) * size]
            starts = array.array("Q", bytes(planes))
            if sys.byteorder == "big":
                starts.byteswap()
            total = 0
            for i, gap in enumerate(starts):
                total += gap
                starts[i] = total
            self.tables[version] = starts, raw[at + 4 + 8 * size:at + 4 + 9 * size]
            at += 4 + 9 * size

    def find(self, address):
        """A sigla do país (BR), LOCAL ou UNKNOWN."""
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return UNKNOWN
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global:
            return LOCAL
        starts, owners = self.tables[ip.version]
        at = bisect_right(starts, int(ip) >> (8 if ip.version == 4 else 80)) - 1
        name = self.names[owners[at]] if at >= 0 else NOBODY
        return UNKNOWN if name == NOBODY else name
