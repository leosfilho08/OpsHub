"""O que dá para configurar no Ansible pela tela: seções, campos, segredos, modelos prontos e a validação de cada valor."""
import ipaddress
import json
import re
from typing import Any

TAGS = ["common", "docker", "panel", "caddy", "monitoring", "backup", "registry", "worker", "k3s", "register"]
GROUPS = [("control", "Controle (Opsteira)"), ("workers", "Aplicação (workers)"), ("k3s_server", "Kubernetes: servidor"), ("k3s_agents", "Kubernetes: agentes")]
HOST_RX = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
NAME_RX = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
USER_RX = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
PORT_RX = re.compile(r"^\d{1,5}(:\d{1,5})?$")
SECRET_CHARS = re.compile(r"^[A-Za-z0-9!@#%^&*()_+=\-\[\]:;,.<>?/~|]+$")      # sem aspas, $, `, \, { } e espaço: seguro em shell, systemd e Jinja


def F(key, label, typ, default, help_="", **kw) -> dict[str, Any]:
    return {"key": key, "label": label, "type": typ, "default": default, "help": help_, **kw}


# ---------------------------------------------------------------- catálogo (fonte da verdade das variáveis dos papéis)
SECTIONS: list[dict[str, Any]] = [
    {"id": "geral", "title": "Geral e rede", "icon": "globe", "tags": ["common"],
     "desc": "Quem pode entrar por SSH e quais portas ficam abertas ao mundo.", "fields": [
         F("admin_cidr", "IP/rede do administrador (SSH)", "cidr", "", "Seu IP/32 ou a faixa da VPN. É o único lugar de onde o SSH é aceito. Obrigatório.", required=True, placeholder="203.0.113.7/32"),
         F("allow_open_ssh", "Permitir SSH aberto ao mundo", "bool", False, "Só para laboratório. Em produção deixe desligado.", danger=True),
         F("timezone", "Fuso horário dos servidores", "text", "America/Recife", pattern=r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+){0,2}$", patmsg="ex.: America/Recife"),
         F("deploy_user", "Usuário de publicação nos workers", "text", "deploy", "Usuário que o painel usa por SSH para rodar o Docker.", pattern=USER_RX.pattern, patmsg="minúsculas, números, - e _"),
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
    {"id": "painel", "title": "Opsteira (painel)", "icon": "panel", "tags": ["panel"],
     "desc": "De onde vem o código, em qual porta roda e como economiza recursos.", "fields": [
         F("panel_repo_url", "Repositório do código", "text", "", "Vazio = o mesmo repositório de onde este painel foi instalado.", pattern=r"^(https://[A-Za-z0-9.-]+(:\d+)?/[A-Za-z0-9._/-]+)?$", patmsg="URL https do Git"),
         F("panel_repo_version", "Versão (tag ou commit)", "text", "develop", "Em produção fixe uma tag ou commit; uma branch muda a cada push.", pattern=r"^[A-Za-z0-9._/-]{1,100}$", patmsg="tag, branch ou commit"),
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
         F("caddy_domain", "Domínio", "text", "", pattern=r"^([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$", patmsg="ex.: opsteira.suaempresa.com.br", requires=("caddy_enabled", True), placeholder="opsteira.suaempresa.com.br"),
         F("caddy_email", "E-mail do certificado", "text", "", pattern=r"^([^@\s{}'\"$`\\]+@[^@\s{}'\"$`\\]+\.[^@\s{}'\"$`\\]+)?$", patmsg="e-mail válido", requires=("caddy_enabled", True)),
         F("caddy_hsts", "Cabeçalho HSTS", "bool", True, requires=("caddy_enabled", True))]},
    {"id": "registry", "title": "Registry de imagens", "icon": "archive", "tags": ["registry"],
     "desc": "Registry próprio (com senha) no servidor de controle: cache de build entre pipelines e imagens sem depender do Docker Hub.", "fields": [
         F("registry_enabled", "Instalar o registry", "bool", False),
         F("registry_bind", "Endereço de escuta", "text", "127.0.0.1", "127.0.0.1 = só neste servidor (recomendado). Para outros servidores use o proxy HTTPS ou túnel SSH.", pattern=r"^(\d{1,3}\.){3}\d{1,3}$", patmsg="IPv4, ex.: 127.0.0.1", requires=("registry_enabled", True)),
         F("registry_port", "Porta", "int", 5000, min=1024, max=65535, requires=("registry_enabled", True)),
         F("registry_user", "Usuário", "text", "opsteira", pattern=r"^[a-zA-Z0-9_.-]{3,32}$", patmsg="3 a 32 caracteres", requires=("registry_enabled", True))]},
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
     "desc": "Cluster Kubernetes leve como destino de publicação. Defina os servidores no bloco Servidores.", "fields": [
         F("k3s_enabled", "Instalar o k3s", "bool", False),
         F("k3s_version", "Versão do k3s", "text", "", "Vazio = canal estável. Ex.: v1.31.4+k3s1", pattern=r"^(v\d+\.\d+\.\d+\+k3s\d+)?$", patmsg="ex.: v1.31.4+k3s1", requires=("k3s_enabled", True)),
         F("k3s_disable_traefik", "Desligar o Traefik embutido", "bool", True, "A Opsteira publica as aplicações pelo próprio proxy.", requires=("k3s_enabled", True))]},
    {"id": "execucao", "title": "Execução", "icon": "play", "tags": [],
     "desc": "Como o painel roda o Ansible: chave SSH, segurança do primeiro contato, ordem nos workers e verificação automática de desvios.", "fields": [
         F("ssh_key_path", "Chave SSH do painel (caminho)", "text", "", "O painel não guarda a chave, só o caminho no servidor dele. Vazio = ~/.ssh/id_ed25519 do usuário do painel.", pattern=r"^(/[A-Za-z0-9._ -]+){0,10}$", patmsg="caminho absoluto", panel_only=True),
         F("ssh_host_key_policy", "Primeira conexão a um servidor novo", "choice", "accept-new", "accept-new aceita a chave na primeira vez e recusa se ela mudar. yes exige que já esteja no known_hosts.", choices=[("accept-new", "Aceitar na 1ª vez (recomendado)"), ("yes", "Exigir known_hosts prévio")], panel_only=True),
         F("workers_serial", "Workers atualizados por vez", "int", 1, "1 = um de cada vez: se algo falhar, os outros continuam no ar.", min=1, max=50),
         F("workers_max_fail_percentage", "Parar se falhar mais de (%)", "int", 0, min=0, max=100),
         F("drift_every_days", "Verificar desvios automaticamente a cada (dias)", "int", 0, "Roda a simulação (--check) sozinha e alerta se algum servidor saiu do estado desejado. 0 desliga.", min=0, max=90, panel_only=True),
         F("run_timeout_minutes", "Tempo máximo de uma execução (min)", "int", 45, min=5, max=240, panel_only=True)]},
]
SECRETS: list[dict[str, Any]] = [
    {"key": "panel_admin_password", "label": "Senha do administrador da Opsteira", "section": "painel", "min": 10, "required": True, "help": "10+ caracteres com maiúscula, minúscula e número.", "complex": True},
    {"key": "panel_repo_token", "label": "Token do repositório do painel (se for privado)", "section": "painel", "min": 0, "required": False, "help": "Token do GitHub ou GitLab com leitura do código. Vai só na hora de baixar; não fica gravado no servidor."},
    {"key": "panel_api_token", "label": "Token de API do painel (opcional)", "section": "painel", "min": 20, "required": False, "help": "Para cadastrar os workers sem usar a senha do admin. Crie em Configurações, Minha conta."},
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


def clean_host(h) -> dict[str, Any]:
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


def _yaml_scalar(v) -> str:
    return json.dumps(v, ensure_ascii=False)        # JSON é YAML válido: strings sempre entre aspas, sem surpresas ("no", "1e3"...)


def to_yaml(d, indent=0) -> str:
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
