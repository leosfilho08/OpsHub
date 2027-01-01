"""O painel, o Grafana e as aplicações no IP desta máquina, por HTTPS, para abrir de outro aparelho da rede.

O endereço 127.0.0.1 continua como sempre foi: o proxy, o túnel e a linha de comando usam ele. Aqui abre-se outra porta, de mesmo número, no IP
da máquina, e só com HTTPS. O Prometheus, o Alertmanager e os bancos ficam de fora. Sem domínio não existe certificado reconhecido
por todos: este painel tem uma autoridade só dele, limitada a endereços de rede local, e a pessoa confia nela uma vez em cada aparelho."""
import asyncio
import contextlib
import datetime
import ipaddress
import os
import socket
import ssl
import struct
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .area import Area
from .notifyconfig import local_address

CHECK_SECONDS = 15                  # o IP muda quando o roteador entrega outro
CA_DAYS, CERT_DAYS, RENEW_DAYS = 3650, 390, 30          # o iPhone recusa certificado de servidor que dure mais de 825 dias
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8")]
CONNECTIONS = 1000                  # ao mesmo tempo, somando todas as portas
HELLO_SECONDS = 10
SEEN_SECONDS = 5
WHY_PUBLIC = "o endereço desta máquina ({}) é da internet, e não de uma rede local. Use um domínio, em Rede, Domínios"
WHY_NONE = "esta máquina não está em nenhuma rede"
WHY_BIND = "o painel já escuta em {} por PANEL_BIND. Tire essa linha da configuração para usar o HTTPS no IP da máquina"


def machine_ip():
    """O IP da placa por onde esta máquina sai para a rede. Nada é enviado: o sistema só escolhe o caminho."""
    if os.environ.get("PANEL_LAN_IP"):
        return os.environ["PANEL_LAN_IP"]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            return ""
    return "" if ip.startswith("127.") or ip == "0.0.0.0" else ip      # nosec B104: só compara


def machine_ips() -> list[Any]:
    """Os IPs das placas de rede desta máquina, sem as que o Docker cria."""
    if os.environ.get("PANEL_LAN_IP"):
        return [os.environ["PANEL_LAN_IP"]]
    out = []
    with contextlib.suppress(OSError, ImportError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        import fcntl
        for _, name in socket.if_nameindex():
            if name == "lo" or name.startswith(("docker", "br-", "veth")):
                continue
            with contextlib.suppress(OSError):          # placa sem endereço
                out.append(socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))[20:24]))      # SIOCGIFADDR
    return list(dict.fromkeys(out))


def is_private(ip) -> bool:
    try:
        return any(ipaddress.ip_address(ip) in n for n in PRIVATE)
    except ValueError:
        return False


# ───────────────────────── certificado
def _write(path, data) -> None:
    tmp = path.with_suffix(".novo")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    tmp.replace(path)


def _key_bytes(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _builder(subject, issuer, public, days):
    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=days)))


def _usage(**on):
    names = ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment", "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only")
    return x509.KeyUsage(**{n: on.get(n, False) for n in names})


def _authority(folder, host) -> tuple[Any, Any]:
    """A autoridade deste painel. Se a chave dela vazar, ainda assim só serve para endereços de rede local, e nunca para um site da internet."""
    cert_file, key_file = folder / "autoridade.crt", folder / "autoridade.key"
    with contextlib.suppress(OSError, ValueError):
        cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
        if _days_left(cert) > CERT_DAYS:
            return cert, serialization.load_pem_private_key(key_file.read_bytes(), None)
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Opsteira em {host}"[:64])])
    allowed = [x509.IPAddress(n) for n in PRIVATE] + [x509.DNSName(n) for n in dict.fromkeys(("localhost", "local", host))]
    cert = (_builder(name, name, key.public_key(), CA_DAYS).add_extension(x509.BasicConstraints(True, 0), True).add_extension(_usage(key_cert_sign=True, crl_sign=True), True)
            .add_extension(x509.NameConstraints(allowed, None), True).add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False).sign(key, hashes.SHA256()))
    _write(key_file, _key_bytes(key))
    _write(cert_file, cert.public_bytes(serialization.Encoding.PEM))
    return cert, key


def _days_left(cert):
    end = getattr(cert, "not_valid_after_utc", None)            # o Ubuntu 22.04 e o 24.04 trazem uma biblioteca que ainda não tem este nome
    return ((end or cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)) - datetime.datetime.now(datetime.timezone.utc)).days


def ensure_cert(folder, ip) -> tuple[Any, Any, bool]:
    """→ (certificado, chave, foi trocado). Serve para o IP de agora; troca quando o IP muda ou a validade chega perto do fim."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    host = "".join(c for c in socket.gethostname().split(".")[0].lower() if c.isascii() and (c.isalnum() or c == "-")).strip("-")[:40] or "opsteira"
    ca, ca_key = _authority(folder, host)
    cert_file, key_file = folder / "painel.crt", folder / "painel.key"
    with contextlib.suppress(OSError, ValueError, x509.ExtensionNotFound):
        cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
        ips = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)
        signer = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value.key_identifier
        if ipaddress.ip_address(ip) in ips and signer == x509.SubjectKeyIdentifier.from_public_key(ca.public_key()).digest and _days_left(cert) > RENEW_DAYS and key_file.exists():
            return cert_file, key_file, False
    key, names = ec.generate_private_key(ec.SECP256R1()), dict.fromkeys(("localhost", host, host + ".local"))
    san = [x509.IPAddress(ipaddress.ip_address(i)) for i in dict.fromkeys((ip, "127.0.0.1"))] + [x509.DNSName(n) for n in names]
    cert = (_builder(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Opsteira")]), ca.subject, key.public_key(), CERT_DAYS)
            .add_extension(x509.BasicConstraints(False, None), True).add_extension(x509.SubjectAlternativeName(san), False).add_extension(_usage(digital_signature=True), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False).sign(ca_key, hashes.SHA256()))
    _write(key_file, _key_bytes(key))
    _write(cert_file, cert.public_bytes(serialization.Encoding.PEM))
    return cert_file, key_file, True


def fingerprint(folder) -> str:
    """A impressão digital da autoridade, para conferir que o arquivo baixado em outro aparelho é o deste painel."""
    try:
        raw = x509.load_pem_x509_certificate((folder / "autoridade.crt").read_bytes()).fingerprint(hashes.SHA256()).hex().upper()
    except (OSError, ValueError):
        return ""
    return ":".join(raw[i:i + 2] for i in range(0, len(raw), 2))


# ───────────────────────── as portas
class Front:
    """Escuta no IP da máquina, em um laço só para todas as portas, e entrega cada conexão a quem atende em 127.0.0.1.

    O primeiro byte diz se a conversa é cifrada. O painel e o Grafana têm senha e só atendem cifrados: quem chega por http:// é mandado para o
    https://. Uma aplicação atende dos dois jeitos, porque um celular ou outro programa pode não aceitar um certificado que não conhece."""

    def __init__(self, server=None) -> None:
        self.server, self.doors, self.busy = server, {}, 0
        self.serving: set[asyncio.Task[None]] = set()       # o asyncio não guarda a tarefa: sem isto, a limpeza de memória apagava uma conexão no meio
        self.ssl: Any = None
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True, name="rede-local-portas")
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        for t in asyncio.all_tasks(self.loop):
            t.cancel()
        self.loop.run_until_complete(asyncio.sleep(0.05))
        self.loop.close()

    def certificate(self, cert, key) -> None:
        """Vale para as conexões novas."""
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        self.ssl = ctx

    def open(self, at, ports, plain=False) -> None:
        """`ports` são as portas de 127.0.0.1, uma por réplica; None entrega ao próprio painel."""
        sock = socket.create_server(at, backlog=256)
        sock.setblocking(False)
        self.doors[at] = {"socket": sock, "ports": ports, "plain": plain, "next": 0}
        self.loop.call_soon_threadsafe(self.loop.add_reader, sock, self._accept, at)

    def close(self, at) -> None:
        sock, done = self.doors.pop(at)["socket"], threading.Event()

        def drop() -> None:
            self.loop.remove_reader(sock)
            sock.close()
            done.set()
        self.loop.call_soon_threadsafe(drop)
        done.wait(5)

    def stop(self) -> None:
        for at in list(self.doors):
            self.close(at)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)

    def _accept(self, at):
        door = self.doors.get(at)
        try:
            conn, _ = door["socket"].accept() if door else (None, None)
        except OSError:
            return
        if not conn:
            return
        if self.busy >= CONNECTIONS:
            return conn.close()
        conn.setblocking(False)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.busy += 1
        task = self.loop.create_task(self._serve(conn, at, door))
        self.serving.add(task)
        task.add_done_callback(self.serving.discard)

    async def _serve(self, conn, at, door) -> None:
        given = False
        try:
            secure = await asyncio.wait_for(self._first(conn), HELLO_SECONDS) == b"\x16"
            if not secure and not door["plain"]:
                await asyncio.wait_for(self._redirect(conn, at), HELLO_SECONDS)
            elif door["ports"] is None:
                given = True
                asyncio.run_coroutine_threadsafe(self._to_panel(conn), self.server.loop)
            else:
                given = True
                await self._relay(conn, door, self.ssl if secure else None)
        except (OSError, asyncio.TimeoutError, RuntimeError):
            pass
        finally:
            self.busy -= 1
            if not given:
                conn.close()

    async def _first(self, conn):
        """O primeiro byte, sem tirá-lo da conexão."""
        ready = self.loop.create_future()
        self.loop.add_reader(conn, lambda: ready.done() or ready.set_result(None))
        try:
            await ready
        finally:
            self.loop.remove_reader(conn)
        return conn.recv(1, socket.MSG_PEEK)

    async def _redirect(self, conn, at) -> None:
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 16384:
            part = await self.loop.sock_recv(conn, 4096)
            if not part:
                return
            head += part
        words = head.split(b"\r\n", 1)[0].decode("latin-1").split()
        path = words[1] if len(words) == 3 and words[1].startswith("/") else "/"
        await self.loop.sock_sendall(conn, f"HTTP/1.1 308 Permanent Redirect\r\nLocation: https://{at[0]}:{at[1]}{path}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1"))

    async def _to_panel(self, conn) -> None:
        """Roda no laço do painel, que passa a cuidar da conexão como se ela tivesse chegado nele. O IP de quem acessa continua o verdadeiro."""
        u = self.server.uvicorn
        with contextlib.suppress(OSError):
            await asyncio.get_running_loop().connect_accepted_socket(
                lambda: u.config.http_protocol_class(config=u.config, server_state=u.server_state, app_state=u.lifespan.state), conn, ssl=self.ssl, ssl_handshake_timeout=HELLO_SECONDS)

    async def _relay(self, conn, door, ctx) -> None:
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await self.loop.connect_accepted_socket(lambda: protocol, conn, ssl=ctx, **({"ssl_handshake_timeout": HELLO_SECONDS} if ctx else {}))
        writer, out = asyncio.StreamWriter(transport, protocol, reader, self.loop), None
        try:
            back, out = await self._target(door)
            await asyncio.gather(self._pipe(reader, out), self._pipe(back, writer))
        finally:
            for w in (writer, out):
                if w:
                    w.close()

    @staticmethod
    async def _target(door):
        """A próxima réplica que aceitar a conexão."""
        ports = door["ports"]
        door["next"] += 1
        for i in range(len(ports)):
            with contextlib.suppress(OSError, asyncio.TimeoutError):
                return await asyncio.wait_for(asyncio.open_connection("127.0.0.1", ports[(door["next"] + i) % len(ports)]), 5)
        raise OSError("ninguém atende")

    @staticmethod
    async def _pipe(reader, writer) -> None:
        with contextlib.suppress(OSError, ssl.SSLError):
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        with contextlib.suppress(OSError, RuntimeError):
            writer.close()          # um lado terminou: o outro também


class LanMixin(Area):
    lan_front: Any = None                # só no processo das telas
    _lan_error, _lan_seen = "", (0.0, "")
    _lan_lock: Any = None                # criado em lan_start

    def lan_on(self) -> bool:
        return (self.db.setting("lan") or os.environ.get("PANEL_LAN", "0")) == "1"

    @property
    def lan_dir(self):
        return self.cfg.data_dir / "tls"

    def lan_ip(self):
        """O IP escolhido, enquanto a máquina o tiver, ou o da placa que sai para a rede."""
        chosen = self.db.setting("lan_ip") or ""
        return chosen if chosen and chosen in machine_ips() else machine_ip()

    def lan_refusal(self, ip):
        if self.cfg.bind not in ("127.0.0.1", "localhost"):
            return WHY_BIND.format(self.cfg.bind)
        return WHY_NONE if not ip else "" if is_private(ip) else WHY_PUBLIC.format(ip)

    def lan_now(self):
        """O IP em que o painel e as aplicações estão abertos, ou vazio. A lista de aplicações pergunta uma vez por linha."""
        at, ip = self._lan_seen
        if time.monotonic() - at > SEEN_SECONDS:
            ip = self.lan_ip() if self.lan_on() else ""
            ip = "" if self.lan_refusal(ip) else ip
            self._lan_seen = (time.monotonic(), ip)
        return ip

    def lan_view(self) -> dict[str, Any]:
        on, ip = self.lan_on(), self.lan_ip()
        why = self.lan_refusal(ip) or (self._lan_error if on else "")
        ok, port = on and not why, self._grafana_port()
        return {"on": on, "ip": ip, "ips": [i for i in machine_ips() if is_private(i)], "chosen": self.db.setting("lan_ip") or "", "why": why, "apps": self.lan_apps_on(),
                "url": f"https://{ip}:{self.cfg.port}" if ok else "", "grafana": f"https://{ip}:{port}" if ok and port else "", "fingerprint": fingerprint(self.lan_dir) if ok else ""}

    def lan_save(self, actor, d) -> dict[str, Any]:
        """Só muda o que vier: `on`, `apps` (as aplicações sem escolha própria) e `ip` (vazio é automático)."""
        self.require(actor, "admin")
        ip = str(d.get("ip") or "")
        if ip and (ip not in machine_ips() or not is_private(ip)):
            raise self.Error("escolha um dos endereços de rede local desta máquina")
        why = self.lan_refusal(ip or self.lan_ip())
        if d.get("on") and why:
            raise self.Error("não deu para abrir na rede local: " + why, 409)
        said = []
        for key, name, text in (("on", "lan", ("fechado", "aberto")), ("apps", "lan_apps", ("aplicações só nesta máquina", "aplicações na rede"))):
            if key in d:
                self.db.set_setting(name, "1" if d[key] else "0")
                said.append(text[bool(d[key])])
        if "ip" in d:
            self.db.set_setting("lan_ip", ip)
            said.append("IP " + (ip or "automático"))
        self.db.audit(actor["username"], "rede.local", "", ", ".join(said))
        self._lan_seen = (0.0, "")
        self.lan_sync()
        return self.lan_view()

    def _grafana_port(self):
        """0 quando o Grafana não está nesta máquina."""
        url = self.db.setting("grafana_url") or ""
        u = urlsplit(url)
        return (u.port or 80) if u.scheme == "http" and local_address(url) else 0

    # ------------------------------------------------------------------ aplicações
    def lan_apps_on(self) -> bool:
        return self.db.setting("lan_apps") != "0"

    def app_lan(self, a) -> tuple[bool, str]:
        """(aberta na rede, motivo de não estar). `lan` vazio segue a escolha geral. Bancos nunca passam por aqui."""
        if a["access_user"]:
            return False, "ela pede senha no domínio, e pela porta entraria sem senha"
        if not (a["lan"] == "1" if a["lan"] else self.lan_apps_on()):
            return False, ""
        return True, ""

    def app_lan_save(self, actor, app_id, choice) -> dict[str, Any]:
        self.require(actor, "admin")
        if choice not in ("", "1", "0"):
            raise self.Error("escolha inválida")
        a = self.p.apps.get_app(app_id)
        if choice == "1" and a["access_user"]:
            raise self.Error("não deu para abrir na rede local: " + self.app_lan(a)[1], 409)
        self.db.x("UPDATE apps SET lan=? WHERE id=?", (choice, app_id))
        self.db.audit(actor["username"], "app.rede_local", a["name"], {"": "segue a escolha geral", "1": "na rede", "0": "só nesta máquina"}[choice])
        self.lan_sync()
        return self.app_lan_view(self.p.apps.get_app(app_id))

    def app_lan_view(self, a) -> dict[str, Any]:
        ip, (opened, why) = self.lan_now(), self.app_lan(a)
        return {"choice": a["lan"] or "", "default": self.lan_apps_on(), "panel": bool(ip), "on": bool(ip and opened), "why": why}

    def app_address(self, a, host="127.0.0.1") -> str:
        """Onde abrir a aplicação sem domínio: no IP da máquina, quando ela está na rede, ou só aqui."""
        ip = self.lan_now() if host == "127.0.0.1" and a["kind"] in ("web", "compose") else ""
        return f"https://{ip}:{a['host_port']}" if ip and self.app_lan(a)[0] else f"http://{host}:{a['host_port']}"

    def _lan_app_ports(self) -> dict[Any, Any]:
        """{porta: portas de 127.0.0.1}: a da primeira réplica é o endereço, e as outras réplicas desta máquina dividem as conexões."""
        out, ports = {}, {}
        for r in self.db.q("SELECT app_id, idx, server_id, host_port FROM replicas ORDER BY app_id, idx"):
            ports.setdefault(r["app_id"], []).append(r)
        for a in self.db.q("SELECT id, kind, host_port, lan, access_user FROM apps WHERE current_deployment_id IS NOT NULL AND stopped_at IS NULL AND kind IN ('web','compose')"):
            mine = ports.get(a["id"], [])
            if self.app_lan(a)[0] and not (mine and mine[0]["server_id"]):
                out[a["host_port"]] = list(dict.fromkeys([a["host_port"], *(r["host_port"] for r in mine if not r["server_id"])]))
        return out

    # ------------------------------------------------------------------ só no processo das telas
    def lan_start(self, server) -> None:
        self._lan_lock, self.lan_front = threading.Lock(), Front(server)

        def watch():
            while True:
                try:
                    self.lan_sync()
                except Exception as e:  # noqa: BLE001 - a rede local nunca derruba o painel
                    self._lan_error = str(e)[:200]
                if self.p.stop_flag.wait(CHECK_SECONDS):
                    return self.lan_front.stop()
        threading.Thread(target=watch, daemon=True, name="rede-local").start()

    def lan_sync(self) -> None:
        """Deixa as portas abertas iguais ao que está escolhido, com o IP de agora."""
        front = self.lan_front
        if not front:
            return              # outro processo mudou a escolha: o das telas percebe na próxima volta
        with self._lan_lock:
            ip = self.lan_ip()
            on = self.lan_on() and not self.lan_refusal(ip)
            want = {}
            if on:
                want = {(ip, port): (ports, True) for port, ports in self._lan_app_ports().items()}
                if self._grafana_port():
                    want[(ip, self._grafana_port())] = ([self._grafana_port()], False)
                want[(ip, self.cfg.port)] = (None, False)
            for at in [at for at, door in front.doors.items() if want.get(at) != (door["ports"], door["plain"])]:
                front.close(at)
            if on:
                cert, key, new = ensure_cert(self.lan_dir, ip)
                if new or not front.ssl:
                    front.certificate(cert, key)
            self._lan_error = ""
            for at, (ports, plain) in want.items():
                if at in front.doors:
                    continue
                try:
                    front.open(at, ports, plain)
                except OSError as e:
                    if ports is None:
                        self._lan_error = f"a porta {at[1]} não abriu em {at[0]} ({e.strerror or e})"
            self._lan_links(f"https://{ip}:{self.cfg.port}" if on and not self._lan_error else "")

    def _lan_links(self, url) -> None:
        """Os links dos avisos acompanham, a não ser que alguém tenha escolhido um endereço."""
        now, ours = self.db.setting("public_url") or "", self.db.setting("lan_url") or ""
        if url and url != now and (local_address(now) or now == ours):
            self.db.set_setting("public_url", url)
        elif not url and ours and now == ours and not self.lan_on():
            self.db.set_setting("public_url", f"http://127.0.0.1:{self.cfg.port}")
        if url and url != ours:
            self.db.set_setting("lan_url", url)
