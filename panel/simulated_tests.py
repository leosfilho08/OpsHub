"""Testes no motor simulado: nada roda de verdade. O resultado sai do comando («exit 1» falha) ou de um arquivo TESTFAIL no código."""
import tarfile
import threading
from pathlib import Path

REPORT = ('<testsuites><testsuite name="simulado"><testcase classname="loja" name="abre a página inicial" time="0.12"/><testcase classname="loja" name="soma o carrinho" time="0.034">{extra}</testcase>'
          '<testcase classname="loja" name="envia e-mail" time="0"><skipped/></testcase></testsuite></testsuites>')
BAD = '<failure message="esperado 30, veio 29">carrinho.test.js:14</failure>'


class SimulatedTestsMixin:
    def run_tests(self, image, command, mount, workdir, name="", timeout=1200, cache=""):
        base = Path(mount) / (workdir if workdir != "." else "")
        self.history.append(("run", image, command))
        if "exit 1" in command:
            return False, f"$ {command}\nsaiu com código 1"
        if (base / "TESTFAIL").exists():
            return False, "1 teste falhou"
        return True, "todos os testes passaram"

    def run_isolated(self, name, image, command, env, code=(), workdir="/src", memory="1g", timeout=900, join="", cache=""):
        files = set()
        for tar in code:
            tar.seek(0)
            with tarfile.open(fileobj=tar) as t:
                files |= set(t.getnames())
        self.shared.setdefault("isolated", []).append({"name": name, "image": image, "command": command, "env": dict(env), "files": files, "workdir": workdir, "memory": memory, "timeout": timeout, "join": join})
        self.history.append(("isolated", image, command))
        gate = self.shared.setdefault("test_stops", {}).setdefault(name, threading.Event())
        if "espera" in command:
            return (137, "interrompido", {}) if gate.wait(min(timeout, 20)) else (124, "", {})
        bad = "exit 1" in command or f"{workdir.strip('/')}/TESTFAIL" in files
        report = {"junit.xml": REPORT.format(extra=BAD if bad else "").encode()} if "junit" in command else {}
        return int(bad), "\n".join(["(simulado)", *(["saiu com código 1"] if bad else ["todos os testes passaram"]), *(env.get(k, "") for k in ("MOSTRA",) if k in env)]), report

    def old_packages(self, now):
        pass

    def test_log(self, name, lines=0):
        return "(simulado) rodando…"

    def stop_test(self, name):
        self.shared.setdefault("test_stops", {}).setdefault(name, threading.Event()).set()

    def clean_tests(self):
        self.history.append(("clean-tests",))
