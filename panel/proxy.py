"""Gera o Caddyfile do proxy gerenciado: domínio por aplicação, HTTPS automático e balanceamento entre réplicas."""
import re

DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
INTERNAL = (".localhost", ".local", ".test", ".internal", ".lan", ".home.arpa")
UPSTREAM = re.compile(r"^[A-Za-z0-9._-]+:\d{1,5}$")
HEALTH = re.compile(r"^/[A-Za-z0-9._~/%-]*$")
HEALTH_SECONDS = 2              # de quanto em quanto tempo o proxy confere cada cópia, e por quanto tempo lembra uma falha
SETTLE_SECONDS = HEALTH_SECONDS + 1     # espera entre uma cópia e a próxima, para o proxy voltar a usar a que acabou de subir


def valid_domain(d: str) -> bool:
    return bool(DOMAIN.match(d))


def is_internal(d: str) -> bool:
    return d.endswith(INTERNAL)


def render(entries, email=""):
    """entries: [{"domain","upstreams":["host:porta",...],"health_path"}]."""
    out = ["{"]
    if email:
        out.append(f"\temail {email}")
    out += ["}", "", ":80 {", '\trespond "Terabits: nenhuma aplicação neste domínio" 404', "}", ""]
    for e in entries:
        d = e["domain"]
        ups = [u for u in e["upstreams"] if UPSTREAM.match(u)]
        w = e.get("weights")
        weights = [int(x) for x in w] if w and len(w) == len(e["upstreams"]) == len(ups) and all(isinstance(x, int) and 0 <= x <= 100000 for x in w) else None
        if not valid_domain(d) or not ups or not HEALTH.match(e.get("health_path") or "/"):
            continue  # nunca escreve valor não validado no arquivo
        hp = e.get("health_path", "/")       # vazio: não se sabe o caminho (aplicativo de loja), então só o erro de conexão tira do ar
        out.append(f"{d} {{")
        if is_internal(d):
            out.append("\ttls internal")
        out += ["\tencode zstd gzip", f"\treverse_proxy {' '.join(ups)} {{", (f"\t\tlb_policy weighted_round_robin {' '.join(map(str, weights))}" if weights else "\t\tlb_policy round_robin"), *([f"\t\thealth_uri {hp}", f"\t\thealth_interval {HEALTH_SECONDS}s", "\t\thealth_timeout 3s"] if hp else []), f"\t\tfail_duration {HEALTH_SECONDS}s", "\t\tlb_try_duration 5s", "\t}", "\theader {",
                "\t\tX-Content-Type-Options nosniff", "\t\tReferrer-Policy no-referrer", "\t\t-Server"]
        if not is_internal(d):
            out.append('\t\tStrict-Transport-Security "max-age=31536000"')
        out += ["\t}", "}", ""]
    return "\n".join(out)
