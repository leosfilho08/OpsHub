"""Configuração gráfica do Ansible: o cliente edita variáveis, servidores e segredos na tela e o painel monta o inventário e os
arquivos de variáveis, valida, simula (--check), aplica e guarda o histórico.

Regras de segurança:
- segredos ficam cifrados no banco (vault do painel), nunca no histórico de versões, nunca na linha de comando e nunca no log;
- o painel NÃO guarda chaves SSH: só o caminho da chave que o próprio servidor do painel já tem;
- tudo que o cliente digita é validado por tipo/expressão antes de virar variável (sem {{ }}, aspas ou quebras de linha);
- aplicar exige admin; simular/validar/testar conexão exige dev; só uma execução por vez;
- o arquivo de segredos da execução é 0600 e é apagado ao terminar.
"""
import ipaddress
import json
import os
import re
import secrets as pysecrets
import shutil
import string
import subprocess
import threading
import time
from pathlib import Path

from . import diagnose

PROJECT_ANSIBLE = Path(__file__).resolve().parent.parent / "ansible"
TAGS = ["common", "docker", "panel", "caddy", "monitoring", "backup", "registry", "worker", "k3s", "register"]
GROUPS = [("control", "Controle (OpsHub)"), ("workers", "Aplicação (workers)"), ("k3s_server", "Kubernetes: servidor"), ("k3s_agents", "Kubernetes: agentes")]
LOG_CAP = 240_000
VERSIONS_KEEP = 60

HOST_RX = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
NAME_RX = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
USER_RX = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
PORT_RX = re.compile(r"^\d{1,5}(:\d{1,5})?$")
SECRET_CHARS = re.compile(r"^[A-Za-z0-9!@#%^&*()_+=\-\[\]:;,.<>?/~|]+$")      # sem aspas, $, `, \, { } e espaço: seguro em shell, systemd e Jinja


def F(key, label, typ, default, help_="", **kw):
    return {"key": key, "label": label, "type": typ, "default": default, "help": help_, **kw}


# ---------------------------------------------------------------- catálogo (fonte da verdade das variáveis dos papéis)
SECTIONS = [
    {"id": "geral", "title": "Geral e rede", "icon": "globe", "tags": ["common"],
     "desc": "Quem pode entrar por SSH e quais portas ficam abertas ao mundo.", "fields": [
         F("admin_cidr", "IP/rede do administrador (SSH)", "cidr", "", "Seu IP/32 ou a faixa da VPN. É o único lugar de onde o SSH é aceito. Obrigatório.", required=True, placeholder="203.0.113.7/32"),
         F("allow_open_ssh", "Permitir SSH aberto ao mundo", "bool", False, "Só para laboratório. Em produção deixe desligado.", danger=True),
         F("timezone", "Fuso horário dos servidores", "text", "America/Recife", pattern=r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+){0,2}$", patmsg="ex.: America/Recife"),
         F("deploy_user", "Usuário de deploy nos workers", "text", "deploy", "Usuário que o painel usa por SSH para rodar o Docker.", pattern=USER_RX.pattern, patmsg="minúsculas, números, - e _"),
         F("common_public_ports", "Portas públicas (TCP)", "list", ["80", "443"], "Uma por linha. Aceita faixa 8000:8100.", item=PORT_RX.pattern, itemmsg="porta ou faixa, ex.: 443 ou 8000:8100", max_items=30)]},
    {"id": "seguranca", "title": "Segurança dos servidores", "icon": "shield", "tags": ["common"],
     "desc": "Endurecimento do SSH, bloqueio de tentativas, atualizações automáticas e auditoria.", "fields": [
         F("ssh_max_auth_tries", "Tentativas de login por conexão", "int", 3, min=1, max=10),
         F("ssh_client_alive_interval", "Desconectar sessão ociosa após (s)", "int", 300, "0 desliga.", min=0, max=3600),
         F("ssh_allow_users", "Usuários permitidos no SSH", "list", [], "Vazio = qualquer usuário com chave. Se preencher, inclua o usuário do Ansible de cada servidor.", item=USER_RX.pattern, itemmsg="nome de usuário", max_items=30),
         F("fail2ban_bantime", "Bloqueio do fail2ban (s)", "int", 3600, min=60, max=604800),
         F("fail2ban_maxretry", "Falhas até bloquear", "int", 5, min=1, max=20),
         F("common_sysctl_hardening", "Endurecer o kernel (sysctl)", "bool", True, "Protege contra spoofing e redirecionamentos de rede."),
         F("common_auditd", "Auditoria (auditd)", "bool", True, "Registra mudanças em contas, SSH, sudo e Docker."),
         F("common_unattended_reboot", "Reiniciar sozinho após atualizações de segurança", "bool", False, "Reiniciar derruba os containers por instantes."),
         F("common_unattended_reboot_time", "Horário do reinício", "text", "03:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$", patmsg="HH:MM", requires=("common_unattended_reboot", True))]},
    {"id": "hospedagem", "title": "Hospedagem e memória", "icon": "cloud", "tags": ["common"],
     "desc": "Ajustes para nuvem gratuita ou barata (Oracle Cloud, AWS) e máquinas de 1 GB de memória.", "fields": [
         F("cloud_provider", "Onde o servidor está", "choice", "generic", "Oracle Cloud: além do ufw, libera as portas no iptables da imagem Ubuntu (que recusa tudo por padrão). Lembre de liberar também a Security List/NSG da VCN, no console.", choices=[("generic", "Outro / servidor próprio"), ("oracle", "Oracle Cloud (OCI)"), ("aws", "AWS")]),
         F("common_swap_mb", "Memória swap (MB)", "int", 0, "0 = automático: cria 2048 MB só se a máquina tem menos de 2 GB de RAM e nenhum swap (evita o docker build ser morto por falta de memória). -1 = nunca criar.", min=-1, max=16384),
         F("common_swappiness", "Preferência por RAM (swappiness)", "int", 10, "Menor = usa o swap só em último caso.", min=0, max=100)]},
    {"id": "docker", "title": "Docker", "icon": "box", "tags": ["docker"],
     "desc": "Instalação oficial, rotação de logs e comportamento ao reiniciar.", "fields": [
         F("docker_install_method", "Como instalar", "choice", "apt", "apt = repositório oficial (recomendado). script = get.docker.com, para sistemas ainda sem repositório.", choices=[("apt", "Repositório apt oficial"), ("script", "Script get.docker.com")]),
         F("docker_version", "Versão fixa (série)", "text", "", "Vazio = mais recente. Ex.: 28.0 fixa a série 28.0.*", pattern=r"^(\d+(\.\d+){0,2})?$", patmsg="ex.: 28.0"),
         F("docker_log_max_size", "Tamanho máximo de cada log", "text", "10m", "Evita que os logs encham o disco.", pattern=r"^\d{1,4}[kmg]$", patmsg="ex.: 10m"),
         F("docker_log_max_file", "Quantos arquivos de log guardar", "int", 3, min=1, max=20),
         F("docker_live_restore", "Manter containers se o Docker reiniciar", "bool", True),
         F("docker_data_root", "Pasta de dados do Docker", "text", "", "Só vale em servidor novo; não migra um Docker em uso. Ex.: /mnt/dados/docker", pattern=r"^(/[A-Za-z0-9._-]+){0,8}$", patmsg="caminho absoluto"),
         F("docker_registry_mirrors", "Espelhos de registry", "list", [], "Um https:// por linha.", item=r"^https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._-]*)*$", itemmsg="URL https", max_items=5),
         F("docker_restart_on_change", "Reiniciar o Docker ao mudar a configuração", "bool", False, "Desligado: apenas recarrega. Ligar derruba containers sem live-restore.", danger=True)]},
    {"id": "painel", "title": "OpsHub (painel)", "icon": "panel", "tags": ["panel"],
     "desc": "De onde vem o código, em qual porta roda e como economiza recursos.", "fields": [
         F("panel_repo_url", "Repositório do código", "text", "https://github.com/leosfilho08/Terabits-software.git", pattern=r"^https://[A-Za-z0-9.-]+(:\d+)?/[A-Za-z0-9._/-]+$", patmsg="URL https do Git"),
         F("panel_repo_version", "Versão (tag ou commit)", "text", "main", "Em produção fixe uma tag ou commit; “main” muda a cada push.", pattern=r"^[A-Za-z0-9._/-]{1,100}$", patmsg="tag, branch ou commit"),
         F("panel_port", "Porta do painel", "int", 8090, min=1024, max=65535),
         F("panel_bind", "Endereço em que o painel escuta", "text", "127.0.0.1", "127.0.0.1 = só local (acesse por túnel SSH ou HTTPS/Caddy). 0.0.0.0 expõe na rede.", pattern=r"^(\d{1,3}\.){3}\d{1,3}$", patmsg="IPv4", danger_if="0.0.0.0"),
         F("panel_eco_idle_factor", "Modo econômico (fator)", "int", 3, "Com ninguém usando, as rotinas rodam N vezes mais espaçadas. 1 desliga.", min=1, max=10),
         F("panel_admin_user", "Usuário administrador inicial", "text", "admin", pattern=r"^[a-zA-Z0-9_.-]{3,32}$", patmsg="3 a 32 caracteres")]},
    {"id": "monitoramento", "title": "Monitoramento", "icon": "pulse", "tags": ["monitoring"],
     "desc": "Prometheus, Grafana, Alertmanager e coletores no servidor de controle.", "fields": [
         F("monitoring_enabled", "Instalar a stack de monitoramento", "bool", True),
         F("monitoring_retention", "Guardar métricas por", "text", "15d", "Menos tempo = menos disco. Ex.: 7d, 15d, 4w.", pattern=r"^\d{1,3}[dwhy]$", patmsg="ex.: 15d", requires=("monitoring_enabled", True))]},
    {"id": "https", "title": "HTTPS (Caddy)", "icon": "lock", "tags": ["caddy"],
     "desc": "Publica o painel num domínio com certificado automático. O DNS precisa apontar para o servidor de controle.", "fields": [
         F("caddy_enabled", "Ativar HTTPS para o painel", "bool", False, "Usa as portas 80/443. Não ligue junto com o proxy gerenciado do painel nas mesmas portas."),
         F("caddy_domain", "Domínio", "text", "", pattern=r"^([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$", patmsg="ex.: opshub.suaempresa.com.br", requires=("caddy_enabled", True), placeholder="opshub.suaempresa.com.br"),
         F("caddy_email", "E-mail do certificado", "text", "", pattern=r"^([^@\s{}'\"$`\\]+@[^@\s{}'\"$`\\]+\.[^@\s{}'\"$`\\]+)?$", patmsg="e-mail válido", requires=("caddy_enabled", True)),
         F("caddy_hsts", "Cabeçalho HSTS", "bool", True, requires=("caddy_enabled", True))]},
    {"id": "registry", "title": "Registry de imagens", "icon": "archive", "tags": ["registry"],
     "desc": "Registry próprio (com senha) no servidor de controle: cache de build entre pipelines e imagens sem depender do Docker Hub.", "fields": [
         F("registry_enabled", "Instalar o registry", "bool", False),
         F("registry_bind", "Endereço de escuta", "text", "127.0.0.1", "127.0.0.1 = só neste servidor (recomendado). Para outros servidores use o proxy HTTPS ou túnel SSH.", pattern=r"^(\d{1,3}\.){3}\d{1,3}$", patmsg="IPv4, ex.: 127.0.0.1", requires=("registry_enabled", True)),
         F("registry_port", "Porta", "int", 5000, min=1024, max=65535, requires=("registry_enabled", True)),
         F("registry_user", "Usuário", "text", "terabits", pattern=r"^[a-zA-Z0-9_.-]{3,32}$", patmsg="3 a 32 caracteres", requires=("registry_enabled", True))]},
    {"id": "backup", "title": "Backup externo", "icon": "archive", "tags": ["backup"],
     "desc": "Cópia cifrada (restic) dos dados do painel para fora do servidor, com teste mensal de restauração.", "fields": [
         F("backup_enabled", "Ativar backup externo", "bool", False),
         F("backup_repository", "Destino (repositório restic)", "text", "", "Pasta (/mnt/backup), sftp:usuario@host:/pasta ou s3:s3.amazonaws.com/bucket", pattern=r"^[A-Za-z0-9:@/._+-]{3,200}$", patmsg="sem espaços ou aspas", requires=("backup_enabled", True), placeholder="s3:s3.amazonaws.com/meu-bucket"),
         F("backup_schedule", "Quando (systemd OnCalendar)", "text", "*-*-* 02:30:00", "Padrão: todo dia às 02:30.", pattern=r"^[A-Za-z0-9*:,/. -]{3,60}$", patmsg="formato OnCalendar", requires=("backup_enabled", True)),
         F("backup_keep_daily", "Guardar diários", "int", 7, min=0, max=365, requires=("backup_enabled", True)),
         F("backup_keep_weekly", "Guardar semanais", "int", 4, min=0, max=104, requires=("backup_enabled", True)),
         F("backup_keep_monthly", "Guardar mensais", "int", 6, min=0, max=120, requires=("backup_enabled", True)),
         F("backup_verify", "Testar a restauração todo mês", "bool", True, "Restaura o banco do painel numa pasta temporária e confere a integridade.", requires=("backup_enabled", True))]},
    {"id": "kubernetes", "title": "Kubernetes (k3s)", "icon": "cluster", "tags": ["k3s"],
     "desc": "Cluster Kubernetes leve como destino de deploy. Defina os servidores na aba Servidores.", "fields": [
         F("k3s_enabled", "Instalar o k3s", "bool", False),
         F("k3s_version", "Versão do k3s", "text", "", "Vazio = canal estável. Ex.: v1.31.4+k3s1", pattern=r"^(v\d+\.\d+\.\d+\+k3s\d+)?$", patmsg="ex.: v1.31.4+k3s1", requires=("k3s_enabled", True)),
         F("k3s_disable_traefik", "Desligar o Traefik embutido", "bool", True, "O OpsHub publica as aplicações pelo próprio proxy.", requires=("k3s_enabled", True))]},
    {"id": "execucao", "title": "Execução", "icon": "play", "tags": [],
     "desc": "Como o painel roda o Ansible: chave SSH, segurança do primeiro contato, ordem nos workers e verificação automática de desvios.", "fields": [
         F("ssh_key_path", "Chave SSH do painel (caminho)", "text", "", "O painel não guarda a chave, só o caminho no servidor dele. Vazio = ~/.ssh/id_ed25519 do usuário do painel.", pattern=r"^(/[A-Za-z0-9._ -]+){0,10}$", patmsg="caminho absoluto", panel_only=True),
         F("ssh_host_key_policy", "Primeira conexão a um servidor novo", "choice", "accept-new", "accept-new aceita a chave na primeira vez e recusa se ela mudar. yes exige que já esteja no known_hosts.", choices=[("accept-new", "Aceitar na 1ª vez (recomendado)"), ("yes", "Exigir known_hosts prévio")], panel_only=True),
         F("workers_serial", "Workers atualizados por vez", "int", 1, "1 = um de cada vez: se algo falhar, os outros continuam no ar.", min=1, max=50),
         F("workers_max_fail_percentage", "Parar se falhar mais de (%)", "int", 0, min=0, max=100),
         F("drift_every_days", "Verificar desvios automaticamente a cada (dias)", "int", 0, "Roda a simulação (--check) sozinha e alerta se algum servidor saiu do estado desejado. 0 desliga.", min=0, max=90, panel_only=True),
         F("run_timeout_minutes", "Tempo máximo de uma execução (min)", "int", 45, min=5, max=240, panel_only=True)]},
]

SECRETS = [
    {"key": "panel_admin_password", "label": "Senha do administrador do OpsHub", "section": "painel", "min": 10, "required": True, "help": "10+ caracteres com maiúscula, minúscula e número.", "complex": True},
    {"key": "panel_api_token", "label": "Token de API do painel (opcional)", "section": "painel", "min": 20, "required": False, "help": "Para cadastrar os workers sem usar a senha do admin. Crie em Configurações → Token de API."},
    {"key": "grafana_admin_password", "label": "Senha do Grafana", "section": "monitoramento", "min": 8, "required": "monitoring_enabled", "help": "8+ caracteres."},
    {"key": "backup_restic_password", "label": "Senha do repositório de backup", "section": "backup", "min": 12, "required": "backup_enabled", "help": "12+ caracteres. GUARDE FORA DO SERVIDOR: sem ela o backup não abre."},
    {"key": "backup_s3_access_key", "label": "Chave de acesso S3 (opcional)", "section": "backup", "min": 0, "required": False, "help": "Só para destinos s3:"},
    {"key": "backup_s3_secret_key", "label": "Segredo S3 (opcional)", "section": "backup", "min": 0, "required": False, "help": "Só para destinos s3:"},
    {"key": "registry_password", "label": "Senha do registry de imagens", "section": "registry", "min": 12, "required": "registry_enabled", "help": "12+ caracteres. Usada pelo docker login e pelo cache de build."},
    {"key": "k3s_token", "label": "Token do cluster k3s", "section": "kubernetes", "min": 16, "required": "k3s_enabled", "help": "16+ caracteres; une os nós ao cluster."},
]
SECRET_KEYS = {s["key"] for s in SECRETS}
FIELDS = {f["key"]: f for s in SECTIONS for f in s["fields"]}
PANEL_ONLY = {k for k, f in FIELDS.items() if f.get("panel_only")}

PRESETS = {
    "laboratorio": {"label": "Laboratório", "desc": "Rápido para testar: SSH aberto permitido, sem backup nem HTTPS.",
                    "values": {"allow_open_ssh": True, "admin_cidr": "0.0.0.0/0", "common_auditd": False, "common_unattended_reboot": False, "docker_log_max_size": "10m", "monitoring_retention": "3d", "panel_eco_idle_factor": 1}},
    "producao": {"label": "Produção segura", "desc": "SSH restrito, auditoria, logs limitados, backup externo e HTTPS ligados (preencha domínio, destino e segredos).",
                 "values": {"allow_open_ssh": False, "common_auditd": True, "common_sysctl_hardening": True, "ssh_max_auth_tries": 3, "fail2ban_maxretry": 4, "docker_live_restore": True, "docker_log_max_size": "10m", "docker_log_max_file": 3,
                            "monitoring_enabled": True, "monitoring_retention": "15d", "backup_enabled": True, "backup_verify": True, "caddy_enabled": True, "workers_serial": 1, "workers_max_fail_percentage": 0, "panel_eco_idle_factor": 3, "drift_every_days": 7}},
    "pouca_ram": {"label": "VM de 1 GB (AWS/Oracle gratuito)", "desc": "Swap de 2 GB, sem auditd, logs e retenção curtos, coletas espaçadas.",
                  "values": {"common_swap_mb": 2048, "common_auditd": False, "monitoring_retention": "3d", "docker_log_max_size": "5m", "docker_log_max_file": 2, "panel_eco_idle_factor": 6}},
    "economico": {"label": "Máxima economia", "desc": "Menos coletas, menos retenção, logs curtos e Docker sem reinício automático.",
                  "values": {"monitoring_retention": "7d", "docker_log_max_size": "5m", "docker_log_max_file": 2, "panel_eco_idle_factor": 6, "common_auditd": False, "drift_every_days": 14}},
}


# ---------------------------------------------------------------- validação
def _norm_bool(v):
    if isinstance(v, bool):
        return v
    if str(v).lower() in ("true", "1", "sim", "on"):
        return True
    if str(v).lower() in ("false", "0", "nao", "não", "off", ""):
        return False
    raise ValueError("use sim ou não")


def _cidr(v):
    v = str(v).strip()
    if v == "":
        return ""
    try:
        net = ipaddress.ip_network(v, strict=False)
    except ValueError:
        raise ValueError("IP ou rede inválida (ex.: 203.0.113.7/32)") from None
    return v if "/" in v else f"{net.network_address}/{net.max_prefixlen}"


def clean_value(f, v):
    """Converte e valida o valor de um campo do catálogo. Levanta ValueError com mensagem em português."""
    t = f["type"]
    if t == "bool":
        return _norm_bool(v)
    if t == "int":
        if isinstance(v, bool) or (not isinstance(v, int) and not re.fullmatch(r"-?\d{1,9}", str(v).strip())):
            raise ValueError("informe um número inteiro")
        n = int(v)
        if not f.get("min", 0) <= n <= f.get("max", 10**9):
            raise ValueError(f"valor entre {f.get('min', 0)} e {f.get('max')}")
        return n
    if t == "cidr":
        return _cidr(v)
    if t == "choice":
        v = str(v)
        if v not in [c[0] for c in f["choices"]]:
            raise ValueError("opção inválida")
        return v
    if t == "list":
        items = v if isinstance(v, list) else [x for x in re.split(r"[\n,]+", str(v)) if x.strip()]
        out = []
        for x in items:
            x = str(x).strip()
            if not x:
                continue
            if not re.fullmatch(f["item"], x):
                raise ValueError(f"“{x[:40]}” não é válido: {f.get('itemmsg', 'formato inválido')}")
            if x not in out:
                out.append(x)
        if len(out) > f.get("max_items", 50):
            raise ValueError("itens demais")
        return out
    v = str(v).strip()
    if len(v) > 300 or re.search(r"[\x00-\x1f{}`$\\\"']", v):
        raise ValueError("caracteres não permitidos (aspas, chaves, $, crase, barra invertida)")
    if f.get("pattern") and not re.fullmatch(f["pattern"], v):
        raise ValueError(f.get("patmsg", "formato inválido"))
    return v


def clean_secret(spec, v):
    v = str(v)
    if len(v) > 200 or (v and not SECRET_CHARS.fullmatch(v)):
        raise ValueError("use letras, números e os símbolos ! @ # % ^ & * ( ) _ + = - [ ] : ; , . < > ? / ~ | (sem espaço, aspas, $, crase, barra invertida ou chaves)")
    if v and len(v) < spec["min"]:
        raise ValueError(f"mínimo de {spec['min']} caracteres")
    if v and spec.get("complex") and not (re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v)):
        raise ValueError("precisa de maiúscula, minúscula e número")
    return v


def clean_host(h):
    if not isinstance(h, dict):
        raise ValueError("servidor inválido")
    name, host, group = str(h.get("name", "")).strip().lower(), str(h.get("host", "")).strip(), str(h.get("group", ""))
    user, port = str(h.get("user", "") or "ubuntu").strip(), h.get("port", 22)
    if not NAME_RX.fullmatch(name):
        raise ValueError(f"nome “{name[:30]}”: use minúsculas, números e - (começando por letra)")
    if group not in dict(GROUPS):
        raise ValueError("grupo inválido")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not HOST_RX.fullmatch(host) or ".." in host:
            raise ValueError(f"endereço de {name} inválido (IP ou nome DNS)") from None
    if not USER_RX.fullmatch(user):
        raise ValueError(f"usuário SSH de {name} inválido")
    if isinstance(port, bool) or not re.fullmatch(r"\d{1,5}", str(port)) or not 1 <= int(port) <= 65535:
        raise ValueError(f"porta SSH de {name} inválida")
    return {"name": name, "host": host, "group": group, "user": user, "port": int(port)}


def _yaml_scalar(v):
    return json.dumps(v, ensure_ascii=False)        # JSON é YAML válido: strings sempre entre aspas, sem surpresas ("no", "1e3"...)


def to_yaml(d, indent=0):
    pad, out = "  " * indent, []
    for k, v in d.items():
        if isinstance(v, dict):
            out.append(f"{pad}{k}:")
            out.extend(to_yaml(v, indent + 1).splitlines())
        elif isinstance(v, list):
            out.append(f"{pad}{k}:" + (" []" if not v else ""))
            out.extend(f"{pad}  - {_yaml_scalar(x)}" for x in v)
        else:
            out.append(f"{pad}{k}: {_yaml_scalar(v)}")
    return "\n".join(out) + ("\n" if indent == 0 else "")


def default_runner(argv, env, cwd, on_line, timeout, holder):
    """Roda o processo, entrega cada linha de saída e devolve o código de saída. holder['proc'] permite cancelar."""
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", stdin=subprocess.DEVNULL, start_new_session=True)
    holder["proc"] = p
    timer = threading.Timer(timeout, lambda: holder.get("kill") and holder["kill"]())
    timer.start()
    try:
        for line in p.stdout:
            on_line(line.rstrip("\n"))
        return p.wait()
    finally:
        timer.cancel()


class AnsibleCfgMixin:
    _ans_lock = threading.Lock()
    _ans_current = None

    # ------------------------------------------------------------------ leitura/gravação da configuração
    def _ans_values(self):
        try:
            saved = json.loads(self.db.setting("ansible_values") or "{}")
        except ValueError:
            saved = {}
        out = {k: f["default"] for k, f in FIELDS.items()}
        for k, v in saved.items():
            if k in FIELDS:
                out[k] = v
        return out

    def _ans_inventory(self):
        try:
            return json.loads(self.db.setting("ansible_inventory") or "[]")
        except ValueError:
            return []

    def _ans_secrets(self):
        raw = self.db.setting("ansible_secrets")
        try:
            return json.loads(raw) if raw else {}
        except ValueError:
            return {}

    def _ans_visible(self, values):
        """Campos que contam: os que dependem de um interruptor desligado são ignorados."""
        return {k: v for k, v in values.items() if not FIELDS[k].get("requires") or values.get(FIELDS[k]["requires"][0]) == FIELDS[k]["requires"][1]}

    def ansible_config(self, actor):
        self.require(actor, "viewer")
        values, secrets = self._ans_values(), self._ans_secrets()
        saved = json.loads(self.db.setting("ansible_values") or "{}") if self.db.setting("ansible_values") else {}
        return {"sections": SECTIONS, "values": values, "customized": sorted(saved), "inventory": self._ans_inventory(), "groups": GROUPS, "presets": {k: {"label": p["label"], "desc": p["desc"], "values": p["values"]} for k, p in PRESETS.items()},
                "secrets": [{**s, "set": bool(secrets.get(s["key"])), "required": bool(s["required"]) and (s["required"] is True or bool(values.get(s["required"])))} for s in SECRETS],
                "findings": self.ansible_findings(values, self._ans_inventory(), secrets), "tags": TAGS, "binary": bool(shutil.which("ansible-playbook")), "can_edit": actor["role"] == "admin"}

    def ansible_save_config(self, actor, d):
        self.require(actor, "admin")
        incoming = d.get("values")
        if not isinstance(incoming, dict):
            raise self.Error("valores inválidos")
        errors, new = {}, dict(self._ans_values())
        for k, v in incoming.items():
            if k not in FIELDS:
                raise self.Error(f"variável desconhecida: {k}")
            try:
                new[k] = clean_value(FIELDS[k], v)
            except ValueError as e:
                errors[k] = str(e)
        if errors:
            raise self.Error("corrija os campos: " + "; ".join(f"{FIELDS[k]['label']}: {m}" for k, m in errors.items()), 400)
        inv = self._ans_inventory()
        if "inventory" in d:
            inv = self._ans_clean_inventory(d["inventory"])
        changes = [k for k in new if new[k] != self._ans_values()[k]]
        before_inv = self._ans_inventory()
        self._ans_snapshot(actor, d.get("note", ""), new, inv)
        diff = {k: f"{FIELDS[k]['label']}" for k in changes}
        self.db.set_setting("ansible_values", json.dumps({k: v for k, v in new.items() if v != FIELDS[k]["default"]}))
        self.db.set_setting("ansible_inventory", json.dumps(inv))
        self.db.audit(actor["username"], "ansible.config", "variáveis", ", ".join(sorted(diff)) or ("inventário" if inv != before_inv else "sem mudanças"))
        return {"ok": True, "changed": sorted(changes), "findings": self.ansible_findings(new, inv, self._ans_secrets())}

    def _ans_clean_inventory(self, items):
        if not isinstance(items, list) or len(items) > 200:
            raise self.Error("lista de servidores inválida")
        out, names = [], set()
        for h in items:
            try:
                c = clean_host(h)
            except ValueError as e:
                raise self.Error(str(e), 400) from None
            if c["name"] in names:
                raise self.Error(f"nome repetido: {c['name']}", 400)
            names.add(c["name"])
            out.append(c)
        return out

    def ansible_apply_preset(self, actor, d):
        self.require(actor, "admin")
        p = PRESETS.get(str(d.get("preset", "")))
        if not p:
            raise self.Error("perfil desconhecido", 404)
        return {"values": p["values"]}

    # ------------------------------------------------------------------ segredos (somente escrita)
    def ansible_set_secrets(self, actor, d):
        self.require(actor, "admin")
        secrets, changed = self._ans_secrets(), []
        spec = {s["key"]: s for s in SECRETS}
        for k, v in (d.get("set") or {}).items():
            if k not in spec:
                raise self.Error(f"segredo desconhecido: {k}")
            if v == "":
                continue
            try:
                secrets[k] = clean_secret(spec[k], v)
            except ValueError as e:
                raise self.Error(f"{spec[k]['label']}: {e}", 400) from None
            changed.append(k)
        for k in d.get("clear") or []:
            if k in spec and secrets.pop(k, None) is not None:
                changed.append(k)
        self.db.set_setting("ansible_secrets", json.dumps(secrets))
        self.db.audit(actor["username"], "ansible.segredos", "cofre", ", ".join(sorted(set(changed))) or "sem mudanças")      # só os nomes, nunca os valores
        return {"ok": True, "set": sorted(k for k, v in secrets.items() if v)}

    def ansible_generate_secret(self, actor, d):
        """Gera um valor forte, guarda cifrado e devolve UMA vez (para o admin anotar, p. ex. a senha do backup)."""
        self.require(actor, "admin")
        spec = next((s for s in SECRETS if s["key"] == d.get("key")), None)
        if not spec or spec["key"] in ("panel_api_token", "backup_s3_access_key", "backup_s3_secret_key"):
            raise self.Error("este segredo não pode ser gerado aqui")
        n = max(spec["min"] + 8, 24)
        alpha = string.ascii_letters + string.digits
        while True:
            v = "".join(pysecrets.choice(alpha) for _ in range(n))
            if re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v):
                break
        secrets = self._ans_secrets()
        secrets[spec["key"]] = v
        self.db.set_setting("ansible_secrets", json.dumps(secrets))
        self.db.audit(actor["username"], "ansible.segredo.gerado", spec["key"])
        return {"key": spec["key"], "value": v}

    def ansible_reveal_secret(self, actor, key):
        self.require(actor, "admin")
        if key not in SECRET_KEYS:
            raise self.Error("segredo desconhecido", 404)
        v = self._ans_secrets().get(key, "")
        if not v:
            raise self.Error("este segredo não está definido", 404)
        self.db.audit(actor["username"], "ansible.segredo.revelado", key)
        return {"key": key, "value": v}

    # ------------------------------------------------------------------ avisos (o que falta e o que é arriscado)
    def ansible_findings(self, values, inv, secrets):
        out = []

        def add(level, msg, key=""):
            out.append({"level": level, "msg": msg, "key": key})
        v = self._ans_visible(values)
        control = [h for h in inv if h["group"] == "control"]
        if len(control) != 1:
            add("error", "Cadastre exatamente 1 servidor de controle na aba Servidores.", "inventory")
        if not inv or not [h for h in inv if h["group"] == "workers"]:
            add("info", "Nenhum worker cadastrado: só o servidor de controle será configurado.", "inventory")
        cidr = values.get("admin_cidr", "")
        if not cidr:
            add("error", "Defina o IP/rede do administrador (admin_cidr): o firewall só aceita SSH de lá.", "admin_cidr")
        elif cidr in ("0.0.0.0/0", "::/0") and not values.get("allow_open_ssh"):
            add("error", "SSH aberto ao mundo (0.0.0.0/0). Informe o seu IP/32 ou ligue “SSH aberto” só em laboratório.", "admin_cidr")
        elif values.get("allow_open_ssh"):
            add("warn", "SSH aberto ao mundo permitido. Em produção restrinja ao seu IP.", "allow_open_ssh")
        for s in SECRETS:
            need = s["required"] is True or (isinstance(s["required"], str) and values.get(s["required"]))
            if need and not secrets.get(s["key"]):
                add("error", f"Falta o segredo: {s['label']}.", s["key"])
        if v.get("caddy_enabled") and not v.get("caddy_domain"):
            add("error", "HTTPS ligado sem domínio.", "caddy_domain")
        if v.get("backup_enabled") and not v.get("backup_repository"):
            add("error", "Backup externo ligado sem destino.", "backup_repository")
        if v.get("k3s_enabled") and not [h for h in inv if h["group"] == "k3s_server"]:
            add("error", "k3s ligado, mas não há servidor no grupo “Kubernetes: servidor”.", "inventory")
        allow = values.get("ssh_allow_users") or []
        if allow:
            for h in inv:
                if h["user"] not in allow:
                    add("error", f"“{h['user']}” (usado no servidor {h['name']}) não está em “Usuários permitidos no SSH”: você perderia o acesso.", "ssh_allow_users")
        if values.get("panel_repo_version") == "main":
            add("warn", "O painel acompanha a branch “main”: fixe uma tag ou commit para o deploy ser previsível.", "panel_repo_version")
        if values.get("panel_bind") == "0.0.0.0":
            add("warn", "O painel escuta em todas as interfaces. Prefira 127.0.0.1 com HTTPS (Caddy) ou túnel SSH.", "panel_bind")
        if values.get("docker_restart_on_change"):
            add("warn", "Mudanças no Docker vão reiniciá-lo e derrubar containers sem live-restore.", "docker_restart_on_change")
        if values.get("common_unattended_reboot"):
            add("warn", "Reinício automático ligado: os servidores reiniciam sozinhos após atualizações.", "common_unattended_reboot")
        if not values.get("backup_enabled"):
            add("warn", "Sem backup externo: se o servidor de controle morrer, o histórico e as configurações se perdem.", "backup_enabled")
        if values.get("workers_serial", 1) > 3:
            add("info", "Vários workers por vez: uma falha pode afetar muitos servidores ao mesmo tempo.", "workers_serial")
        if values.get("docker_data_root"):
            add("info", "A pasta de dados do Docker só é aplicada em servidor novo.", "docker_data_root")
        order = {"error": 0, "warn": 1, "info": 2}
        return sorted(out, key=lambda x: order[x["level"]])

    def ansible_validate(self, actor, d):
        self.require(actor, "viewer")
        values = self._ans_values()
        for k, v in (d.get("values") or {}).items():
            if k in FIELDS:
                try:
                    values[k] = clean_value(FIELDS[k], v)
                except ValueError as e:
                    return {"findings": [{"level": "error", "msg": f"{FIELDS[k]['label']}: {e}", "key": k}]}
        inv = self._ans_clean_inventory(d["inventory"]) if "inventory" in d else self._ans_inventory()
        return {"findings": self.ansible_findings(values, inv, self._ans_secrets())}

    # ------------------------------------------------------------------ arquivos gerados
    def _ans_extra_vars(self, values):
        v = self._ans_visible(values)
        ev = {k: val for k, val in v.items() if k not in PANEL_ONLY}
        ev["monitoring_enabled"] = bool(values.get("monitoring_enabled"))
        return ev

    def _ans_inventory_doc(self, inv, values):
        key = values.get("ssh_key_path") or str(Path.home() / ".ssh" / "id_ed25519")
        children = {}
        for g, _ in GROUPS:
            hosts = {h["name"]: {"ansible_host": h["host"], "ansible_user": h["user"], "ansible_port": h["port"]} for h in inv if h["group"] == g}
            if hosts:
                children[g] = {"hosts": hosts}
        return {"all": {"children": children, "vars": {"ansible_ssh_private_key_file": key,
                "ansible_ssh_common_args": f"-o StrictHostKeyChecking={values.get('ssh_host_key_policy', 'accept-new')} -o BatchMode=yes"}}}

    def ansible_preview(self, actor):
        self.require(actor, "viewer")
        values, inv = self._ans_values(), self._ans_inventory()
        secrets = self._ans_secrets()
        vars_yaml = "---\n# Gerado pelo OpsHub (sem segredos)\n" + to_yaml(self._ans_extra_vars(values))
        ini = ["# Gerado pelo OpsHub"]
        for g, _ in GROUPS:
            rows = [h for h in inv if h["group"] == g]
            if rows:
                ini += [f"[{g}]"] + [f"{h['name']} ansible_host={h['host']} ansible_user={h['user']}" + (f" ansible_port={h['port']}" if h["port"] != 22 else "") for h in rows] + [""]
        names = [k for k in sorted(SECRET_KEYS) if secrets.get(k)]
        vault = "---\n# ansible-vault create group_vars/all/vault.yml   (cole e cifre)\n" + "".join(f"vault_{k}: \"<valor>\"\n" for k in names)
        cmd = "ansible-playbook playbooks/site.yml -i hosts.ini -e @vars.yml --ask-vault-pass --check --diff"
        return {"vars_yaml": vars_yaml, "inventory": "\n".join(ini), "vault_example": vault, "command": cmd, "secrets_defined": names}

    # ------------------------------------------------------------------ versões da configuração
    def _ans_snapshot(self, actor, note, values, inv):
        saved = {k: v for k, v in values.items() if v != FIELDS[k]["default"]}
        last = self.db.one("SELECT values_json, inventory FROM ansible_cfg_versions ORDER BY id DESC LIMIT 1")
        if last and json.loads(last["values_json"]) == saved and json.loads(last["inventory"]) == inv:
            return
        self.db.x("INSERT INTO ansible_cfg_versions(ts,user,note,values_json,inventory) VALUES(?,?,?,?,?)",
                  (time.time(), actor["username"], str(note or "")[:200], json.dumps(saved), json.dumps(inv)))
        self.db.x("DELETE FROM ansible_cfg_versions WHERE id NOT IN (SELECT id FROM ansible_cfg_versions ORDER BY id DESC LIMIT ?)", (VERSIONS_KEEP,))

    def ansible_versions(self, actor):
        self.require(actor, "viewer")
        rows = self.db.q("SELECT * FROM ansible_cfg_versions ORDER BY id DESC LIMIT 40")
        out = []
        for i, r in enumerate(rows):
            vals, inv = json.loads(r["values_json"]), json.loads(r["inventory"])
            prev = rows[i + 1] if i + 1 < len(rows) else None
            pv, pi = (json.loads(prev["values_json"]), json.loads(prev["inventory"])) if prev else ({}, [])
            keys = sorted(k for k in set(vals) | set(pv) if vals.get(k, FIELDS[k]["default"]) != pv.get(k, FIELDS[k]["default"])) if all(k in FIELDS for k in set(vals) | set(pv)) else []
            out.append({"id": r["id"], "ts": r["ts"], "user": r["user"], "note": r["note"], "servers": len(inv),
                        "changes": [{"key": k, "label": FIELDS[k]["label"], "from": pv.get(k, FIELDS[k]["default"]), "to": vals.get(k, FIELDS[k]["default"])} for k in keys] + ([{"key": "inventory", "label": "Servidores", "from": f"{len(pi)} servidor(es)", "to": f"{len(inv)} servidor(es)"}] if pi != inv else [])})
        return out

    def ansible_restore_version(self, actor, vid):
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM ansible_cfg_versions WHERE id=?", (vid,))
        if not r:
            raise self.Error("versão não encontrada", 404)
        vals, inv = json.loads(r["values_json"]), json.loads(r["inventory"])
        full = {k: f["default"] for k, f in FIELDS.items()}
        full.update({k: v for k, v in vals.items() if k in FIELDS})
        self._ans_snapshot(actor, f"restaurou a versão #{vid}", full, inv)
        self.db.set_setting("ansible_values", json.dumps(vals))
        self.db.set_setting("ansible_inventory", json.dumps(inv))
        self.db.audit(actor["username"], "ansible.config.restaurada", f"#{vid}")
        return {"ok": True}

    def ansible_import_servers(self, actor):
        """Servidores já cadastrados no painel (aba Servidores) viram workers do inventário."""
        self.require(actor, "admin")
        have = {h["host"] for h in self._ans_inventory()}
        new = []
        for s in self.db.q("SELECT name, host, ssh_user, ssh_port FROM servers"):
            if s["host"] in have:
                continue
            nm = re.sub(r"[^a-z0-9-]", "-", s["name"].lower()).strip("-")[:30] or "worker"
            if not nm[0].isalpha():
                nm = "w-" + nm
            new.append({"name": nm, "host": s["host"], "group": "workers", "user": s["ssh_user"] or "deploy", "port": int(s["ssh_port"] or 22)})
        return {"servers": new}

    # ------------------------------------------------------------------ execução
    def _ans_scrub(self, line, secret_values):
        for sv in secret_values:
            if sv and len(sv) >= 4:
                line = line.replace(sv, "***")
        for rx, rep in diagnose._SECRET_RX:
            line = rx.sub(rep, line)
        return line

    def ansible_start(self, actor, d):
        mode = str(d.get("mode", "check"))
        if mode not in ("syntax", "ping", "check", "apply"):
            raise self.Error("modo inválido")
        self.require(actor, "admin" if mode == "apply" else "dev")
        playbook = str(d.get("playbook", "site"))
        if playbook not in ("site", "update"):
            raise self.Error("playbook inválido")
        tags = [t for t in (d.get("tags") or []) if t in TAGS]
        if len(tags) != len(d.get("tags") or []):
            raise self.Error("tag inválida")
        inv, values, secrets = self._ans_inventory(), self._ans_values(), self._ans_secrets()
        limit = [x for x in (d.get("limit") or [])]
        if any(x not in {h["name"] for h in inv} for x in limit):
            raise self.Error("servidor desconhecido em “limitar a”")
        extra = {}
        if playbook == "update":
            ver = str(d.get("version", values.get("panel_repo_version", ""))).strip()
            if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", ver):
                raise self.Error("versão inválida (tag, branch ou commit)")
            extra["panel_repo_version"] = ver
            if d.get("restore_db"):
                extra["restore_db"] = True
        errs = [f for f in self.ansible_findings(values, inv, secrets) if f["level"] == "error"]
        if mode == "syntax":
            errs = []
        elif mode == "ping" or playbook == "update":
            errs = [f for f in errs if f["key"] == "inventory"]
        if errs:
            raise self.Error("resolva antes de continuar: " + " ".join(f["msg"] for f in errs[:3]), 400)
        if not shutil.which("ansible-playbook"):
            raise self.Error("O Ansible não está instalado no servidor do painel. Instale com: sudo apt install -y ansible (ou pipx install ansible)", 501)
        if not self._ans_lock.acquire(blocking=False):
            raise self.Error("já existe uma execução em andamento; aguarde terminar ou cancele", 409)
        try:
            jid = self.db.x("INSERT INTO ansible_jobs(status,mode,playbook,tags,limit_hosts,actor,started_at,log) VALUES('running',?,?,?,?,?,?,'')",
                            (mode, playbook, ",".join(tags), ",".join(limit), actor["username"], time.time()))
            self.db.audit(actor["username"], "ansible.executar", f"{playbook}:{mode}", f"tags={','.join(tags) or 'todas'} limite={','.join(limit) or 'todos'}")
            threading.Thread(target=self._ans_job, args=(jid, mode, playbook, tags, limit, extra, actor["username"]), daemon=True).start()
        except Exception:
            self._ans_lock.release()
            raise
        return {"id": jid}

    def _ans_job(self, jid, mode, playbook, tags, limit, extra, user):
        values, inv, secrets = self._ans_values(), self._ans_inventory(), self._ans_secrets()
        run_dir = Path(self.cfg.data_dir) / "ansible" / "runs" / str(jid)
        run_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(run_dir, 0o700)
        holder, buf, last_flush, state = {}, [], [0.0], {"cancel": False, "size": 0}
        AnsibleCfgMixin._ans_current = (jid, holder, state)
        secret_values = [v for v in secrets.values() if v] + [values.get("ssh_key_path") or ""]
        secret_values = [s for s in secret_values if s and not s.startswith("/")]

        def flush(force=False):
            if force or time.time() - last_flush[0] > 0.8:
                self.db.x("UPDATE ansible_jobs SET log=? WHERE id=?", ("\n".join(buf)[-LOG_CAP:], jid))
                last_flush[0] = time.time()

        def on_line(line):
            line = self._ans_scrub(line, secret_values)
            buf.append(line)
            state["size"] += len(line) + 1
            while state["size"] > LOG_CAP * 1.5 and len(buf) > 50:
                state["size"] -= len(buf.pop(0)) + 1
            flush()
        rc, status, started = 1, "failed", time.time()
        try:
            inv_path, vars_path, sec_path = run_dir / "inventory.yml", run_dir / "vars.json", run_dir / "secrets.json"
            inv_path.write_text(json.dumps(self._ans_inventory_doc(inv, values)))
            ev = {**self._ans_extra_vars(values), **extra}
            vars_path.write_text(json.dumps(ev))
            fd = os.open(sec_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({k: v for k, v in secrets.items() if v}, f)
            base = ["-i", str(inv_path), "-e", f"@{vars_path}", "-e", f"@{sec_path}"]
            if limit:
                base += ["--limit", ",".join(limit)]
            if mode == "ping":
                argv = ["ansible", "all", "-m", "ansible.builtin.ping", *base]
            else:
                argv = ["ansible-playbook", str(PROJECT_ANSIBLE / "playbooks" / f"{playbook}.yml"), *base]
                if mode == "syntax":
                    argv.append("--syntax-check")
                elif mode == "check":
                    argv += ["--check", "--diff"]
                if tags and playbook == "site":
                    argv += ["--tags", ",".join(tags)]
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", str(run_dir)), "LANG": "C.UTF-8", "ANSIBLE_CONFIG": str(PROJECT_ANSIBLE / "ansible.cfg"),
                   "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0", "ANSIBLE_DEPRECATION_WARNINGS": "False", "ANSIBLE_CALLBACKS_ENABLED": "terabits_report",
                   "TB_REPORT_FILE": str(run_dir / "report.json"), "ANSIBLE_LOCAL_TEMP": str(run_dir / "tmp"), "ANSIBLE_HOME": str(run_dir / "home")}
            timeout = int(values.get("run_timeout_minutes", 45)) * 60

            def kill():
                state["cancel"] = state.get("cancel") or "timeout"
                p = holder.get("proc")
                if p and p.poll() is None:
                    try:
                        os.killpg(p.pid, 15)
                    except OSError:
                        p.terminate()
            holder["kill"] = kill
            on_line(f"$ {' '.join(a if not a.startswith('@') else '@<arquivo>' for a in argv[:2])} … ({mode})")
            rc = self.ansible_runner(argv, env, str(PROJECT_ANSIBLE), on_line, timeout, holder)
            if state["cancel"]:
                status = "cancelled" if state["cancel"] is True else "timeout"
            else:
                status = "success" if rc == 0 else "failed"
            report = self._ans_read_report(run_dir / "report.json")
            if report and mode in ("check", "apply") and playbook in ("site", "update"):
                try:
                    self.ansible_report({"username": f"painel:{user}", "role": "admin"}, {**report, "check_mode": mode == "check"})
                except Exception as e:  # noqa: BLE001
                    on_line(f"(não foi possível registrar o resultado no histórico: {e})")
            summary = {k: report.get(k, 0) for k in ("ok", "changed", "failed", "unreachable", "skipped")} if report else {}
            if status == "success" and mode == "check" and summary.get("changed"):
                status = "drift"
            self.db.x("UPDATE ansible_jobs SET status=?, rc=?, finished_at=?, summary=? WHERE id=?", (status, rc, time.time(), json.dumps({**summary, "hosts": (report or {}).get("hosts", [])}), jid))
        except Exception as e:  # noqa: BLE001
            on_line(f"ERRO: {self._ans_scrub(str(e), secret_values)}")
            self.db.x("UPDATE ansible_jobs SET status='failed', rc=?, finished_at=? WHERE id=?", (rc, time.time(), jid))
        finally:
            flush(True)
            for f in ("secrets.json", "vars.json", "inventory.yml"):
                (run_dir / f).unlink(missing_ok=True)       # segredos nunca ficam em disco depois da execução
            shutil.rmtree(run_dir / "tmp", ignore_errors=True)
            shutil.rmtree(run_dir / "home", ignore_errors=True)
            AnsibleCfgMixin._ans_current = None
            self._ans_lock.release()
            # mantém só as 30 últimas pastas de execução
            runs = sorted((p for p in run_dir.parent.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
            for old in runs[:-30]:
                shutil.rmtree(old, ignore_errors=True)
            if status in ("failed",) and mode == "apply":
                self.notifier.send("ansible.failed", "Execução do Ansible falhou", f"{playbook} ({mode}) iniciada por {user}; veja o log na tela Ansible.", link="#/ansible")

    @staticmethod
    def _ans_read_report(path):
        try:
            d = json.loads(Path(path).read_text())
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    def ansible_cancel(self, actor, jid):
        self.require(actor, "dev")
        cur = AnsibleCfgMixin._ans_current
        if not cur or cur[0] != jid:
            raise self.Error("esta execução não está rodando", 404)
        cur[2]["cancel"] = True
        k = cur[1].get("kill")
        if k:
            k()
        self.db.audit(actor["username"], "ansible.cancelar", f"#{jid}")
        return {"ok": True}

    def ansible_jobs(self, actor, jid=None, offset=0):
        self.require(actor, "viewer")
        if jid:
            r = self.db.one("SELECT * FROM ansible_jobs WHERE id=?", (jid,))
            if not r:
                raise self.Error("execução não encontrada", 404)
            log = r["log"] or ""
            return {**self._ans_job_row(r), "log": log[offset:], "size": len(log)}
        return {"jobs": [self._ans_job_row(r) for r in self.db.q("SELECT * FROM ansible_jobs ORDER BY id DESC LIMIT 30")], "running": bool(AnsibleCfgMixin._ans_current)}

    @staticmethod
    def _ans_job_row(r):
        return {"id": r["id"], "status": r["status"], "mode": r["mode"], "playbook": r["playbook"], "tags": [t for t in (r["tags"] or "").split(",") if t], "limit": [t for t in (r["limit_hosts"] or "").split(",") if t],
                "actor": r["actor"], "started_at": r["started_at"], "finished_at": r["finished_at"], "rc": r["rc"], "summary": json.loads(r["summary"] or "{}")}

    # ------------------------------------------------------------------ desvio automático (--check agendado)
    def ansible_drift_tick(self):
        values = self._ans_values()
        days = int(values.get("drift_every_days") or 0)
        if days <= 0 or AnsibleCfgMixin._ans_current or not shutil.which("ansible-playbook"):
            return
        last = self.db.one("SELECT started_at FROM ansible_jobs WHERE mode='check' AND actor='agendador' ORDER BY id DESC LIMIT 1")
        if last and time.time() - last["started_at"] < days * 86400:
            return
        if any(f["level"] == "error" for f in self.ansible_findings(values, self._ans_inventory(), self._ans_secrets())):
            return
        try:
            self.ansible_start({"username": "agendador", "role": "admin"}, {"mode": "check", "playbook": "site"})
        except Exception:  # noqa: BLE001
            pass

    ansible_runner = staticmethod(default_runner)
