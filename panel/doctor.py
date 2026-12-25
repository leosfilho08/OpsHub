"""Diagnóstico do ambiente ("doctor") e guia de primeiros passos.

doctor: confere se as ferramentas que o painel chama (git, docker, ssh, ansible…) estão instaladas e respondendo, se a internet
e o disco estão ok, e diz o comando exato para corrigir cada falta. Nunca executa nada além de `<ferramenta> --version`.
onboarding: lista o que falta para a primeira publicação, calculado a partir do estado real do painel (nada é marcado à mão)."""
import os
import re
import shutil
import socket
import subprocess
import sys

# (binário, para quê, obrigatório, comando de versão, como instalar no Ubuntu)
TOOLS = [
    ("git", "baixar o código dos repositórios", True, ["--version"], "sudo apt install -y git"),
    ("docker", "construir e rodar as aplicações", True, ["--version"], "curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER"),
    ("ssh", "falar com os servidores (workers) e o terminal por aplicação", False, ["-V"], "sudo apt install -y openssh-client"),
    ("ansible-playbook", "configurar servidores (menu Ansible)", False, ["--version"], "sudo apt install -y ansible"),
    ("tofu", "provisionar infraestrutura (menu Infraestrutura)", False, ["version"], "https://opentofu.org/docs/intro/install/"),
    ("kubectl", "publicar em Kubernetes", False, ["version", "--client"], "sudo snap install kubectl --classic"),
    ("restic", "backups com cópia externa", False, ["version"], "sudo apt install -y restic"),
    ("caddy", "HTTPS automático (proxy)", False, ["version"], "https://caddyserver.com/docs/install#debian-ubuntu-raspbian"),
    ("trivy", "varredura de vulnerabilidades das imagens", False, ["--version"], "https://trivy.dev/latest/getting-started/installation/"),
    ("gitleaks", "varredura de segredos no código", False, ["version"], "https://github.com/gitleaks/gitleaks#installing"),
    ("semgrep", "análise de código inseguro", False, ["--version", "--disable-version-check"], "pipx install semgrep"),
    ("cosign", "conferir a assinatura das imagens base", False, ["version"], "https://docs.sigstore.dev/cosign/system_config/installation/"),
]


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


def default_dns(host):
    try:
        socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        return True
    except OSError:
        return False


class DoctorMixin:
    which_fn = staticmethod(shutil.which)
    run_fn = staticmethod(default_run)
    dns_fn = staticmethod(default_dns)

    def doctor(self):
        items = []

        def add(group, name, ok, detail="", fix="", required=False):
            items.append({"group": group, "name": name, "ok": bool(ok), "detail": detail, "fix": "" if ok else fix, "required": required})

        v = sys.version_info
        add("Sistema", "Python 3.10 ou mais novo", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro}", "sudo apt install -y python3", True)
        for name, why, req, vcmd, fix in TOOLS:
            path = self.which_fn(name)
            if not path:
                add("Ferramentas", name, False, f"não encontrado — serve para {why}" + ("" if req else " (opcional)"), fix, req)
                continue
            rc, out = self.run_fn([path, *vcmd])
            add("Ferramentas", name, rc == 0, _version_line(out) or "instalado", f"o comando existe, mas `{name} {' '.join(vcmd)}` falhou; reinstale", req)
        ok, info = self.engine.available()
        add("Docker", "O serviço Docker responde ao painel", ok, f"servidor {info}" if ok else (info or "sem resposta")[:120],
            "sudo systemctl enable --now docker; o usuário do painel precisa estar no grupo docker (ou use o socket correto)", True)
        add("Rede", "Resolve nomes na internet (github.com)", self.dns_fn("github.com"), "", "confira o DNS/proxy da máquina onde o painel roda (veja o cap. 23 do manual: proxy no serviço)")
        du = shutil.disk_usage(self.cfg.data_dir)
        add("Disco", "Pasta de dados com escrita e 2 GB livres", os.access(self.cfg.data_dir, os.W_OK) and du.free > 2 * 1024 ** 3, f"{du.free / 1024 ** 3:.1f} GB livres em {self.cfg.data_dir}",
            "libere espaço (docker system prune) ou aponte PANEL_DATA_DIR para um disco maior", True)
        bad = [i for i in items if not i["ok"]]
        return {"items": items, "required_missing": sum(1 for i in bad if i["required"]), "optional_missing": sum(1 for i in bad if not i["required"]), "ok": not any(i["required"] for i in bad)}

    def onboarding(self):
        g = self.db.setting
        q1 = lambda sql: self.db.conn.execute(sql).fetchone()[0]  # noqa: E731
        docker_ok = self.engine.available()[0]
        steps = [
            ("docker", "Docker funcionando", docker_ok, "#/doctor", "O painel precisa falar com o Docker para construir e rodar as aplicações."),
            ("app", "Criar a primeira aplicação", q1("SELECT COUNT(*) FROM apps WHERE preview_of IS NULL") > 0, "#/apps/new", "Cole o endereço do repositório (GitHub ou GitLab) e o painel cuida do resto."),
            ("deploy", "Fazer o primeiro deploy com sucesso", q1("SELECT COUNT(*) FROM deployments WHERE status='success'") > 0, "#/apps", "Abra a aplicação e clique em Deploy agora. Se falhar, o painel explica o motivo e sugere a correção."),
            ("notify", "Receber avisos (e-mail ou webhook)", bool(g("smtp_host") or g("notify_webhook") or g("notify_urls") or g("wa_phone_id")), "#/settings/avisos", "Assim você sabe quando um pipeline falha sem precisar abrir o painel."),
            ("url", "Definir a URL pública do painel", bool(g("public_url")), "#/settings/avisos", "Usada nos links de e-mails, no login com Google e nos webhooks."),
            ("backup", "Fazer o primeiro backup do painel", bool(float(g("panel_last_backup") or 0)), "#/backups", "Sem backup, perder o disco significa perder usuários, segredos e configurações."),
            ("2fa", "Ativar a verificação em duas etapas do administrador", q1("SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0 AND totp_enabled=1") > 0, "#/settings/conta", "É a proteção mais importante da conta que pode publicar contêineres."),
        ]
        out = [{"key": k, "title": t, "done": bool(d), "link": ln, "hint": h} for k, t, d, ln, h in steps]
        done = sum(1 for s in out if s["done"])
        return {"steps": out, "done": done, "total": len(out), "dismissed": g("onboarding_dismissed") == "1", "complete": done == len(out)}

    def onboarding_dismiss(self, actor):
        self.require(actor, "admin")
        self.db.set_setting("onboarding_dismissed", "1")
        self.db.audit(actor["username"], "onboarding.ocultado", "", "")
        return {"ok": True}
