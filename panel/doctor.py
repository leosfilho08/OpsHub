"""Diagnóstico do ambiente ("doctor"): confere se as ferramentas que o painel chama (git, docker, ssh, ansible…) estão instaladas e respondendo, se a internet
e o disco estão ok, e diz o comando exato para corrigir cada falta. A conferência nunca executa nada além de `<ferramenta> --version`;
quem instala o que falta é extras.py."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from . import extras, snapbin, vault
from .area import Area
from .redislink import Lost

# (binário, para quê, obrigatório, comando de versão, como instalar no Ubuntu)
TOOLS = [
    ("git", "baixar o código dos repositórios", True, ["--version"], "sudo apt install -y git"),
    ("docker", "construir e rodar as aplicações", True, ["--version"], "curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER"),
    ("ssh", "falar com os servidores (workers) e o terminal por aplicação", False, ["-V"], "sudo apt install -y openssh-client"),
    ("ansible-playbook", "configurar servidores (Ansible)", False, ["--version"], "sudo apt install -y ansible"),
    ("tofu", "provisionar infraestrutura (Infraestrutura como código)", False, ["version"], "https://opentofu.org/docs/intro/install/"),
    ("kubectl", "publicar em Kubernetes", False, ["version", "--client"], "sudo snap install kubectl --classic"),
    ("restic", "backups com cópia externa", False, ["version"], "sudo apt install -y restic"),
    ("caddy", "HTTPS automático (proxy)", False, ["version"], "https://caddyserver.com/docs/install#debian-ubuntu-raspbian"),
    ("trivy", "varredura de vulnerabilidades das imagens", False, ["--version"], "https://trivy.dev/latest/getting-started/installation/"),
    ("gitleaks", "varredura de segredos no código", False, ["version"], "https://github.com/gitleaks/gitleaks#installing"),
    ("semgrep", "análise de código inseguro", False, ["--version", "--disable-version-check"], "pipx install semgrep"),
    ("cosign", "conferir a assinatura das imagens base", False, ["version"], "https://docs.sigstore.dev/cosign/system_config/installation/"),
]
UNUSED = ("caddy",)          # o HTTPS roda em um container: sem o programa na máquina, nada falta
VERSIONS = "tool_versions"          # {ferramenta: [marca do programa, linha da versão]}
TOGETHER = 6          # quantas ferramentas respondem ao mesmo tempo
KUBECTL = "https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/"          # sem o snap


def _mark(path) -> str:
    """Muda quando o programa é trocado ou atualizado. "" quando não dá para saber: o comando do snap é sempre o mesmo, qualquer que seja o pacote."""
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
    except OSError:
        return ""
    return "" if os.path.basename(real) == "snap" else f"{real}|{st.st_mtime_ns}|{st.st_size}"


def _version_line(text):
    """A linha com o número da versão (o cosign escreve um desenho antes dela); sem número, a primeira com texto."""
    lines = [ln.strip()[:90] for ln in (text or "").splitlines() if ln.strip()]
    return next((ln for ln in lines if re.search(r"\d+\.\d+", ln)), lines[0] if lines else "")


def default_run(cmd):
    """(rc, saída) de um comando curto, sem shell."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=6, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or r.stderr)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def default_dns(host) -> bool:
    try:
        socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        return True
    except OSError:
        return False


class DoctorMixin(Area):
    which_fn = staticmethod(shutil.which)
    run_fn = staticmethod(default_run)
    resolves_fn = staticmethod(default_dns)

    def _tool_answers(self, paths, fresh) -> dict[Any, Any]:
        """{ferramenta: (código, o que respondeu)}. Perguntar a versão a todas leva segundos (só o Semgrep, mais de um), então elas respondem juntas,
        e a resposta de quem funcionou vale enquanto o programa for o mesmo. `fresh`: pergunta de novo a todas."""
        known = json.loads(self.db.setting(VERSIONS) or "{}")
        marks = {name: _mark(path) for name, path in paths.items()}
        kept = {} if fresh else {n: v for n, v in known.items() if marks.get(n) and v[0] == marks[n]}
        ask = [(name, [paths[name], *vcmd]) for name, _, _, vcmd, _ in TOOLS if name in paths and name not in kept]
        answers = {n: (0, v[1]) for n, v in kept.items()}
        if ask:
            with ThreadPoolExecutor(TOGETHER) as pool:
                answers.update(zip([n for n, _ in ask], pool.map(self.run_fn, [cmd for _, cmd in ask])))
        now = {n: [marks[n], _version_line(said)] for n, (rc, said) in answers.items() if rc == 0 and marks[n]}
        if now != known:
            self.db.set_setting(VERSIONS, json.dumps(now, ensure_ascii=False))
        return answers

    def tool_checks(self, fresh=True) -> list[Any]:
        """As ferramentas: situação, versão e `install`: "new" (o painel sabe instalar), "update" (há outra versão neste painel) ou ""."""
        out = []
        snapbin.refresh()
        paths = {name: path for name, *_ in TOOLS if (path := self.which_fn(name))}
        answers = self._tool_answers(paths, fresh)
        for name, why, req, vcmd, fix in TOOLS:
            path = paths.get(name)
            if not path and name in UNUSED:
                continue
            ok, detail = False, f"não encontrado — serve para {why}" + ("" if req else " (opcional)")
            if path:
                rc, said = answers[name]
                if rc and snapbin.refused(said):
                    detail, fix = snapbin.WHY, KUBECTL if "snap " in fix else fix
                else:
                    ok, detail, fix = rc == 0, _version_line(said) or "instalado", f"o comando existe, mas `{name} {' '.join(vcmd)}` falhou; reinstale"
            able = extras.can_install(name)
            install = ("update" if extras.outdated(name, self.cfg.data_dir) else "") if ok else "new" if able else ""
            out.append({"group": "Ferramentas", "name": name, "ok": ok, "working": False, "detail": detail, "fix": "" if ok else fix, "required": req, "install": install, "mb": extras.size(name) if able else 0})
        return out

    def doctor(self, fresh=True) -> dict[str, Any]:
        items = []

        def add(group, name, ok, detail="", fix="", required=False, working=False) -> None:
            items.append({"group": group, "name": name, "ok": bool(ok), "working": working, "detail": detail, "fix": "" if ok else fix, "required": required})

        v = sys.version_info
        add("Sistema", "Python 3.10 ou mais novo", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro}", "sudo apt install -y python3", True)
        add("Sistema", "Biblioteca de criptografia (AES-256-GCM)", vault.available(), "", "sudo apt install -y python3-cryptography", True)
        items += self.tool_checks(fresh)
        ok, info = self.engine.available()
        add("Docker", "O serviço Docker responde ao painel", ok, f"servidor {info}" if ok else (info or "sem resposta")[:120],
            "sudo systemctl enable --now docker; o usuário do painel precisa estar no grupo docker (ou use o socket correto)", True)
        for name, ready, detail in self.prepare_checks():
            add("Primeira publicação", name, ready, detail, "" if ready is None else "o painel tenta de novo sozinho em 15 minutos; se continuar, confira a internet do servidor e o espaço em disco", working=ready is None)
        add("Rede", "Resolve nomes na internet (github.com)", self.resolves_fn("github.com"), "", "confira o DNS/proxy da máquina onde o painel roda (veja o cap. 23 do manual: proxy no serviço)")
        if self.p.farm.on:
            try:
                found = self.p.farm.machines()
                add("Rede", "Máquinas de build ligadas à fila (Redis)", found, ", ".join(m["name"] for m in found) or "nenhuma ligada: as publicações são construídas neste servidor",
                    "em cada máquina, com PANEL_REDIS_URL e PANEL_QUEUE_KEY iguais às do painel: python3 -m panel builder")
            except Lost as e:
                add("Rede", "Máquinas de build ligadas à fila (Redis)", False, f"{e}; as publicações são construídas neste servidor", "confira PANEL_REDIS_URL e se o Redis está ligado")
        du = shutil.disk_usage(self.cfg.data_dir)
        add("Disco", "Pasta de dados com escrita e 2 GB livres", os.access(self.cfg.data_dir, os.W_OK) and du.free > 2 * 1024 ** 3, f"{du.free / 1024 ** 3:.1f} GB livres em {self.cfg.data_dir}",
            "libere espaço (docker system prune) ou aponte PANEL_DATA_DIR para um disco maior", True)
        bad = [i for i in items if not i["ok"] and not i["working"]]
        return {"items": items, "required_missing": sum(1 for i in bad if i["required"]), "optional_missing": sum(1 for i in bad if not i["required"]), "ok": not any(i["required"] for i in bad)}
