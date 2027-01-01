"""Gera o Caddyfile do proxy gerenciado: domínio por aplicação, HTTPS automático e balanceamento entre réplicas."""
import re

DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
INTERNAL = (".localhost", ".local", ".test", ".internal", ".lan", ".home.arpa")
UPSTREAM = re.compile(r"^[A-Za-z0-9._-]+:\d{1,5}$")
HEALTH = re.compile(r"^/[A-Za-z0-9._~/%-]*$")
ACCESS_USER = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
ACCESS_HASH = re.compile(r"^\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}$")
HEALTH_SECONDS = 2              # de quanto em quanto tempo o proxy confere cada cópia, e por quanto tempo lembra uma falha
SETTLE_SECONDS = HEALTH_SECONDS + 1     # espera entre uma cópia e a próxima, para o proxy voltar a usar a que acabou de subir


TUNNEL_PORT = 8080       # só dentro da rede do Docker: é por ela que o túnel (tunnel.py) entrega os acessos


def valid_domain(d: str) -> bool:
    return bool(DOMAIN.match(d))


def is_internal(d: str) -> bool:
    return d.endswith(INTERNAL)


# o que o registro de acessos guarda: nem quem acessou, nem os cabeçalhos, nem o que vem depois do "?". Do endereço fica só o começo, o
# suficiente para saber o país (geoip.py): 200.147.3.41 vira 200.147.3.0
LOGS = """(opsteira_log) {
	log {
		output file %s {
			roll_size 24MiB
			roll_keep 1
		}
		format filter {
			wrap json
			fields {
				request>headers delete
				request>remote_ip delete
				request>remote_port delete
				request>client_ip ip_mask 24 48
				request>tls delete
				request>uri regexp "\\?.*" ""
				resp_headers delete
				user_id delete
			}
		}
	}
}
"""


def _html(status, body, tab) -> list[str]:
    """Uma página pronta como resposta. O corpo vai entre crases, e offpage.py garante que não há nenhuma dentro dele."""
    return [f"{tab}header Content-Type \"text/html; charset=utf-8\"", f"{tab}header Cache-Control no-store", f"{tab}header Retry-After 60", f"{tab}header -Server", f"{tab}respond `{body}` {status}"]


def render(entries, email="", down="", log="") -> str:
    """entries: [{"domain","upstreams":["host:porta",...],"health_path","auth":(usuário, resumo da senha)}] ou [{"domain","leads_to"}].
    `down`: página para quando a aplicação não responde. `log`: arquivo dos acessos. Com "maintenance" (uma página), o site não é chamado.
    Com "tunnel", o acesso chega por dentro, já com o HTTPS resolvido pela Cloudflare."""
    tunnel = any(e.get("tunnel") for e in entries)
    out = ["{"]
    if email:
        out.append(f"\temail {email}")
    if tunnel:      # sem isso, a aplicação acharia que o visitante veio por HTTP
        out += [f"\tservers :{TUNNEL_PORT} {{", "\t\ttrusted_proxies static private_ranges", "\t\ttrusted_proxies_strict", "\t\tclient_ip_headers Cf-Connecting-Ip X-Forwarded-For", "\t}"]
    out += ["}", ""]
    if log:
        out += [LOGS % log]
    if down:
        out += ["(opsteira_down) {", "\thandle_errors {", "\t\t@down expression `{err.status_code} in [502, 503, 504]`", "\t\thandle @down {", *_html(503, down, "\t\t\t"), "\t\t}", "\t}", "}", ""]
    out += [":80 {", '\trespond "Opsteira: nenhuma aplicação neste domínio" 404', "}", ""]
    if tunnel:
        out += [f":{TUNNEL_PORT} {{", '\trespond "Opsteira: nenhuma aplicação neste domínio" 404', "}", ""]
    for e in entries:
        d = e["domain"]
        site = f"http://{d}:{TUNNEL_PORT}" if e.get("tunnel") else d
        if e.get("leads_to"):
            if valid_domain(d) and valid_domain(e["leads_to"]):
                out += [f"{site} {{", *(["\ttls internal"] if is_internal(d) else []), f"\tredir https://{e['leads_to']}{{uri}} permanent", "}", ""]
            continue
        ups = [u for u in e["upstreams"] if UPSTREAM.match(u)]
        w = e.get("weights")
        weights = [int(x) for x in w] if w and len(w) == len(e["upstreams"]) == len(ups) and all(isinstance(x, int) and 0 <= x <= 100000 for x in w) else None
        if not valid_domain(d) or not ups or not HEALTH.match(e.get("health_path") or "/"):
            continue  # nunca escreve valor não validado no arquivo
        hp = e.get("health_path", "/")       # vazio: não se sabe o caminho (aplicativo de loja), então só o erro de conexão tira do ar
        out.append(f"{site} {{")
        if is_internal(d):
            out.append("\ttls internal")
        if log:
            out.append("\timport opsteira_log")
        if e.get("maintenance") and "`" not in e["maintenance"]:
            out += [*_html(503, e["maintenance"], "\t"), "}", ""]
            continue
        if down:
            out.append("\timport opsteira_down")
        if e.get("auth"):
            user, made = e["auth"]
            if not ACCESS_USER.match(user) or not ACCESS_HASH.match(made):
                out += ["\trespond \"Opsteira: a senha deste endereço precisa ser criada de novo\" 503", "}", ""]
                continue            # sem a senha certa, melhor fechado que aberto
            out += ["\tbasic_auth {", f"\t\t{user} {made}", "\t}"]
        out += ["\tencode zstd gzip", f"\treverse_proxy {' '.join(ups)} {{", (f"\t\tlb_policy weighted_round_robin {' '.join(map(str, weights))}" if weights else "\t\tlb_policy round_robin"), *([f"\t\thealth_uri {hp}", f"\t\thealth_interval {HEALTH_SECONDS}s", "\t\thealth_timeout 3s"] if hp else []), f"\t\tfail_duration {HEALTH_SECONDS}s", "\t\tlb_try_duration 5s", "\t}", "\theader {",
                "\t\tX-Content-Type-Options nosniff", "\t\tReferrer-Policy no-referrer", "\t\t-Server"]
        if not is_internal(d):
            out.append('\t\tStrict-Transport-Security "max-age=31536000"')
        out += ["\t}", "}", ""]
    return "\n".join(out)
