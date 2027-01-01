"""As ferramentas opcionais (Gitleaks, Semgrep, Trivy, OpenTofu…) instaladas pelo próprio painel, sem senha de administrador e sem mexer no sistema.

Ficam em `programas/`, na pasta de dados. A versão e a soma (SHA-256) de cada arquivo estão fixadas aqui e em extras_reqs/: um arquivo diferente
não é instalado. Cada uma só passa a valer depois de abrir e responder a versão, e uma que falha não impede as outras.

O serviço do painel não conhece o PATH do terminal da pessoa. Por isso `open_path` também acrescenta, no fim dele, as pastas em que o pipx, o Go e o
Homebrew instalam: sem elas, um programa que funciona no terminal aparecia aqui como não instalado."""
import bz2
import contextlib
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .area import Area
from .problems import reason

GITHUB = "https://github.com"
# nome: (versão, endereço, programa dentro do pacote ("" = o arquivo já é o programa), {máquina: (trecho do endereço, SHA-256)}, MB baixados)
FILES = {
    "gitleaks": ("8.30.1", GITHUB + "/gitleaks/gitleaks/releases/download/v{v}/gitleaks_{v}_linux_{a}.tar.gz", "gitleaks", {
        "amd64": ("x64", "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"),
        "arm64": ("arm64", "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080")}, 8),
    "trivy": ("0.77.0", GITHUB + "/aquasecurity/trivy/releases/download/v{v}/trivy_{v}_Linux-{a}.tar.gz", "trivy", {
        "amd64": ("64bit", "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"),
        "arm64": ("ARM64", "fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595")}, 53),
    "tofu": ("1.13.14", GITHUB + "/opentofu/opentofu/releases/download/v{v}/tofu_{v}_linux_{a}.tar.gz", "tofu", {
        "amd64": ("amd64", "6edc1135bf241ebed97821e0e818fdc0ce4e374e1650af6591002811b3a8b09c"),
        "arm64": ("arm64", "e266cf6a58b8e03c4ea49c1a8e56b764864f95ce2235cfbd56bf67478bf112fa")}, 35),
    "kubectl": ("1.38.0", "https://dl.k8s.io/release/v{v}/bin/linux/{a}/kubectl", "", {
        "amd64": ("amd64", "1926169e7cc6b4db41157ea544fb523ef2bf610602d2685839e5628fea9c6cdd"),
        "arm64": ("arm64", "221b7e17e75568a6b65f8c73e8c2db5392784c0083328b83e9c80e603817eee0")}, 61),
    "restic": ("0.20.0", GITHUB + "/restic/restic/releases/download/v{v}/restic_{v}_linux_{a}.bz2", "", {
        "amd64": ("amd64", "0ccd9fa7885074a24603b051e01bf9bd8b5e45d6a1791e9d9887e9e9372107f7"),
        "arm64": ("arm64", "1188daded239bccb5952a01d2ad33e77a0d3dc34f9d9fc1e7fdda618d44938ef")}, 13),
    "cosign": ("3.1.7", GITHUB + "/sigstore/cosign/releases/download/v{v}/cosign-linux-{a}", "", {
        "amd64": ("amd64", "51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe"),
        "arm64": ("arm64", "c84ae4e7cf6e53144927a255cc74f160d737d916332d2e78eec681ec33b90977")}, 148),
}
# nome: (lista de pacotes, comandos que passam a existir, MB baixados)
PYTHON = {
    "semgrep": ("semgrep", ("semgrep", "pysemgrep"), 110),
    "ansible-playbook": ("ansible", ("ansible", "ansible-playbook", "ansible-galaxy", "ansible-vault", "ansible-inventory", "ansible-config", "ansible-doc"), 60),
}
ORDER = ("trivy", "gitleaks", "semgrep", "ansible-playbook", "restic", "tofu", "kubectl", "cosign")       # o Trivy primeiro: a lista de vulnerabilidades espera por ele
CHECK = {"semgrep": ["--version", "--disable-version-check"], "ansible-playbook": ["--version"], "trivy": ["--version"], "kubectl": ["version", "--client"]}
REQS = Path(__file__).with_name("extras_reqs")
USER_DIRS = (".local/bin", "bin", "go/bin", ".linuxbrew/bin")
NEED_GB = 2
TRIES = 3
QUIET_SECONDS = 60          # sem receber nada por tanto tempo, tenta de novo
PIP_SECONDS = 3600
KEY = "tools_job"
WISH = "instalar-ferramentas"          # bilhete do instalador: a primeira partida instala o que falta
LOG_MAX = 12000


class ExtraError(Exception):
    pass


def folder(data_dir):
    return Path(data_dir).resolve() / "programas"


def open_path(data_dir) -> None:
    """Na partida: as ferramentas do painel primeiro e, por último, as pastas da pessoa. As que ainda não existem entram também."""
    own = str(folder(data_dir) / "bin")
    path = [p for p in os.environ.get("PATH", os.defpath).split(os.pathsep) if p and p != own]
    with contextlib.suppress(RuntimeError):
        path += [p for p in (*(str(Path.home() / d) for d in USER_DIRS), "/home/linuxbrew/.linuxbrew/bin") if p not in path]
    os.environ["PATH"] = os.pathsep.join([own, *path])


def machine():
    return {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "") if sys.platform == "linux" else ""


def can_install(name) -> bool:
    return bool(machine()) and (name in FILES or name in PYTHON)


def size(name):
    return FILES[name][4] if name in FILES else PYTHON[name][2]


def _home(name, base):
    """A pasta desta versão. Muda quando a versão fixada aqui muda e, nas de Python, quando o Python do sistema muda."""
    if name in FILES:
        return base / f"{name}-{FILES[name][0]}"
    text = (REQS / f"{PYTHON[name][0]}.txt").read_text()
    return base / f"{name}-{hashlib.sha256(f'{text}{sys.version_info[:2]}{sysconfig.get_platform()}'.encode()).hexdigest()[:12]}"


def outdated(name, data_dir) -> bool:
    """Foi instalada pelo painel, e esta versão do painel traz outra?"""
    link = folder(data_dir) / "bin" / name
    return can_install(name) and link.is_symlink() and _home(name, folder(data_dir)).name not in Path(os.readlink(link)).parts


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "opsteira"}), timeout=QUIET_SECONDS)  # nosec B310: endereços fixos, https


def _why(e) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"o site respondeu {e.code}"
    return f"sem resposta do site ({getattr(e, 'reason', None) or e})"


def _fetch(url, wanted, target, say, stop) -> None:
    """Baixa para `target`, conferindo a soma. Queda de rede é tentada de novo; soma errada, não."""
    for turn in range(1, TRIES + 1):
        try:
            digest, got, at = hashlib.sha256(), 0, 0.0
            with _open(url) as r, open(target, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                while chunk := r.read(1 << 18):
                    if stop():
                        raise ExtraError("o painel foi desligado no meio")
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    if time.monotonic() - at > 1:
                        at = time.monotonic()
                        say(f"baixando, {got / 1e6:.0f} de {total / 1e6:.0f} MB" if total else f"baixando, {got / 1e6:.0f} MB")
            if total and got != total:
                raise OSError("a conexão caiu no meio")
            if digest.hexdigest() != wanted:
                raise ExtraError("o arquivo baixado não é o original (a soma SHA-256 não confere), e por isso não foi instalado")
            return
        except OSError as e:
            if turn == TRIES or (isinstance(e, urllib.error.HTTPError) and e.code < 500):
                raise ExtraError(f"não consegui baixar de {url.split('/')[2]}: {_why(e)}") from None
            say(f"a conexão falhou; tentativa {turn + 1} de {TRIES}", True)
            time.sleep(turn * 2)


def _install_file(name, home, say, stop) -> None:
    version, url, member, builds, _ = FILES[name]
    part, wanted = builds[machine()]
    url = url.format(v=version, a=part)
    pack, program = home / "pacote", home / "bin" / name
    program.parent.mkdir(parents=True)
    say(f"baixando a versão {version} de {url.split('/')[2]}", True)
    _fetch(url, wanted, pack, say, stop)
    if member:
        with tarfile.open(pack) as t, open(program, "wb") as out:
            shutil.copyfileobj(t.extractfile(member), out)      # type: ignore[arg-type]
    elif url.endswith(".bz2"):
        with bz2.open(pack) as src, open(program, "wb") as out:
            shutil.copyfileobj(src, out)
    else:
        pack.replace(program)
    pack.unlink(missing_ok=True)
    program.chmod(0o755)


def _command(args, what, say, stop) -> None:
    """Roda e leva ao log o que o pip baixa. Encerra se o painel estiver saindo."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PIP_USER")}
    p: Any = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", env=env, start_new_session=True)
    lines, begin = [], time.monotonic()

    def read() -> None:
        for line in p.stdout:
            line = line.strip()
            lines.append(line)
            m = re.match(r"Downloading (\S+?)(?:-[\d.]+[-\w.]*\.whl\S*)? \((\S+ [kMG]B)\)", line)
            if m and "MB" in m[2]:
                say(f"baixando {m[1].rsplit('/', 1)[-1]} ({m[2]})", True)
            elif line.startswith("Installing collected"):
                say("gravando os arquivos", True)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        while p.poll() is None:
            if stop():
                raise ExtraError("o painel foi desligado no meio")
            if time.monotonic() - begin > PIP_SECONDS:
                raise ExtraError(f"{what}: passou de uma hora")
            time.sleep(0.2)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    reader.join(5)
    if p.returncode:
        said = [x for x in lines if x]
        raise ExtraError(f"{what}: " + (next((x for x in said if x.startswith("ERROR")), said[-1]) if said else f"código {p.returncode}")[:300])


def _install_python(name, home, say, stop) -> None:
    reqs = REQS / f"{PYTHON[name][0]}.txt"
    say("criando um ambiente Python só dela", True)
    system = getattr(sys, "_base_executable", "") or sys.executable
    _command([system, "-m", "venv", str(home)], "não consegui criar o ambiente Python (no Ubuntu e no Debian, instale com: sudo apt install python3-venv)", say, stop)
    say("baixando de pypi.org", True)
    _command([str(home / "bin" / "python"), "-m", "pip", "install", "--no-input", "--disable-pip-version-check", "--no-cache-dir", "--progress-bar", "off", "--only-binary", ":all:",
              "--require-hashes", "-r", str(reqs)], "não consegui instalar", say, stop)


def _answers(program, args):
    """→ a linha da versão. Um programa que não abre não substitui nada."""
    try:
        r = subprocess.run([str(program), *args], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise ExtraError(f"foi baixada, mas não abre nesta máquina: {e}") from None
    said = [x.strip() for x in (r.stdout or r.stderr).splitlines() if x.strip()]
    if r.returncode:
        raise ExtraError(f"foi baixada, mas não abre nesta máquina: {said[-1][:200] if said else r.returncode}")
    return next((x for x in said if re.search(r"\d+\.\d+", x)), "")[:90]


def _install(name, base, say, stop):
    home = _home(name, base)
    shutil.rmtree(home, ignore_errors=True)            # o que uma tentativa interrompida deixou, ou a cópia que não abre mais
    home.mkdir(parents=True)
    try:
        (_install_file if name in FILES else _install_python)(name, home, say, stop)
        say("conferindo se abre")
        version = _answers(home / "bin" / name, CHECK.get(name, ["version"]))
    except BaseException:
        shutil.rmtree(home, ignore_errors=True)
        raise
    links = base / "bin"
    links.mkdir(exist_ok=True)
    for command in PYTHON[name][1] if name in PYTHON else (name,):
        part = links / f".{command}.novo"
        part.unlink(missing_ok=True)
        part.symlink_to(Path("..") / home.name / "bin" / command)
        part.replace(links / command)
    for old in base.glob(f"{name}-*"):
        if old != home:
            shutil.rmtree(old, ignore_errors=True)
    return version


def install(data_dir, names, tell, stop=lambda: False) -> dict[Any, Any]:
    """Instala uma por uma. `tell(nome, situação, texto, vai para o log)` acompanha. → {nome: motivo} das que falharam."""
    base, failed = folder(data_dir), {}
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(base / ".trava", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in sorted(names, key=ORDER.index):
            try:
                if shutil.disk_usage(base).free < NEED_GB * 1e9:
                    raise ExtraError(f"há menos de {NEED_GB} GB livres em {base}")
                tell(name, "ok", _install(name, base, lambda text, keep=False, name=name: tell(name, "running", text, keep), stop) or "instalada", True)
            except (ExtraError, OSError, tarfile.TarError, KeyError) as e:
                failed[name] = str(e)
                tell(name, "failed", str(e), True)
            if stop():
                break
    return failed


class ExtrasMixin(Area):
    install_fn = staticmethod(install)
    _tools_seen = False

    def _extras_init(self) -> None:
        if not self.p.owns_work:
            return
        job = self.tools_job()
        if job.get("running"):
            for t in job["tools"]:
                if t["state"] in ("running", "pending"):
                    t.update(state="failed", text="o painel reiniciou no meio; instale de novo")
            self._tools_save({**job, "running": False})

    def tools_job(self):
        """O que está sendo instalado, ou a última vez: {running, by, at, tools: [{name, state, text}], log}."""
        return json.loads(self.db.setting(KEY) or "{}")

    def _tools_save(self, job) -> None:
        self.db.set_setting(KEY, json.dumps(job, ensure_ascii=False))

    def tools_status(self, actor):
        self.require(actor, "admin")
        return self.tools_job()

    def tools_start(self, actor, names=None):
        """Instala o que falta, ou só o que foi pedido, em segundo plano."""
        self.require(actor, "admin")
        if not machine():
            raise self.Error("o painel só instala ferramentas em Linux de 64 bits (Intel, AMD ou ARM); use o comando ao lado de cada uma")
        ready = [i["name"] for i in self.tool_checks() if i["install"]]
        if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) for n in names)):
            raise self.Error("lista de ferramentas inválida")
        wanted = [n for n in ORDER if n in ready and (names is None or n in names)]
        if not wanted:
            raise self.Error("não há nada para instalar: as ferramentas pedidas já estão funcionando", 409)
        with self.p._mu:
            job = self.tools_job()
            if job.get("running"):
                raise self.Error("já há uma instalação em andamento", 409)
            job = {"running": True, "by": actor["username"], "at": time.time(), "tools": [{"name": n, "state": "pending", "text": ""} for n in wanted], "log": ""}
            self._tools_save(job)
        self.db.audit(actor["username"], "painel.ferramentas", ", ".join(wanted), "")
        t = threading.Thread(target=self._tools_run, args=(job, wanted), daemon=True, name="ferramentas")
        self.p.threads.append(t)
        t.start()
        return job

    def _tools_run(self, job, wanted) -> None:
        rows, last = {t["name"]: t for t in job["tools"]}, [0.0]

        def tell(name, state, text, keep=False) -> None:
            changed = rows[name]["state"] != state
            rows[name].update(state=state, text=text)
            if keep:
                mark = {"ok": "✔ ", "failed": "✘ "}.get(state, "")
                job["log"] = (job["log"] + f"{time.strftime('%H:%M:%S')} {mark}{name}: {text}\n")[-LOG_MAX:]
            if keep or changed or time.monotonic() - last[0] > 1:
                last[0] = time.monotonic()
                self._tools_save(job)
            if name == "trivy" and state in ("ok", "failed"):          # a lista de vulnerabilidades esperava por isto: cada Trivy tem a própria
                self._prepare_forget("scan")
        try:
            failed = self.install_fn(self.cfg.data_dir, wanted, tell, self.p.stop_flag.is_set)
        except Exception as e:  # noqa: BLE001
            failed = {n: reason(f"{type(e).__name__}: {e}") for n, r in rows.items() if r["state"] in ("pending", "running")}
            for n, why in failed.items():
                tell(n, "failed", why, True)
        job["running"] = False
        self.tool_checks(fresh=False)          # quem acabou de ser instalada já aparece com a versão quando a página se atualizar
        self._tools_save(job)
        self.p.notifier.settled("tools")
        if failed and not self.p.stop_flag.is_set():
            self.p.notifier.send("alert.firing", "Ferramentas que não foram instaladas: " + ", ".join(failed), "\n".join(f"{n}: {why}" for n, why in failed.items()), link="#/doctor", about="tools")

    def tools_pending(self, name) -> bool:
        job = self.tools_job()
        return bool(job.get("running")) and any(t["name"] == name and t["state"] in ("pending", "running") for t in job["tools"])

    def tools_tick(self) -> None:
        """O instalador pediu as ferramentas que faltam. O bilhete vale uma vez; o que falhar vira aviso e botão no Diagnóstico.
        Na primeira volta, deixa as versões prontas para o Diagnóstico abrir na hora."""
        if not self._tools_seen:
            self._tools_seen = True
            self.tool_checks(fresh=False)
        note = Path(self.cfg.data_dir) / WISH
        if not note.exists():
            return
        note.unlink()
        with contextlib.suppress(self.Error):
            self.tools_start({"username": "instalador", "role": "admin", "client_id": None})
