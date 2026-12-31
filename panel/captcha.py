"""Captcha embutido (sem serviço externo): imagem SVG com texto distorcido, resposta de uso único e validade curta.

Os caracteres são desenhados como polígonos (não como <text>), então a resposta não está no código-fonte da imagem.
É uma barreira contra robôs simples e tentativas em massa; contra robôs sofisticados use Turnstile/hCaptcha/reCAPTCHA
(configuráveis na página Acesso e login). O captcha nunca substitui o bloqueio por tentativas nem a política de senha."""
import base64
import secrets
import threading
import time

_RND = secrets.SystemRandom()

# alfabeto sem caracteres ambíguos (sem 0/O, 1/I, 5/S nem Z)
ALPHABET = "2346789ABCDEFGHJKLMNPRTUVWXY"

FONT = {
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
}
assert set(ALPHABET) == set(FONT), set(ALPHABET) ^ set(FONT)

W, H, CELL = 230, 74, 5.2
INK = ["#0b3d5c", "#5b1d6b", "#7a2e0e", "#0d5a3a", "#3b2f8f", "#8a1c3c"]


def _j(a=0.9):
    return _RND.uniform(-a, a)


def _glyph_path(ch) -> str:
    """Cada 'pixel' vira um quadrilátero com cantos levemente deslocados (a grade deixa de ser perfeita)."""
    out = []
    for r, row in enumerate(FONT[ch]):
        for c, v in enumerate(row):
            if v != "#":
                continue
            x, y = c * CELL, r * CELL
            pts = [(x + _j(), y + _j()), (x + CELL + _j(), y + _j()), (x + CELL + _j(), y + CELL + _j()), (x + _j(), y + CELL + _j())]
            out.append("M" + " L".join(f"{px:.1f} {py:.1f}" for px, py in pts) + "Z")
    return "".join(out)


def render_svg(text: str) -> str:
    n = len(text)
    slot = (W - 24) / n
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Captcha: digite os caracteres da imagem">',
             f'<rect width="{W}" height="{H}" rx="8" fill="#f1f4f7"/>']
    for _ in range(5):   # linhas de fundo
        parts.append(f'<path d="M{_RND.uniform(0, 30):.0f} {_RND.uniform(5, H - 5):.0f} C{_RND.uniform(50, 100):.0f} {_RND.uniform(0, H):.0f} {_RND.uniform(120, 170):.0f} {_RND.uniform(0, H):.0f} {W} {_RND.uniform(5, H - 5):.0f}" '
                     f'stroke="{_RND.choice(["#9fb3c8", "#c9a9b8", "#a8c9b4"])}" stroke-width="{_RND.uniform(1, 2.2):.1f}" fill="none"/>')
    for i, ch in enumerate(text):
        sc = _RND.uniform(0.82, 1.1)
        x = 12 + i * slot + _RND.uniform(-2, 4)
        y = _RND.uniform(11, 20)
        rot = _RND.uniform(-17, 17)
        skew = _RND.uniform(-14, 14)
        parts.append(f'<g transform="translate({x:.1f} {y:.1f}) rotate({rot:.1f} 13 17) skewX({skew:.1f}) scale({sc:.2f})"><path d="{_glyph_path(ch)}" fill="{_RND.choice(INK)}"/></g>')
    for _ in range(2):   # riscos por cima do texto
        parts.append(f'<path d="M{_RND.uniform(0, 40):.0f} {_RND.uniform(15, 60):.0f} Q{_RND.uniform(80, 150):.0f} {_RND.uniform(0, H):.0f} {W} {_RND.uniform(15, 60):.0f}" stroke="{_RND.choice(INK)}" stroke-opacity=".55" stroke-width="1.6" fill="none"/>')
    for _ in range(55):
        parts.append(f'<circle cx="{_RND.uniform(0, W):.0f}" cy="{_RND.uniform(0, H):.0f}" r="{_RND.uniform(.6, 1.5):.1f}" fill="{_RND.choice(INK)}" fill-opacity=".5"/>')
    parts.append("</svg>")
    return "".join(parts)


def data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


class CaptchaStore:
    """Desafios em memória: uso único (acertando ou errando), validade curta, tamanho limitado."""

    def __init__(self, ttl=180, cap=4000, length=5) -> None:
        self.ttl, self.cap, self.length = ttl, cap, length
        self._d, self._mu = {}, threading.Lock()

    def new(self) -> tuple[str, str, str]:
        now = time.time()
        text = "".join(secrets.choice(ALPHABET) for _ in range(self.length))
        cid = secrets.token_urlsafe(16)
        with self._mu:
            if len(self._d) >= self.cap:
                for k in [k for k, v in self._d.items() if v[1] < now]:
                    del self._d[k]
                while len(self._d) >= self.cap:     # ainda cheio: descarta os mais antigos
                    self._d.pop(next(iter(self._d)))
            self._d[cid] = (text, now + self.ttl)
        return cid, render_svg(text), text

    def check(self, cid, answer) -> bool:
        with self._mu:
            item = self._d.pop(str(cid or ""), None)
        if not item or item[1] < time.time():
            return False
        return secrets.compare_digest(item[0], "".join(str(answer or "").upper().split()))
