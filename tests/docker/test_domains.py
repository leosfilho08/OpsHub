"""O arquivo do proxy lido por um Caddy de verdade: vários endereços, o www que leva ao principal e a senha."""
import json
import socket
import subprocess
import time

from conftest import docker

from panel.engine import DockerEngine
from panel.offpage import page
from panel.proxy import render
from panel.visits import LOG, tally


def test_real_proxy_shows_a_page_when_the_site_is_down_and_writes_the_visits(tag, tmp_path):
    net, site, proxy = f"{tag}-rede", f"{tag}-site", f"{tag}-proxy"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    brand = {"name": "Loja {http.request.host} `x`", "logo_mode": "mark", "color": "#3F6AE0"}
    file = tmp_path / "Caddyfile"
    file.write_text(render([{"domain": "a.localhost", "upstreams": [f"{site}:8080"], "health_path": ""}, {"domain": "m.localhost", "upstreams": [f"{site}:8080"], "health_path": "/", "maintenance": page(brand, "Em manutenção", "Volta às 15h")}],
                           down=page(brand, "Voltamos já", "Tente daqui a pouco"), log=LOG))
    docker("network", "create", net)
    docker("run", "-d", "--name", site, "--network", net, "busybox:1.36", "sh", "-c", "mkdir /w; echo ola > /w/index.html; httpd -f -p 8080 -h /w")
    docker("run", "-d", "--name", proxy, "--network", net, "-p", f"127.0.0.1:{port}:443", "-v", f"{file}:/etc/caddy/Caddyfile:ro", "caddy:2-alpine")

    def ask(host, path="/"):
        r = subprocess.run(["curl", "-sk", "--noproxy", "*", "-m", "8", "--resolve", f"{host}:{port}:127.0.0.1", "-w", "|%{http_code}", f"https://{host}:{port}{path}"], capture_output=True, text=True)
        return r.stdout.rsplit("|", 1)
    for _ in range(40):
        if ask("a.localhost")[1] == "200":
            break
        time.sleep(0.5)
    assert ask("a.localhost", "/index.html?senha=segredo123") == ["ola\n", "200"], docker("logs", proxy)
    assert ask("a.localhost", "/nao-existe")[1] == "404"              # o erro da própria aplicação não é trocado
    body, code = ask("m.localhost")
    assert code == "503" and "Volta às 15h" in body and "Loja &#123;http.request.host&#125; &#96;x&#96;" in body
    docker("rm", "-f", site)
    body, code = ask("a.localhost", "/x")
    assert code == "503" and "Voltamos já" in body and "color-scheme:light dark" in body
    text = docker("exec", proxy, "cat", LOG)
    assert "segredo123" not in text and "remote_ip" not in text and "User-Agent" not in text
    came = [json.loads(x)["request"]["client_ip"] for x in text.splitlines()]
    assert came and all(ip.endswith((".0", "::")) for ip in came)            # o fim do endereço já não é escrito
    hours, pages, nets = tally(text.splitlines())
    assert sum(v[2] for (h, _), v in hours.items() if h == "a.localhost") >= 1 and {p for h, _, p in pages if h == "a.localhost"} >= {"/index.html", "/nao-existe", "/x"}


def test_real_proxy_opens_redirects_and_asks_the_password(tag, tmp_path):
    net, site, proxy = f"{tag}-rede", f"{tag}-site", f"{tag}-proxy"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    secret = "senha com espaço $HOME 1"
    made = DockerEngine().hash_password(secret)
    ups = {"upstreams": [f"{site}:8080"], "health_path": ""}
    file = tmp_path / "Caddyfile"
    file.write_text(render([{"domain": "a.localhost", **ups}, {"domain": "b.localhost", **ups}, {"domain": "www.a.localhost", "leads_to": "a.localhost"},
                            {"domain": "teste.localhost", "auth": ("visita", made), **ups}, {"domain": "quebrada.localhost", "auth": ("visita", ""), **ups}]))
    docker("network", "create", net)
    docker("run", "-d", "--name", site, "--network", net, "busybox:1.36", "sh", "-c", "mkdir /w; echo ola > /w/index.html; httpd -f -p 8080 -h /w")
    docker("run", "-d", "--name", proxy, "--network", net, "-p", f"127.0.0.1:{port}:443", "-v", f"{file}:/etc/caddy/Caddyfile:ro", "caddy:2-alpine")

    def ask(host, *more):
        r = subprocess.run(["curl", "-sk", "--noproxy", "*", "-m", "5", "--resolve", f"{host}:{port}:127.0.0.1", "-w", "|%{http_code}|%{redirect_url}", *more, f"https://{host}:{port}/index.html?x=1"], capture_output=True, text=True)
        body, code, to = r.stdout.rsplit("|", 2)
        return body.strip(), code, to
    for _ in range(40):
        if ask("a.localhost")[1] == "200":
            break
        time.sleep(0.5)
    assert ask("a.localhost")[:2] == ("ola", "200") == ask("b.localhost")[:2], docker("logs", proxy)
    assert ask("www.a.localhost")[1:] == ("301", "https://a.localhost/index.html?x=1")
    assert ask("teste.localhost")[:2] == ("", "401") and ask("teste.localhost", "-u", "visita:outra")[1] == "401"
    assert ask("teste.localhost", "-u", f"visita:{secret}")[:2] == ("ola", "200")
    assert ask("quebrada.localhost")[1] == "503"
