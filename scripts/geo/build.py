"""Refaz os dados do mapa dos acessos: a tabela de endereços por país, os pontos do globo e as bandeiras.

Só para quem desenvolve; o painel não chama este arquivo nem usa a internet para isto. Em uma pasta vazia:

    curl -O http://archive.ubuntu.com/ubuntu/pool/universe/g/geoip-database/geoip-database_AAAAMMDD.orig.tar.xz    (tem o dbip-country-lite.csv)
    npm pack world-atlas@2.0.2 circle-flags@2.8.3
    pip download --no-deps pycountry                                                                                 (tem o iso3166-1.json)

Extraia os quatro, cada um na sua pasta, e rode:

    python3 scripts/geo/build.py dbip-country-lite.csv world-atlas/package circle-flags/package iso3166-1.json

As licenças ficam em panel/geodata/LICENCAS.txt e panel/static/img/flags/LICENCAS.txt. Ao trocar os dados, atualize a data em panel/geoip.py."""
import array
import base64
import csv
import ipaddress
import json
import lzma
import math
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOTS = 14000                 # pontos na esfera inteira; ui/src/globe.ts usa o mesmo número
# lugares sem desenho próprio no mapa: [latitude, longitude]
SMALL = {"BQ": (12, -68), "BV": (-54, 3), "CC": (-12, 97), "CX": (-10, 106), "GF": (4, -53), "GI": (36, -5), "GP": (16, -62), "MQ": (15, -61), "RE": (-21, 56), "SJ": (78, 16),
         "TK": (-9, -172), "TV": (-8, 178), "UM": (19, 167), "XK": (43, 21), "YT": (-13, 45)}


def table(rows, bits, keep):
    """[(início, país)] em blocos de `keep` bits, com os vizinhos do mesmo país juntos. Um bloco dividido fica com o país do começo dele."""
    shift, out = bits - keep, []
    for first, last, country in rows:
        start, end = -(-first >> shift), last >> shift
        if end >= start and (not out or out[-1][1] != country):
            out.append((start, country))
    return out


def pack(parts):
    """Cada tabela: quantidade, distâncias entre os inícios (um plano por byte, que comprime melhor) e o país de cada um."""
    names = sorted({c for part in parts for _, c in part})
    head = "".join(names).encode()
    body = [len(names).to_bytes(2, "little"), head]
    for part in parts:
        starts = [s for s, _ in part]
        gaps = array.array("Q", [starts[0], *(b - a for a, b in zip(starts, starts[1:]))])
        if sys.byteorder == "big":
            gaps.byteswap()
        raw = gaps.tobytes()
        body += [len(part).to_bytes(4, "little"), *(raw[i::8] for i in range(8)), bytes(names.index(c) for _, c in part)]
    raw = b"".join(body)
    # o dicionário do tamanho dos dados: com o padrão, abrir a tabela reservaria 64 MB
    return lzma.compress(raw, filters=[{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": max(4096, len(raw))}])


def shapes(path, layer):
    """[(id, nome, [polígonos])] de um TopoJSON; cada polígono é uma lista de anéis de (longitude, latitude)."""
    topo = json.loads(Path(path).read_text(encoding="utf-8"))
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        line = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            line.append((x * sx + tx, y * sy + ty))
        arcs.append(line)

    def ring(refs):
        out = []
        for i in refs:
            line = arcs[i] if i >= 0 else arcs[~i][::-1]
            out += line[1:] if out else line
        return out
    for g in topo["objects"][layer]["geometries"]:
        polygons = [g["arcs"]] if g["type"] == "Polygon" else g.get("arcs", [])
        yield g.get("id"), g.get("properties", {}).get("name", ""), [[ring(r) for r in p] for p in polygons]


def inside(x, y, rings):
    odd = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                odd = not odd
    return odd


def land(path):
    """Um bit por ponto da espiral de Fibonacci: 1 onde há terra."""
    polygons = [(min(x for x, _ in p[0]), max(x for x, _ in p[0]), min(y for _, y in p[0]), max(y for _, y in p[0]), p) for _, _, ps in shapes(path, "land") for p in ps]
    bits = bytearray((DOTS + 7) // 8)
    for i in range(DOTS):
        lat = math.degrees(math.asin(1 - 2 * (i + 0.5) / DOTS))
        lon = (i * 137.50776405003785 + 180) % 360 - 180
        if any(a <= lon <= b and c <= lat <= d and inside(lon, lat, p) for a, b, c, d, p in polygons):
            bits[i >> 3] |= 1 << (i & 7)
    return base64.b64encode(bytes(bits)).decode()


def middle(ring):
    """(área, longitude, latitude) do centro de um anel."""
    area = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        k = x1 * y2 - x2 * y1
        area, cx, cy = area + k, cx + (x1 + x2) * k, cy + (y1 + y2) * k
    return (abs(area / 2), cx / (3 * area), cy / (3 * area)) if area else (0, *ring[0])


def places(path, iso):
    code = {x["numeric"]: x["alpha_2"] for x in json.loads(Path(iso).read_text(encoding="utf-8"))["3166-1"]}
    out = dict(SMALL)
    for number, _, polygons in shapes(path, "countries"):
        if number in code and polygons:
            _, lon, lat = max(middle(p[0]) for p in polygons)
            out[code[number]] = (round(lat), round(lon))
    missing = sorted(set(code.values()) - set(out))
    if missing:
        sys.exit(f"sem lugar no mapa: {missing}; complete SMALL")
    return out


def main(ips, atlas, flags, iso):
    four, six = [], []
    with open(ips, encoding="utf-8") as f:
        for first, last, country in csv.reader(f):
            a = ipaddress.ip_address(first)
            (four if a.version == 4 else six).append((int(a), int(ipaddress.ip_address(last)), country))
    data = ROOT / "panel/geodata"
    data.mkdir(exist_ok=True)
    (data / "ips.xz").write_bytes(pack([table(four, 32, 24), table(six, 128, 48)]))
    where = places(Path(atlas) / "countries-10m.json", iso)
    text = " ".join(f"{c}{lat},{lon}" for c, (lat, lon) in sorted(where.items()))
    (ROOT / "ui/src/globe-data.ts").write_text(
        "/* Feito por scripts/geo/build.py; não edite. LAND: um bit por ponto da esfera, 1 onde há terra. PLACES: o centro de cada país (latitude,longitude). */\n"
        f"export const DOTS = {DOTS};\nexport const LAND =\n  '{land(Path(atlas) / 'land-50m.json')}';\nexport const PLACES =\n  '{text}';\n", encoding="utf-8")
    target = ROOT / "panel/static/img/flags"
    target.mkdir(exist_ok=True)
    for c in where:
        shutil.copyfile(Path(flags) / "flags" / f"{c.lower()}.svg", target / f"{c.lower()}.svg")


if __name__ == "__main__":
    main(*sys.argv[1:])
