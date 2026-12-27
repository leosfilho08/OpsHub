"""O arquivo do proxy lido por um Caddy de verdade: vários endereços, o www que leva ao principal e a senha."""
import socket
import subprocess
import time

from conftest import docker

from panel.engine import DockerEngine
from panel.proxy import render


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
