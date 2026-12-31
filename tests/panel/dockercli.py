"""Um comando `docker` de mentira, no PATH. Serve para testar o motor de verdade (engine.py) sem o Docker: o painel chama um programa, passa a
senha pela entrada e lê a resposta, e o teste vê exatamente o que ele mandou.

O programa só repassa o pedido, por um soquete, para o teste, que responde pelas regras de `on`. O arquivo de `--env-file` é lido na hora,
porque o motor o apaga assim que o comando termina."""
import contextlib
import json
import os
import re
import socket
import sys
import threading
import time

PROGRAM = """#!{python} -IS
import json, os, socket, sys
args = sys.argv[1:]
line = " ".join(args)
reads = "-i" in args or "load" in args or "--password-stdin" in args or line.startswith("cp - ") or " -f - " in line
files = {{a: open(a).read() for flag, a in zip(args, args[1:]) if flag == "--env-file"}}
s = socket.socket(socket.AF_UNIX)
s.connect({path!r})
wire = s.makefile("rwb")
sent = sys.stdin.buffer.read() if reads else b""
wire.write(json.dumps({{"args": args, "env": dict(os.environ), "files": files, "size": len(sent)}}).encode() + b"\\n" + sent)
wire.flush()
head = json.loads(wire.readline())
sys.stdout.buffer.write(wire.read(head["out"]))
sys.stdout.buffer.flush()
sys.stderr.buffer.write(wire.read(head["err"]))
sys.stderr.buffer.flush()
os._exit(head["code"])
"""


class Call:
    def __init__(self, args, env, files, given):
        self.args, self.env, self.given, self.line = args, env, given, " ".join(args)
        self.vars = dict(row.split("=", 1) for text in files.values() for row in text.splitlines())

    def after(self, flag):
        """Todos os valores de uma opção que se repete (-p, -v, --network…)."""
        return [b for a, b in zip(self.args, self.args[1:]) if a == flag]

    def __repr__(self):
        return self.line


class DockerCli:
    def __init__(self, folder):
        self.calls, self.rules, self.mu = [], [], threading.Lock()
        self.listener = socket.socket(socket.AF_UNIX)
        path = str(folder / "s")
        self.listener.bind(path)
        self.listener.listen(32)
        program = folder / "docker"
        program.write_text(PROGRAM.format(python=sys.executable, path=path))
        program.chmod(0o755)
        threading.Thread(target=self._serve, daemon=True).start()

    def on(self, pattern, out="", code=0, err="", wait=0.0, times=None):
        """Responde assim a quem casar com `pattern` (expressão regular sobre a linha toda). A regra mais nova vale mais; `times`: quantas
        vezes. `out` pode ser uma função que recebe o `Call`."""
        self.rules.insert(0, {"rx": re.compile(pattern, re.S), "out": out, "code": code, "err": err, "wait": wait, "left": times})
        return self

    def _serve(self):
        while True:
            try:
                conn = self.listener.accept()[0]
            except OSError:                 # o teste acabou
                return
            threading.Thread(target=self._answer, args=(conn,), daemon=True).start()

    def _answer(self, conn):
        # quem perguntou pode desistir de esperar, e aí a resposta não tem para onde ir
        with contextlib.suppress(OSError), conn, conn.makefile("rwb") as wire:
            asked = json.loads(wire.readline())
            call = Call(asked["args"], asked["env"], asked["files"], wire.read(asked["size"]))
            with self.mu:
                self.calls.append(call)
                rule = next((r for r in self.rules if r["left"] != 0 and r["rx"].search(call.line)), {"out": "", "err": "", "code": 0, "wait": 0, "left": None})
                if rule["left"]:
                    rule["left"] -= 1
            time.sleep(rule["wait"])
            out, err = (x if isinstance(x, bytes) else x.encode() for x in (rule["out"](call) if callable(rule["out"]) else rule["out"], rule["err"]))
            wire.write(json.dumps({"out": len(out), "err": len(err), "code": rule["code"]}).encode() + b"\n" + out + err)
            wire.flush()

    def seen(self, pattern):
        return [c for c in self.calls if re.search(pattern, c.line, re.S)]

    def one(self, pattern):
        """O único pedido que casa com `pattern`."""
        found = self.seen(pattern)
        assert len(found) == 1, f"{len(found)} pedidos com {pattern!r} em {self.lines}"
        return found[0]

    @property
    def lines(self):
        return [c.line for c in self.calls]

    def never_said(self, secret):
        """Um segredo na linha de comando aparece no `ps` para qualquer usuário da máquina."""
        assert not [line for line in self.lines if secret in line]

    def close(self):
        self.listener.close()


def on_path(monkeypatch, folder):
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
