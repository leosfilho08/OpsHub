"""Testes prontos da Opsteira: a pessoa escolhe o que conferir e preenche dois ou três campos, sem escrever código.

Cada tipo recebe um `Check` e devolve casos (ver testreport.case). Quase todos rodam no próprio painel, que faz os pedidos à aplicação;
o do navegador precisa de um container. Tipo novo: escreva a função, os campos e acrescente em KINDS."""
import http.client
import io
import json
import re
import socket
import ssl
import tarfile
import tempfile
import threading
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from .testreport import FAILED, PASSED, SKIPPED, case
from .words import count

BROWSER_VERSION = "1.66.0"
BROWSER_IMAGE = f"mcr.microsoft.com/playwright/python:v{BROWSER_VERSION}-noble"
BODY_MAX, REDIRECTS, WAIT = 2 << 20, 5, 15
AGENT = {"User-Agent": "Opsteira-Teste", "Accept": "text/html,*/*"}


class KindError(ValueError):
    """Configuração do teste que não dá para usar; a mensagem vai para a tela."""


class NotApplicable(Exception):
    """O teste não se aplica a esta aplicação ou a este momento (ex.: HTTPS sem domínio)."""


@dataclass
class Check:
    url: str                     # endereço direto da versão testada (http://127.0.0.1:porta)
    config: dict
    domain: str = ""             # domínio público, quando há
    log: Any = print
    stop: threading.Event = field(default_factory=threading.Event)


# ------------------------------------------------------------------ pedidos
def _once(url, timeout) -> tuple[Any, dict[str, Any], Any]:
    u = urlsplit(url)
    conn = (http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=ssl.create_default_context()) if u.scheme == "https"
            else http.client.HTTPConnection(u.hostname, u.port, timeout=timeout))
    try:
        conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers=AGENT)
        r = conn.getresponse()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read(BODY_MAX)
    finally:
        conn.close()


def fetch(url, domain="", timeout=WAIT):
    """(status, corpo, ms, erro, endereço final). Só segue redirecionamento dentro da aplicação ou para o domínio dela: quem escolhe o destino
    é a resposta da aplicação, e o painel alcança lugares que ela não deveria alcançar."""
    t0, home, hop = time.monotonic(), urlsplit(url).netloc, url
    try:
        for _ in range(REDIRECTS + 1):
            status, headers, body = _once(hop, timeout)
            to = urljoin(hop, headers.get("location", ""))
            if status not in (301, 302, 303, 307, 308) or not headers.get("location") or urlsplit(to).netloc not in {home, domain} or urlsplit(to).scheme not in ("http", "https"):
                break
            hop = to
        return status, body, (time.monotonic() - t0) * 1000, "", hop
    except (OSError, http.client.HTTPException, ValueError) as e:
        why = "demorou demais para responder" if isinstance(e, (TimeoutError, socket.timeout)) else f"sem resposta ({e})"
        return 0, b"", (time.monotonic() - t0) * 1000, why, hop


def _percentile(values, p) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p / 100))] if values else 0.0


# ------------------------------------------------------------------ tipos
def page(c: Check) -> list[Any]:
    out = []
    for p in c.config["pages"]:
        status, body, ms, err, _ = fetch(c.url + p["path"], c.domain)
        why = err or (f"devolveu o código {status}" if status >= 400 else "")
        if not why and p["text"] and p["text"].casefold() not in body.decode(errors="ignore").casefold():
            why = f"o texto «{p['text']}» não apareceu na página"
        out.append(case(f"Página {p['path']}" + (f" com «{p['text']}»" if p["text"] else ""), FAILED if why else PASSED, ms, why))
    return out


def speed(c: Check) -> list[dict[str, Any]]:
    path, limit, times = c.config["path"], c.config["max_ms"], []
    for _ in range(20):
        status, _, ms, err, _ = fetch(c.url + path, c.domain)
        if err or status >= 400:
            return [case(f"Resposta de {path}", FAILED, ms, err or f"devolveu o código {status}")]
        times.append(ms)
        if c.stop.is_set():
            break
    slow = _percentile(times, 95)
    c.log(f"{len(times)} pedidos em {path}: metade em até {_percentile(times, 50):.0f} ms, os mais lentos em {slow:.0f} ms")
    return [case(f"{path} responde em até {limit} ms", FAILED if slow > limit else PASSED, slow, f"levou {slow:.0f} ms" if slow > limit else "")]


def load(c: Check) -> list[dict[str, Any]]:
    """Várias pessoas ao mesmo tempo, por pouco tempo. Os limites do formulário evitam que o teste derrube a aplicação."""
    path, end = c.config["path"], time.monotonic() + c.config["seconds"]
    times, errors, lock = [], [], threading.Lock()

    def person() -> None:
        while time.monotonic() < end and not c.stop.is_set():
            status, _, ms, err, _ = fetch(c.url + path, c.domain, 10)
            with lock:
                (errors if err or status >= 400 else times).append(err or f"código {status}" if err or status >= 400 else ms)
            time.sleep(0.05)
    crowd = [threading.Thread(target=person, daemon=True) for _ in range(c.config["users"])]
    for t in crowd:
        t.start()
    for t in crowd:
        t.join()
    total, slow = len(times) + len(errors), _percentile(times, 95)
    rate = 100 * len(errors) / total if total else 100
    c.log(f"{total} pedidos em {c.config['seconds']} s com {c.config['users']} pessoas ao mesmo tempo ({total / c.config['seconds']:.0f} por segundo); metade em até {_percentile(times, 50):.0f} ms, os mais lentos em {slow:.0f} ms")
    limit, tolerated = c.config["max_ms"], c.config["max_errors"]
    return [case(f"Até {tolerated}% de erros com {c.config['users']} pessoas", FAILED if rate > tolerated else PASSED, 0, f"{rate:.1f}% de {total} pedidos falharam: {errors[0]}" if rate > tolerated else ""),
            case(f"{path} responde em até {limit} ms com {c.config['users']} pessoas", FAILED if slow > limit or not times else PASSED, slow, f"os mais lentos levaram {slow:.0f} ms" if times and slow > limit else "" if times else "nenhum pedido deu certo")]


def https(c: Check) -> list[dict[str, Any]]:
    if not c.domain:
        raise NotApplicable("a aplicação não tem domínio cadastrado")
    try:
        with socket.create_connection((c.domain, 443), timeout=WAIT) as raw, ssl.create_default_context().wrap_socket(raw, server_hostname=c.domain) as s:
            cert: Any = s.getpeercert()
            ends = ssl.cert_time_to_seconds(cert["notAfter"])
    except ssl.SSLCertVerificationError as e:
        return [case("Certificado válido", FAILED, 0, f"o navegador recusaria este endereço: {e.verify_message}")]
    except OSError as e:
        return [case("Certificado válido", FAILED, 0, f"não foi possível abrir https://{c.domain}: {e}")]
    days, want = int((ends - time.time()) // 86400), c.config["days"]
    status, _, ms, err, final = fetch(f"http://{c.domain}/", c.domain)
    moved = final.startswith("https://")
    return [case("Certificado válido", PASSED), case(f"Certificado vale por mais de {want} dias", FAILED if days < want else PASSED, 0, f"vence em {count(days, 'dia', 'dias')}" if days < want else ""),
            case("O endereço http leva para o https", PASSED if moved else FAILED, ms, "" if moved else err or f"http://{c.domain} respondeu {status} sem mandar para o https")]


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs) -> None:
        self.found += [v for k, v in attrs if v and (tag, k) in {("a", "href"), ("link", "href"), ("script", "src"), ("img", "src")}]


def links(c: Check) -> list[Any]:
    """Segue os endereços da própria aplicação a partir de uma página, em largura, e aponta os que não abrem."""
    start = c.url + c.config["path"]
    queue, origin, bad = [(start, "")], {start: ""}, []
    for n, (url, came) in enumerate(queue):
        if n >= c.config["max"] or c.stop.is_set():
            break
        status, body, ms, err, _ = fetch(url, c.domain)
        if err or status >= 400:
            bad.append(case(f"Link {url[len(c.url):]}", FAILED, ms, (err or f"devolveu o código {status}") + (f"; está em {came}" if came else "")))
            continue
        p = _Links()
        p.feed(body.decode(errors="ignore") if body.lstrip()[:1] == b"<" else "")
        for link in p.found:
            to = urldefrag(urljoin(url, link))[0]
            if urlsplit(to).netloc == urlsplit(c.url).netloc and to not in origin and not re.search(r"(?i)/(logout|sair|signout)\b", to):
                origin[to] = url[len(c.url):] or "/"
                queue.append((to, origin[to]))
    seen = min(len(queue), c.config["max"])
    c.log(f"{count(seen, 'endereço conferido', 'endereços conferidos')} a partir de {c.config['path']}")
    return bad or [case(f"{count(seen, 'link abre', 'links abrem')} a partir de {c.config['path']}", PASSED)]


def browser_job(c) -> tuple[Any, str, dict[str, Any], Any]:
    """(imagem, comando, variáveis, código) do teste que abre as páginas num Chromium de verdade."""
    out, body = tempfile.TemporaryFile(), (Path(__file__).parent / "testbrowser.py").read_bytes()
    with tarfile.open(fileobj=out, mode="w") as tar:
        info = tarfile.TarInfo("src/browser.py")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return BROWSER_IMAGE, f"pip install -q --root-user-action=ignore --break-system-packages playwright=={BROWSER_VERSION} && python3 browser.py", {"TB_PAGES": json.dumps(c["pages"]), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}, out


# ------------------------------------------------------------------ campos
def _path(v):
    v = str(v or "/").strip() or "/"
    if not v.startswith("/") or v.startswith("//") or re.search(r"[\s\x00-\x1f\\]", v) or len(v) > 300:
        raise KindError(f"caminho inválido: {v[:60]} (comece com /, sem espaços e sem o endereço do site)")
    return v


def _number(label, lo, hi):
    def read(v) -> int:
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise KindError(f"{label}: informe um número") from None
        if not lo <= n <= hi:
            raise KindError(f"{label}: use de {lo} a {hi}")
        return n
    return read


def _pages(v) -> list[Any]:
    rows = [{"path": _path(x.get("path")), "text": str(x.get("text") or "").strip()[:200]} for x in v or [] if isinstance(x, dict)]
    if not rows or len(rows) > 20:
        raise KindError("informe de 1 a 20 páginas")
    return rows


HOME = [{"path": "/", "text": ""}]
# tipo → (função, {campo: (como ler, valor padrão)}); função None = roda em container
KINDS: dict[str, Any] = {
    "page": (page, {"pages": (_pages, HOME)}),
    "speed": (speed, {"path": (_path, "/"), "max_ms": (_number("tempo máximo", 10, 60000), 800)}),
    "https": (https, {"days": (_number("dias", 1, 90), 14)}),
    "links": (links, {"path": (_path, "/"), "max": (_number("quantidade de links", 1, 200), 50)}),
    "load": (load, {"path": (_path, "/"), "users": (_number("pessoas", 1, 20), 10), "seconds": (_number("segundos", 3, 30), 10), "max_ms": (_number("tempo máximo", 10, 60000), 1500), "max_errors": (_number("erros", 0, 50), 1)}),
    "browser": (None, {"pages": (_pages, HOME)}),
}
NAMES = {"page": "Páginas abrem", "speed": "Tempo de resposta", "https": "HTTPS válido", "links": "Links quebrados", "load": "Várias pessoas ao mesmo tempo", "browser": "Abrir no navegador"}


def clean_config(kind, config) -> dict[Any, Any]:
    """Só os campos do tipo, cada um conferido e com o valor padrão quando não veio."""
    if kind not in KINDS:
        raise KindError("tipo de teste desconhecido")
    given = config if isinstance(config, dict) else {}
    return {k: read(given[k] if given.get(k) not in (None, "") else default) for k, (read, default) in KINDS[kind][1].items()}


def run(kind, check: Check):
    try:
        return KINDS[kind][0](check)
    except NotApplicable as e:
        return [case(NAMES[kind], SKIPPED, 0, str(e))]
