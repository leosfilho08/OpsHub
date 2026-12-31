"""Um Redis de mentira, com só os comandos que a fila distribuída usa. Fala o protocolo de verdade, pela rede, para o cliente ser o mesmo de sempre."""
import contextlib
import fnmatch
import socketserver
import threading
import time


class MiniRedis(socketserver.ThreadingTCPServer):
    daemon_threads = allow_reuse_address = True

    def __init__(self, password=""):
        super().__init__(("127.0.0.1", 0), Client)
        self.password, self.data, self.until, self.mu, self.log, self.socks = password, {}, {}, threading.Condition(), [], set()
        self.refuse = set()             # comandos que respondem com erro
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def url(self, user=""):
        login = f"{user}:{self.password}@" if self.password else ""
        return f"redis://{login}127.0.0.1:{self.server_address[1]}/2"

    def fall(self):
        """Cai de uma vez, com quem estava ligado."""
        self.shutdown()
        self.server_close()
        for s in list(self.socks):
            with contextlib.suppress(OSError):
                s.shutdown(2)

    def handle_error(self, request, client_address):
        pass                            # o outro lado fechou a conexão

    def keys(self):
        with self.mu:
            for k in [k for k, t in self.until.items() if t < time.monotonic()]:
                self.data.pop(k, None)
                self.until.pop(k)
            return list(self.data)

    def run(self, name, a):
        self.keys()
        if name in ("PING", "SELECT"):
            return True
        if name == "SET":
            self.data[a[0]] = a[1]
            if a[2:3] == [b"EX"]:
                self.until[a[0]] = time.monotonic() + int(a[3])
            return True
        if name == "GET":
            return self.data.get(a[0])
        if name == "EXISTS":
            return int(a[0] in self.data)
        if name == "DEL":
            return sum(self.data.pop(k, None) is not None for k in a)
        if name == "EXPIRE":
            self.until[a[0]] = time.monotonic() + int(a[1])
            return 1
        if name == "RPUSH":
            self.until.pop(a[0], None)
            self.data.setdefault(a[0], []).append(a[1])
            return len(self.data[a[0]])
        if name == "LLEN":
            return len(self.data.get(a[0], []))
        if name == "LREM":
            line = self.data.get(a[0], [])
            if a[2] not in line:
                return 0
            line.remove(a[2])
            self._tidy(a[0])
            return 1
        if name == "SCAN":              # uma volta inteira em duas partes: quem lê precisa seguir o cursor
            found = [k for k in self.data if fnmatch.fnmatch(k.decode(), a[2].decode())]
            return [b"7", found[:1]] if a[0] == b"0" else [b"0", found[1:]]
        raise ValueError(name)

    def _tidy(self, key):
        if not self.data[key]:
            del self.data[key]

    def pop(self, key, seconds):
        end = time.monotonic() + seconds
        with self.mu:
            while not self.data.get(key):
                if not self.mu.wait(end - time.monotonic()) and time.monotonic() >= end:
                    return None
            item = self.data[key].pop(0)
            self._tidy(key)
            return [key, item]


class Client(socketserver.StreamRequestHandler):
    def setup(self):
        super().setup()
        self.server.socks.add(self.connection)

    def finish(self):
        self.server.socks.discard(self.connection)
        with contextlib.suppress(OSError):
            super().finish()

    def handle(self):
        known = not self.server.password
        while line := self.rfile.readline():
            args = []
            for _ in range(int(line[1:])):
                size = int(self.rfile.readline()[1:])
                args.append(self.rfile.read(size + 2)[:-2])
            name, rest = args[0].decode(), args[1:]
            with self.server.mu:
                self.server.log.append(args)
            if name == "AUTH":
                known = rest[-1].decode() == self.server.password
                self.wfile.write(b"+OK\r\n" if known else b"-WRONGPASS senha errada\r\n")
            elif not known or name in self.server.refuse:
                self.wfile.write(b"-NOAUTH recusado\r\n")
            elif name == "BLPOP":
                self.wfile.write(encode(self.server.pop(rest[0], int(rest[1]))))
            else:
                with self.server.mu:
                    answer = encode(self.server.run(name, rest))
                    self.server.mu.notify_all()
                self.wfile.write(answer)


def encode(x):
    if x is True:
        return b"+OK\r\n"
    if x is None:
        return b"$-1\r\n"
    if isinstance(x, int):
        return b":%d\r\n" % x
    if isinstance(x, list):
        return b"*%d\r\n" % len(x) + b"".join(map(encode, x))
    return b"$%d\r\n%s\r\n" % (len(x), x)
