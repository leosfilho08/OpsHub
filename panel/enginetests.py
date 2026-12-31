"""Parte do motor que roda testes: container descartável, com limites, sem privilégios e numa rede separada das aplicações.

São dois jeitos. `run_tests` trabalha na pasta do código da publicação, porque uma etapa pode criar arquivos que o build usa. `run_isolated`
recebe uma cópia do código e nunca enxerga a pasta do painel: é o que roda os testes cadastrados na aba Testes."""
import contextlib
import io
import os
import subprocess
import tarfile
from datetime import datetime
from typing import Any

from . import pkgcache
from .engine_env import env_file
from .part import Part

TESTS_NET = "tb-testes"
TEST_LABEL = "opshub.test"
REPORT_DIR = "/tb-report"
TIMED_OUT = 124
APP_HOST = "aplicacao"          # «app» não serve: é um domínio .app, e os navegadores só o abrem por https
LOG_LINES, REPORT_BYTES, FILE_BYTES, REPORT_FILES = 3000, 24 << 20, 5 << 20, 200
# O bastante para o root do container instalar pacotes e gravar arquivos; nada disso dá poder sobre o computador
CAPS = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "NET_BIND_SERVICE", "SETGID", "SETUID")

# Roda o comando ($1) e junta os relatórios JUnit que as ferramentas gravam em lugares conhecidos (Maven, Gradle, jest-junit…).
# O Docker grava /etc/hostname ao ligar o container: o que é mais novo que ele foi o teste que criou, e não veio do repositório
WRAPPER = f"""mkdir -p {REPORT_DIR}
sh -c "$1"; code=$?
find . -name node_modules -prune -o -type f \\( -name 'junit*.xml' -o -name 'TEST-*.xml' -o -path '*/test-results/*.xml' \\) -newer /etc/hostname -print 2>/dev/null \
| head -n {REPORT_FILES} | while IFS= read -r f; do cp "$f" "{REPORT_DIR}/$(printf %s "$f" | tr -c 'A-Za-z0-9.\\n' _)" 2>/dev/null; done
exit $code"""


def host_memory():
    """Memória do computador, em bytes (0 se o sistema não disser)."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 0


def read_report(data) -> dict[Any, Any]:
    """{arquivo: conteúdo} dos XML que o teste deixou. O tar vem de um container de terceiros: só arquivo comum, pequeno e em número limitado."""
    out = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar:
                if len(out) >= REPORT_FILES:
                    break
                if m.isfile() and m.name.lower().endswith(".xml") and m.size <= FILE_BYTES:
                    out[m.name.partition("/")[2]] = tar.extractfile(m).read()      # type: ignore[union-attr]
    except (tarfile.TarError, OSError, EOFError):
        pass
    return out


class TestRunsMixin(Part):
    @staticmethod
    def _confined() -> list[Any]:
        return ["--security-opt", "no-new-privileges", "--cap-drop", "ALL", *(x for c in CAPS for x in ("--cap-add", c))]

    def _tests_network(self):
        """Rede só dos testes: chega à internet para baixar dependências, mas um teste não alcança o outro nem as aplicações."""
        if self._run(["network", "inspect", TESTS_NET], timeout=15)[0] != 0:
            self._run(["network", "create", "--label", f"{TEST_LABEL}=1", "-o", "com.docker.network.bridge.enable_icc=false", TESTS_NET], timeout=30)
        return TESTS_NET

    def run_tests(self, image, command, mount, workdir, name="", timeout=1200, cache="") -> tuple[bool, Any]:
        """Comando na pasta do código da publicação. Fica com até 3/4 da memória e cede o processador às aplicações. `cache`: a aplicação dona dos pacotes baixados."""
        limit = ["--memory", str(host_memory() * 3 // 4)] if host_memory() else []
        # o git do painel roda depois nesta pasta: quem escreve no .git escolhe comandos que ele executaria aqui fora
        history = ["-v", f"{mount}/.git:/src/.git:ro,z"] if os.path.isdir(f"{mount}/.git") else []
        args = ["run", "--rm", *(["--name", name] if name else []), "--label", f"{TEST_LABEL}=1", *self._confined(), *limit, "--cpu-shares", "512", "--pids-limit", "4096",
                "--network", self._tests_network(), "-v", f"{mount}:/src:z", *history, *self._packages(cache), "-w", ("/src" if workdir in ("", ".") else f"/src/{workdir}"), image, "sh", "-c", pkgcache.test_command(command) if cache else command]
        ended = False
        try:
            rc, out = self._run(args, timeout=timeout)
            ended = rc != TIMED_OUT
        finally:
            if name and not ended:          # parar de esperar não para o container
                self._run(["rm", "-f", "-v", name], timeout=60)
        return rc == 0, out[-6000:]

    def _packages(self, slug) -> list[Any]:
        """O volume com os pacotes que os testes desta aplicação já baixaram."""
        if not slug:
            return []
        name = pkgcache.VOLUME + slug
        if self._run(["volume", "create", "--label", f"{pkgcache.LABEL}=1", name], timeout=30)[0] != 0:
            return []
        return ["-v", f"{name}:{pkgcache.FOLDER}", *(x for k, v in pkgcache.TEST_ENV.items() for x in ("-e", f"{k}={pkgcache.FOLDER}/{v}"))]

    def old_packages(self, now) -> None:
        """Apaga os volumes de pacotes com mais de um mês. O Docker recusa os que estão em uso, e eles ficam para a próxima."""
        rc, out = self._run(["volume", "ls", "-q", "--filter", f"label={pkgcache.LABEL}=1"], timeout=30)
        for name in out.split() if rc == 0 else ():
            made = self._run(["volume", "inspect", "-f", "{{.CreatedAt}}", name], timeout=15)[1].strip()
            try:
                age = now - datetime.fromisoformat(made.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if age > pkgcache.KEEP_DAYS * 86400:
                self._run(["volume", "rm", name], timeout=60)

    # ------------------------------------------------------------------ teste isolado
    def run_isolated(self, name, image, command, env, code=(), workdir="/src", memory="1g", timeout=900, join="", cache=""):
        """Roda `command` numa cópia do código. `code`: arquivos tar já abertos. `join`: container que o teste alcança pelo nome APP_HOST.
        Devolve (código de saída, log, {relatório: conteúdo}); código 124 é tempo esgotado e 125 é «nem começou»."""
        net = self._own_net(name, join) if join else self._tests_network()
        if not net:
            return 125, "não foi possível criar a rede do teste", {}
        try:
            with env_file({**env, "REPORT_DIR": REPORT_DIR}) as ef:
                rc, out = self._run(["create", "--name", name, "--label", f"{TEST_LABEL}=1", *self._confined(), "--memory", memory, "--memory-swap", memory, "--cpus", "1", "--pids-limit", "2048",
                                     "--shm-size", "256m", "--log-driver", "json-file", "--log-opt", "max-size=5m", "--log-opt", "max-file=2", "--network", net, "--user", "0", "--workdir", workdir, *self._packages(cache),
                                     "--env-file", ef, "--entrypoint", "sh", image, "-c", WRAPPER, "sh", command], timeout=120)
            for tar in code if rc == 0 else ():
                rc, out = self._feed(name, tar)
                if rc != 0:
                    break
            if rc == 0:
                rc, out = self._run(["start", name], timeout=60)
            if rc != 0:
                return 125, out.strip()[-1500:], {}
            code_ = self._wait_exit(name, timeout)
            return code_, self.test_log(name), self._test_report(name)
        finally:
            self._run(["rm", "-f", "-v", name], timeout=60)
            if join:
                self._drop_net(net)

    def _own_net(self, name, join):
        """Uma rede só deste teste, com a aplicação dentro. A rede principal da aplicação não muda."""
        if self._run(["network", "create", "--label", f"{TEST_LABEL}=1", name], timeout=30)[0] != 0:
            return ""
        ok, _ = self.join_net(name, join, [APP_HOST])
        if not ok:
            self._drop_net(name)
        return name if ok else ""

    def _drop_net(self, net) -> None:
        for c in self._run(["network", "inspect", "-f", "{{range .Containers}}{{.Name}} {{end}}", net], timeout=15)[1].split():
            self._run(["network", "disconnect", "-f", net, c], timeout=30)
        self._run(["network", "rm", net], timeout=30)

    def _feed(self, name, tar):
        """Entrega o código pela entrada padrão: nenhuma pasta do computador é montada no teste."""
        tar.seek(0)
        try:
            p = subprocess.run(["docker", "cp", "-", f"{name}:/"], stdin=tar, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300, env=self._env())
        except (OSError, subprocess.TimeoutExpired) as e:
            return 1, f"não foi possível copiar o código para o teste: {e}"
        return p.returncode, p.stdout.decode(errors="replace")

    def _wait_exit(self, name, timeout):
        rc, out = self._run(["wait", name], timeout=timeout)
        if rc == TIMED_OUT:
            self._run(["kill", name], timeout=30)
            return TIMED_OUT
        oom = self._run(["inspect", "-f", "{{.State.OOMKilled}}", name], timeout=15)[1].strip() == "true"
        code = out.strip().splitlines()[-1] if out.strip() else ""
        return -9 if oom else int(code) if code.isdigit() else 125

    def test_log(self, name, lines=LOG_LINES) -> str:
        """Saída normal e de erro na ordem em que saíram. Serve também para acompanhar um teste ainda rodando."""
        with self._pipe_lines(["docker", "logs", "--tail", str(lines), name], 30, env=self._env()) as (rows, _):
            return "\n".join(rows)

    def _test_report(self, name) -> dict[Any, Any]:
        try:
            p: Any = subprocess.Popen(["docker", "cp", f"{name}:{REPORT_DIR}", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=self._env())
        except OSError:
            return {}
        with p:
            data = p.stdout.read(REPORT_BYTES)
            p.kill()
        return read_report(data)

    def stop_test(self, name) -> None:
        with contextlib.suppress(Exception):
            self._run(["kill", name], timeout=30)

    def clean_tests(self) -> None:
        """Tira o que ficou de testes interrompidos (o painel caiu ou reiniciou no meio)."""
        rc, out = self._run(["ps", "-aq", "--filter", f"label={TEST_LABEL}=1"], timeout=30)
        for c in out.split() if rc == 0 else ():
            self._run(["rm", "-f", "-v", c], timeout=60)
        rc, out = self._run(["network", "ls", "--filter", f"label={TEST_LABEL}=1", "--format", "{{.Name}}"], timeout=30)
        for n in out.split() if rc == 0 else ():
            if n != TESTS_NET:
                self._drop_net(n)
