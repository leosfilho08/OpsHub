"""Assistente de diagnóstico: lê o log do estágio que falhou, aponta a causa provável e sugere a correção.
Funciona sem IA (regras); uma IA opcional (ai.py) pode complementar, sempre com segredos removidos do log."""
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

GEMINI_DEFAULT_MODEL = "gemini-flash-latest"       # apelido do Google que sempre aponta para o Flash atual (plano gratuito)
GEMINI_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"]


def _gh_transport():
    from . import github as _g
    return _g.urllib_transport


# (id, estágios onde faz sentido ou None, regex, causa, [correções])
RULES = [
    ("no_dockerfile", ("preflight", "build"), r"Dockerfile n[ãa]o encontrado|failed to read dockerfile|unable to prepare context: .*Dockerfile|no such file or directory.*Dockerfile",
     "O repositório não tem o arquivo de build (Dockerfile) no caminho configurado, e o OpsHub não reconheceu a tecnologia para gerar um sozinho (ele reconhece Node.js, Python, Java, Go e sites estáticos).",
     ["Confira, em Configuração da aplicação, a pasta (contexto) e o nome do Dockerfile; repositórios com subpastas costumam precisar de ex.: `backend`.", "Se o projeto não tem Dockerfile, crie um na raiz (ou escolha um modelo na tela de criação da aplicação (ele sugere o Dockerfile)) e faça commit.", "Confirme que o commit que falhou é o esperado: o painel clona a branch configurada, não a sua pasta local."]),
    ("dockerhub_rate", None, r"toomanyrequests|pull rate limit|increase-rate-limit",
     "O Docker Hub recusou o download de uma imagem por limite de downloads: sem login, cada IP pode baixar 100 imagens a cada 6 horas, e deploys seguidos esgotam esse limite.",
     ["Em Configurações → Docker Hub, entre com uma conta gratuita (usuário e token de acesso): o limite passa a ser da conta e o login é usado em todo pipeline.", "Na mesma tela, deixe o espelho público ligado: quando o Docker Hub recusar, o OpsHub baixa a mesma imagem de mirror.gcr.io ou do ECR Public.", "O OpsHub reaproveita a cópia local da imagem base nos próximos deploys; depois do primeiro download bem-sucedido o limite deixa de ser problema.", "Sem login nem espelho, aguarde algumas horas e refaça o deploy."]),
    ("net_dns", None, r"Could not resolve (host|proxy)|Temporary failure in name resolution|Name or service not known|getaddrinfo (EAI_AGAIN|ENOTFOUND)|no such host|nodename nor servname|lookup [\w.-]+ on [\d.:]+: (no such host|server misbehaving)",
     "O servidor do OpsHub não conseguiu resolver um nome de rede (DNS): sem internet, DNS quebrado ou proxy errado.",
     ["Teste na máquina do painel: `getent hosts github.com` e `ping -c1 1.1.1.1`. Se o ping funciona e o nome não, o problema é o DNS.", "Veja o DNS em uso: `resolvectl status` e `cat /etc/resolv.conf`; tente 1.1.1.1 ou 8.8.8.8.", "Use o botão “Testar conexão do repositório” nesta página: ele mostra onde a rede falha."]),
    ("net_tls", None, r"SSL certificate problem|certificate verify failed|x509: certificate (signed by unknown|has expired|is not valid)|unable to get local issuer certificate|SSL_ERROR|TLS handshake (error|failure)",
     "Falha de certificado/TLS ao falar com o servidor (certificado desconhecido, vencido ou rede que intercepta HTTPS).",
     ["Confira a data e hora da máquina do painel (certificado “vencido” costuma ser relógio errado): `timedatectl`.", "Em rede de empresa/escola com inspeção de HTTPS, instale o certificado da rede: `sudo cp ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`.", "Nunca desligue a verificação (`sslVerify=false`): isso abre a porta para interceptação."]),
    ("net_timeout", None, r"Connection timed out|Operation timed out|timed out after|Failed to connect to [\w.-]+ port|Network is unreachable|No route to host|i/o timeout|Connection reset by peer|early EOF|RPC failed|The requested URL returned error: 5\d\d|TLS handshake timeout|HTTP/2 stream .* not closed cleanly",
     "A conexão com o servidor (Git, registry ou internet) demorou demais ou foi interrompida.",
     ["Costuma ser instabilidade passageira: refaça o deploy. O OpsHub já tenta de novo sozinho na etapa do código.", "Se repete: teste a rota com “Testar conexão do repositório” e veja firewall/proxy/VPN da máquina do painel.", "Em repositórios muito grandes use clone raso (shallow) ou aumente `http.lowSpeedTime`."]),
    ("git_branch", ("source",), r"Remote branch .* not found|couldn't find remote ref|fatal: invalid reference|pathspec .* did not match|origin/[\w./-]+' is not a commit|unknown revision",
     "A branch (ou commit) configurada não existe no repositório.",
     ["Abra Configuração e confira o nome da branch (maiúsculas importam; algumas contas usam “master” em vez de “main”).", "No repositório: `git branch -r` mostra as branches disponíveis.", "Se o deploy é de um commit específico, confira se ele não foi apagado por um force-push."]),
    ("git_rate", ("source", "ci"), r"rate limit|API rate|429|secondary rate", "O GitHub/GitLab limitou as requisições (rate limit).",
     ["Cadastre um token em GitHub e GitLab: com token o limite é muito maior.", "Espere alguns minutos e refaça; evite vários deploys simultâneos do mesmo repositório."]),
    ("docker_daemon", None, r"Cannot connect to the Docker daemon|permission denied while trying to connect to the (Docker|docker) daemon|docker: command not found|Is the docker daemon running",
     "O OpsHub não consegue falar com o Docker desta máquina.",
     ["Confira se o Docker está ativo: `systemctl status docker` (e `sudo systemctl start docker`).", "O usuário do painel precisa estar no grupo docker: `sudo usermod -aG docker terabits` e reiniciar o serviço.", "Veja Configurações → Motor de containers."]),
    ("secret_in_code", ("security", "scan"), r"possível segredo|possíveis? segredo", "O código contém algo que parece uma senha, chave ou token.",
     ["Remova o valor do código e do histórico do Git (git filter-repo) ou invalide a credencial.", "Cadastre o valor em Variáveis (marcado como segredo) e leia de process.env / os.environ.", "Troque a credencial: ela já esteve no repositório."]),
    ("sast_sca", ("scan",), r"SCA |SAST |CVE-|GHSA-|bloquead[oa]s? pela política",
     "A análise do código/dependências encontrou algo que a política bloqueia.", ["Abra o log do estágio 'Análise do código': cada item mostra arquivo, linha, regra e como corrigir.", "Atualize a dependência para a versão corrigida indicada.", "Se for falso positivo ou risco aceito, peça a um administrador uma exceção COM validade (DevSecOps → Exceções)."]),
    ("preflight_image", ("preflight",), r"imagem base .* indispon|manifest unknown|unauthorized|authentication required|login em .* falhou|registry",
     "Uma imagem do Dockerfile não pôde ser obtida ou o login no registry falhou (descoberto antes do build).", ["Cadastre/renove as credenciais do registry em DevSecOps → Registries e use 'Testar'.", "Confira o nome e a tag da imagem no FROM.", "Em registry privado, o usuário precisa de permissão de leitura (read:packages no GHCR)."]),
    ("integrity", ("candidate", "deploy"), r"integridade do artefato violada",
     "A imagem a publicar não é a que foi construída e atestada neste pipeline.", ["Não publique: alguém pode ter trocado a imagem no servidor ou alterado o registro do painel.", "Rode um novo deploy (rebuild) e confira a Auditoria.", "Se você rotacionou a chave mestra fora do painel, atestados antigos não validam: faça novo deploy."]),
    ("cve", ("security",), r"CRITICAL|vulnerabilidades? CRITICAL", "A imagem tem vulnerabilidade crítica conhecida (Trivy).",
     ["Atualize a imagem base (ex.: node:22-alpine mais recente) e as dependências.", "Rode `trivy image <imagem>` para ver qual pacote é o culpado.", "Se for falso positivo, desligue «CVE crítica bloqueia o deploy» só nesta aplicação: ela continua sendo avisada."]),
    ("dockerfile_copy", ("build",), r"COPY failed|file not found in build context|failed to compute cache key.*not found|no such file or directory.*COPY",
     "O Dockerfile copia um arquivo que não existe no contexto de build.", ["Confira o nome do arquivo e o caminho (maiúsculas/minúsculas importam).", "Veja se o arquivo não está no .dockerignore.", "Confira \"Pasta do código\" (context_dir) na configuração da pipeline."]),
    ("image_pull", ("build", "candidate", "deploy", "test"), r"pull access denied|manifest unknown|repository does not exist|toomanyrequests|not found: manifest",
     "Não foi possível baixar uma imagem (nome errado, privada ou limite do Docker Hub).", ["Confira o nome e a tag da imagem no Dockerfile e nas etapas de teste.", "Se for privada, faça `docker login` na máquina do painel.", "Se for limite de downloads, use um espelho (mirror) ou faça login no Docker Hub."]),
    ("test_cmd_path", ("test",), r"Cannot find module '(/[^']*/)?(test|tests|__tests__|spec)/?'",
     "O comando de teste aponta para uma PASTA, mas o Node 21+ trata esse argumento como um arquivo (não varre pastas): a dependência não está faltando.",
     ["Troque o comando de teste por `node --test` (sem argumento, ele acha os arquivos *.test.js e a pasta test/ sozinho) ou use um padrão: `node --test \"test/**/*.test.js\"`.", "Em Configurar pipeline (ou no terabits.toml, seção [test]) ajuste o campo `command`; o ajuste vale no próximo deploy."]),
    ("npm_install", ("build", "test"), r"npm ERR!|npm error|ERESOLVE|Cannot find module|MODULE_NOT_FOUND",
     "Falha ao instalar ou encontrar dependências do Node.", ["Rode `npm ci` localmente e confira se package-lock.json está commitado.", "Em ERESOLVE, alinhe as versões conflitantes (ou use --legacy-peer-deps conscientemente).", "Em Cannot find module, confirme se a dependência está em dependencies e não só em devDependencies."]),
    ("pip_install", ("build", "test"), r"No matching distribution|Could not find a version that satisfies|ModuleNotFoundError|ImportError",
     "Falha ao instalar ou importar dependências do Python.", ["Fixe versões no requirements.txt e confira o nome do pacote.", "Se o pacote compila código (psycopg2, lxml), use a versão -binary ou instale as bibliotecas de sistema no Dockerfile.", "Confira a versão do Python da imagem base."]),
    ("maven_gradle", ("build", "test"), r"BUILD FAILURE|COMPILATION ERROR|Could not resolve dependencies|Execution failed for task",
     "Falha de compilação ou de dependências Java (Maven/Gradle).", ["Rode o build local (mvn -B verify / ./gradlew build) para ver o primeiro erro.", "Confira a versão do JDK na imagem base e no pom.xml/build.gradle.", "Se faltam dependências, verifique acesso ao repositório Maven."]),
    ("test_failed", ("test",), r"testes falharam|\d+ (tests?|testes?) failed|FAIL |AssertionError|saiu com código [1-9]|failed, \d+ passed|Tests:\s+\d+ failed",
     "Um ou mais testes automatizados falharam.", ["Abra o log do estágio Testes e procure o primeiro teste vermelho.", "Rode o mesmo comando localmente na mesma imagem de testes.", "Se o teste depende de banco ou variável, configure-os no comando ou numa etapa extra."]),
    ("oom", ("candidate", "deploy", "smoke", "build"), r"OOMKilled|Killed|exit(ed)? (with )?(code )?137|out of memory|JavaScript heap out of memory|Cannot allocate memory",
     "O processo foi encerrado por falta de memória.", ["Aumente o limite em Publicação → Memória (ex.: de 512m para 1g).", "Procure vazamento de memória; em Node, ajuste --max-old-space-size.", "No build, libere memória do host ou reduza paralelismo."]),
    ("port_in_use", ("candidate", "deploy"), r"address already in use|EADDRINUSE|porta indisponível|port is already allocated|bind: address already in use",
     "A porta já está sendo usada por outro processo/container.", ["Veja a página Verificações (conflito de portas) e Containers para achar quem usa a porta.", "Pare o container que sobrou ou escolha outra porta."]),
    ("app_not_web", ("candidate", "deploy", "smoke"), r"EOFError|EOF when reading a line|Escolha uma op[cç][aã]o|Press (Enter|any key)|Digite |Enter your ",
     "Este programa parece ser de terminal (ele ficou esperando alguém digitar), não um site: por isso nunca respondeu ao health check.",
     ["Se ele não atende por HTTP, em Configuração mude o Tipo da aplicação para worker (fica rodando, sem porta) ou cron (roda numa agenda).", "Se deveria ser um site, o `CMD` do Dockerfile precisa iniciar o servidor web (ex.: flask/uvicorn/node server.js) e não o menu de terminal.", "Para só conferir que o código funciona, deixe os testes automáticos como critério e use o tipo worker."]),
    ("health_404", ("candidate", "deploy", "smoke"), r"está no ar, mas não tem a rota",
     "A aplicação subiu, mas o caminho do health check não existe nela.", ["Em Configuração, troque o caminho do health check por um que exista (/ serve para a maioria dos sites).", "Ou crie a rota na aplicação, respondendo 200 (ex.: GET /health)."]),
    ("wrong_port", ("candidate", "deploy", "smoke"), r"não ficou saudável|health check .* não ficou|sem resposta",
     "A aplicação subiu, mas não respondeu ao health check.", ["Confira se a porta do container (Publicação) é a mesma em que o app escuta.", "Confira se o app escuta em 0.0.0.0 e não só em 127.0.0.1.", "Confira o caminho do health check (ex.: /health) e se ele responde 200 sem login.", "Veja os logs do container no final deste estágio: costuma haver o erro de inicialização."]),
    ("db_conn", ("candidate", "deploy", "smoke", "release"), r"ECONNREFUSED|Connection refused|could not connect to server|password authentication failed|getaddrinfo ENOTFOUND|Can't connect to MySQL|no pg_hba",
     "A aplicação não conseguiu conectar a um serviço (banco/cache) na inicialização.", ["Vincule o banco à aplicação (aba Bancos) e confira o nome da variável (ex.: DATABASE_URL).", "Confirme que o container do banco está rodando (página Bancos de dados).", "Em senha incorreta, revele a URL do banco e compare com a variável da aplicação."]),
    ("missing_env", ("candidate", "deploy", "smoke", "release"), r"(is not set|is required|não definid[ao]|undefined variable|Missing required (env|environment)|KeyError: '[A-Z_]+')",
     "Falta uma variável de ambiente obrigatória.", ["Cadastre a variável na aba Variáveis (ou em Variáveis comuns).", "Compare com o .env.example do repositório."]),
    ("migration", ("release",), r"migra[cç][aã]o falhou|migration|relation .* already exists|duplicate column|Dirty database",
     "O comando de release (migração do banco) falhou.", ["Restaure o backup do banco (aba Backups) se a migração foi parcial.", "Rode a migração localmente contra uma cópia do banco para ver o erro.", "Corrija a migração e faça um novo deploy; a produção não foi alterada."]),
    ("git_auth", ("source",), r"Authentication failed|could not read Username|Permission denied \(publickey\)|Repository not found|403|fatal: repository",
     "O painel não conseguiu acessar o repositório.", ["Confira o endereço do repositório e a branch.", "Em repositório privado, informe um token com permissão de leitura (Configuração → token Git).", "Token expirado? Gere outro no GitHub ou GitLab."]),
    ("toml", ("source",), r"terabits\.toml|seção desconhecida|chave desconhecida", "O arquivo terabits.toml tem erro de formato.", ["Abra Configurar pipeline → Código da pipeline para validar o texto com os erros por linha."]),
    ("ci_gate", ("ci",), r"CI|checks|workflow", "O CI do GitHub/GitLab não ficou verde para este commit.", ["Abra o workflow (GitHub Actions) ou o pipeline (GitLab CI) e corrija o teste/lint que falhou.", "Se o CI é opcional para esta aplicação, desligue \"Exigir CI\"."]),
    ("approval", ("approval",), r"rejeitado|tempo de aprovação", "O deploy não foi aprovado a tempo (ou foi rejeitado).", ["Peça a um administrador para aprovar em Pipelines, e refaça o deploy."]),
    ("disk", ("build", "candidate", "deploy"), r"no space left on device", "Acabou o espaço em disco da máquina.", ["Libere espaço: `docker system prune -a --volumes` (cuidado: remove imagens não usadas).", "Veja Monitoramento → disco e reduza retenção de backups."]),
    ("perm", ("build", "candidate", "deploy", "test"), r"permission denied|EACCES", "Permissão negada dentro do container.", ["Ajuste dono/permissão no Dockerfile (chown) para o USER usado.", "Em volume montado, o usuário do container precisa poder escrever."]),
    ("canary", ("canary", "bluegreen"), r"taxa de erro|latência|canário|verde", "A nova versão apresentou erros ou lentidão durante a troca gradual de tráfego.", ["Veja os passos e métricas na aba do pipeline (Rollout).", "A produção seguiu na versão anterior. Corrija a causa e publique de novo.", "Se o limite está apertado demais, ajuste em Configurar pipeline → Estratégia."]),
]
# categoria e se vale tentar de novo sozinho (falha passageira)
META = {"no_dockerfile": ("configuração", False), "dockerhub_rate": ("limite do Docker Hub", False), "net_dns": ("rede", True), "net_tls": ("rede", False), "net_timeout": ("rede", True), "git_branch": ("repositório", False), "git_rate": ("repositório", True), "docker_daemon": ("infraestrutura", False),
        "secret_in_code": ("segurança", False), "sast_sca": ("segurança", False), "preflight_image": ("segurança", False), "integrity": ("segurança", False), "cve": ("segurança", False),
        "dockerfile_copy": ("build", False), "image_pull": ("rede", True), "npm_install": ("build", False), "test_cmd_path": ("testes", False), "pip_install": ("build", False), "maven_gradle": ("build", False),
        "test_failed": ("testes", False), "oom": ("recursos", False), "port_in_use": ("infraestrutura", False), "wrong_port": ("configuração", False), "app_not_web": ("configuração", False), "db_conn": ("configuração", False),
        "missing_env": ("configuração", False), "migration": ("banco de dados", False), "git_auth": ("repositório", False), "toml": ("configuração", False), "ci_gate": ("CI", False),
        "approval": ("aprovação", False), "disk": ("recursos", False), "perm": ("build", False), "canary": ("publicação", False)}
TRANSIENT_RX = re.compile("|".join(r[2] for r in RULES if META.get(r[0], ("", False))[1]), re.I)
STAGE_LABEL = {"source": "Código", "ci": "CI", "preflight": "Pré-verificação", "scan": "Análise do código", "test": "Testes", "build": "Build", "security": "Segurança", "approval": "Aprovação", "backup": "Backup",
               "release": "Release", "candidate": "Candidato", "deploy": "Deploy", "smoke": "Smoke test", "canary": "Canário", "bluegreen": "Blue/green"}
ERR_LINE = re.compile(r"✘|\b(error|erro|fatal|failed|falhou|exception|denied|refused|panic|traceback)\b", re.I)


def is_transient(text):
    """Falha de rede passageira (vale tentar de novo): DNS, timeout, reset, 5xx do servidor Git."""
    return bool(TRANSIENT_RX.search(text or ""))


def first_error(log, limit=220):
    """A linha que mais provavelmente é a causa: a primeira com cara de erro (senão, a última linha)."""
    lines = _lines(log)
    pick = next((ln for ln in lines if ERR_LINE.search(ln)), lines[-1] if lines else "")
    pick = re.sub(r"^\W*(erro inesperado:\s*)?(\w+Error:\s*)?", "", pick.strip())
    return redact(pick)[:limit]


def _net_refine(text, cause, fixes):
    """“Could not resolve host: X” com X diferente do endereço do repositório quase sempre é um PROXY configurado na máquina."""
    m = re.search(r"Could not resolve (?:host|proxy):?\s*([^\s'\"]+)", text, re.I)
    if not m:
        return cause, fixes
    shown = m.group(1).rstrip(".,;:")
    bad = shown.lower()
    urls = {h.lower() for h in re.findall(r"https?://(?:[^@/\s']*@)?([A-Za-z0-9.-]+)", text)}
    if urls and bad not in urls:
        return (f"O Git tentou falar com “{shown}”, que não é o servidor do repositório ({', '.join(sorted(urls))}): esse nome quase certamente é um PROXY configurado nesta máquina, e ele não resolve.",
                [f"Procure o proxy: `git config --global --get http.proxy`, `git config --system --get http.proxy` e `env | grep -i proxy`.", f"Se “{shown}” é um proxy antigo/errado, remova: `git config --global --unset http.proxy` e retire HTTP(S)_PROXY de /etc/environment e do serviço do painel (`systemctl edit terabits-panel`).",
                 "Se o proxy é necessário na sua rede, use o endereço correto dele (ou o IP) e ponha o domínio do repositório em NO_PROXY.", "Use “Testar conexão do repositório” nesta página para confirmar o que está respondendo."])
    return cause.replace("um nome de rede (DNS)", f"o nome “{shown}” (DNS)"), fixes

TAIL = 40


def _lines(text):
    return [ln for ln in (text or "").splitlines() if ln.strip()]


def analyze(stage, log, note=""):
    """Devolve {matched, stage, cause, fix[], evidence[], confidence, source:'rules'}; matched=None quando nenhuma regra serviu."""
    text = (log or "") + "\n" + (note or "")
    best = None
    for rid, stages, rx, cause, fixes in RULES:
        if stages and stage and stage not in stages and stage not in ("",):
            # regras de outro estágio só valem se o texto for muito específico (e não for regra genérica)
            if rid in ("wrong_port", "app_not_web", "ci_gate", "approval", "canary", "toml", "git_auth", "migration"):
                continue
        m = re.search(rx, text, re.I)
        if not m:
            continue
        score = 2 if (not stages or stage in stages) else 1
        if best is None or score > best[0]:
            best = (score, rid, cause, fixes, m)
        if score == 2 and rid not in ("wrong_port",):
            break
    ev_src = _lines(log)
    if best:
        _, rid, cause, fixes, m = best
        if rid == "net_dns":
            cause, fixes = _net_refine(text, cause, fixes)
        pat = re.compile(RULES[[r[0] for r in RULES].index(rid)][2], re.I)
        ev = [redact(ln.strip())[:240] for ln in ev_src if pat.search(ln)][:4] or [redact(ln.strip())[:240] for ln in ev_src[-3:]]
        cat, transient = META.get(rid, ("outro", False))
        return {"matched": rid, "stage": stage, "cause": cause, "fix": fixes, "evidence": ev, "confidence": "alta" if best[0] == 2 else "média", "source": "rules", "category": cat, "transient": transient,
                "summary": f"{STAGE_LABEL.get(stage, stage or 'Pipeline')} falhou: {cause}"[:300], "first_error": first_error(log)}
    return {"matched": None, "stage": stage, "category": "outro", "transient": False, "first_error": first_error(log),
            "summary": f"{STAGE_LABEL.get(stage, stage or 'Pipeline')} falhou" + (f": {first_error(log)}" if first_error(log) else "; não encontrei a linha do erro no log."),
            "cause": "Não reconheci este erro automaticamente; a linha que parece ser a causa está em destaque abaixo.", "evidence": [redact(ln.strip())[:240] for ln in ev_src[-TAIL // 8:]],
            "fix": ["Leia as últimas linhas do estágio que falhou: a causa quase sempre está na primeira linha de erro.", "Rode o mesmo comando localmente (mesma imagem) para reproduzir.", "Se tiver IA configurada em Configurações → Assistente, peça ajuda lá."], "confidence": "baixa", "source": "rules"}


_SECRET_RX = [
    (re.compile(r"(?i)\b(gh[pousr]_[A-Za-z0-9]{20,})"), "[TOKEN-GITHUB]"),
    (re.compile(r"\b(gl(?:pat|dt|rt|oas|ft|cbt|imt)-[A-Za-z0-9_-]{20,})"), "[TOKEN-GITLAB]"),
    (re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), "[CHAVE-AWS]"),
    (re.compile(r"(?i)(bearer|token|authorization)[\s:=]+[A-Za-z0-9._~+/=-]{12,}"), r"\1 [REMOVIDO]"),
    (re.compile(r"(?i)\b([A-Z0-9_]*(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|CREDENTIAL)[A-Z0-9_]*)\s*[=:]\s*\S+"), r"\1=[REMOVIDO]"),
    (re.compile(r"(?i)((?:postgres|postgresql|mysql|redis|mongodb|amqp|https?)://[^:/\s]+):[^@\s]+@"), r"\1:[REMOVIDO]@"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[CHAVE-PRIVADA]"),
    (re.compile(r"\b[A-Fa-f0-9]{40,}\b"), "[HASH-LONGO]"),
]


_PORT_WARN = re.compile(r"a porta configurada \((\d+)\) n[ãa]o est[áa] no EXPOSE do Dockerfile \(([\d, ]+)\)")
_SECRET_FOUND = re.compile(r"possível segredo: (.+?) — (\S+)")
_HISTORY_FOUND = re.compile(r"segredo no HISTÓRICO do Git: (.+?) — (\S+) \(commit (\w+)\)")


def refine(r, preflight_log="", scan_log=""):
    """Troca a explicação genérica por uma específica quando um estágio anterior já mostrava o motivo (porta errada, app que não é site, segredo)."""
    m = r.get("matched")
    if m in ("wrong_port", "app_not_web") and _PORT_WARN.search(preflight_log or ""):
        cfg, exp = _PORT_WARN.search(preflight_log).groups()
        exp = ", ".join(x.strip() for x in exp.split(",") if x.strip())
        r.update(matched="wrong_port", category="configuração", confidence="alta",
                 cause=f"A porta está errada: a aplicação está configurada na porta {cfg}, mas o Dockerfile dela expõe a porta {exp}. O painel tentou falar na {cfg} e ninguém respondeu.",
                 fix=[f"Em Configuração da aplicação → Publicação, troque a porta do container de {cfg} para {exp.split(',')[0]} e clique em Deploy agora."] + [f for f in r["fix"] if "porta do container" not in f])
        r["summary"] = f"{STAGE_LABEL.get(r.get('stage'), 'Pipeline')} falhou: porta configurada ({cfg}) diferente da porta do Dockerfile ({exp})"
        r.setdefault("evidence", []).insert(0, f"Pré-verificação já avisou: porta configurada {cfg}, Dockerfile expõe {exp}")
    if m == "secret_in_code":
        hit = _SECRET_FOUND.search(scan_log or "")
        hist = _HISTORY_FOUND.search(scan_log or "")
        if hit:
            what, where = hit.groups()
            r["cause"] = f"O código tem «{what}» em {where}. O OpsHub bloqueia o deploy para a senha não ir parar em produção."
            fixes = [f"Abra {where.split(':')[0]}" + (f" na linha {where.split(':')[1]}" if ":" in where else "") + " e troque o valor fixo por uma variável de ambiente."]
            if where.split(":")[0].startswith(("test", "tests", "spec")) or "/test" in where:
                fixes.append("Se for só uma senha de teste inventada, peça a um administrador uma exceção com validade em DevSecOps → Exceções.")
            if hist:
                fixes.append(f"Esse valor também está no histórico do Git (commit {hist.group(3)[:7]}): se era uma senha de verdade, troque-a; se era de teste, nada vazou.")
            r["fix"] = fixes + [f for f in r["fix"] if "Cadastre o valor" in f]
            r["summary"] = f"{STAGE_LABEL.get(r.get('stage'), 'Pipeline')} falhou: segredo no código ({where})"
    return r


def redact(text):
    for rx, rep in _SECRET_RX:
        text = rx.sub(rep, text)
    return text


def mask_proxy(v):
    """Esconde usuário e senha de uma URL de proxy (user:senha@host → ***@host)."""
    return re.sub(r"//[^/@\s]*@", "//***@", v or "")


def repo_host(url):
    """(host, porta) a testar para um endereço de repositório (https:// ou git@host:caminho). None se não for um nome de rede válido."""
    url = (url or "").strip()
    m = re.match(r"^[\w.-]+@([A-Za-z0-9.-]+):", url)
    if m:
        host, port = m.group(1), 22
    else:
        u = urlsplit(url)
        host, port = u.hostname or "", (u.port or (443 if u.scheme == "https" else 80))
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", host or "") or ".." in host:
        return None
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            return None
    except ValueError:
        pass
    return host, int(port)


def _with_timeout(fn, seconds):
    out = {}

    def run():
        try:
            out["r"] = fn()
        except Exception as e:  # noqa: BLE001
            out["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError("sem resposta")
    if "e" in out:
        raise out["e"]
    return out.get("r")


class DiagnoseMixin:
    ai_transport = None

    # ------------------------------------------------------------------ teste de conexão do repositório (mostra ONDE a rede falha)
    @staticmethod
    def _net_resolve(host):
        return sorted({a[4][0] for a in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})

    @staticmethod
    def _net_connect(host, port):
        with socket.create_connection((host, port), timeout=4):
            return True

    @staticmethod
    def _net_proxies():
        """Proxies que o Git/curl desta máquina usariam: variáveis de ambiente e git config (credenciais mascaradas)."""
        out = []
        for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            if os.environ.get(k):
                out.append({"source": f"variável {k}", "value": mask_proxy(os.environ[k]), "raw": os.environ[k]})
        try:
            r = subprocess.run(["git", "config", "--get-regexp", r"^https?\.(.*\.)?proxy$"], capture_output=True, text=True, timeout=5,
                               env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "/tmp"), "GIT_TERMINAL_PROMPT": "0"})
            for ln in r.stdout.splitlines():
                key, _, val = ln.partition(" ")
                out.append({"source": f"git config {key}", "value": mask_proxy(val), "raw": val})
        except Exception:  # noqa: BLE001
            pass
        return out

    def net_check(self, actor, app_id):
        self.require(actor, "dev")
        a = self.db.one("SELECT name, repo_url FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        target = repo_host(a["repo_url"])
        if not target:
            raise self.Error("o endereço do repositório não é um servidor de rede testável (repositório local ou inválido)", 400)
        host, port = target
        steps, advice = [], []

        def step(id_, label, fn):
            try:
                r = _with_timeout(fn, 6)
                steps.append({"id": id_, "label": label, "ok": True, "detail": ", ".join(r[:3]) if isinstance(r, list) else "ok"})
                return True
            except Exception as e:  # noqa: BLE001
                steps.append({"id": id_, "label": label, "ok": False, "detail": f"{type(e).__name__}: {str(e)[:120]}"})
                return False
        dns = step("dns", f"Resolver o nome {host} (DNS)", lambda: self._net_resolve(host))
        tcp = step("tcp", f"Conectar em {host}:{port}", lambda: self._net_connect(host, port)) if dns else False
        if not dns:
            steps.append({"id": "tcp", "label": f"Conectar em {host}:{port}", "ok": False, "detail": "não testado (DNS falhou)"})
        net = step("internet", "Internet sem DNS (1.1.1.1:443)", lambda: self._net_connect("1.1.1.1", 443))
        proxies = []
        for p in self._net_proxies():
            ph = urlsplit(p["raw"] if "://" in p["raw"] else "http://" + p["raw"]).hostname or ""
            ok = None
            if ph:
                try:
                    _with_timeout(lambda ph=ph: self._net_resolve(ph), 6)
                    ok = True
                except Exception:  # noqa: BLE001
                    ok = False
            proxies.append({"source": p["source"], "value": p["value"], "host": ph, "resolves": ok})
        bad_proxy = [p for p in proxies if p["resolves"] is False]
        if bad_proxy:
            verdict = f"Há um proxy configurado cujo nome não resolve: {bad_proxy[0]['host']} ({bad_proxy[0]['source']}). É a causa mais provável."
            advice = [f"Remova ou corrija: {bad_proxy[0]['source']}.", "Para o Git: `git config --global --unset http.proxy` (e https.proxy).", "Para o serviço do painel: `sudo systemctl edit terabits-panel` e tire HTTP(S)_PROXY; reinicie."]
        elif not dns and net:
            verdict = "Há internet, mas o DNS desta máquina não resolve nomes."
            advice = ["Veja `resolvectl status` e `cat /etc/resolv.conf`; teste outro DNS (1.1.1.1 ou 8.8.8.8).", "Em WSL/VPN, o DNS costuma ser a causa: reinicie a rede ou ajuste /etc/wsl.conf."]
        elif not net:
            verdict = "Esta máquina parece estar sem acesso à internet (nem por IP)."
            advice = ["Confira cabo/Wi-Fi/VPN e o firewall de saída da rede.", "Em rede de escola/empresa, o acesso externo pode exigir proxy: configure-o corretamente."]
        elif dns and not tcp:
            verdict = f"O nome resolve, mas a porta {port} de {host} não abre (firewall, bloqueio ou serviço fora do ar)."
            advice = ["Teste de outra rede; verifique o status do GitHub/GitLab.", "Firewalls de saída precisam liberar a porta " + str(port) + "."]
        else:
            verdict = "A rede está normal agora. A falha foi passageira ou já foi corrigida: refaça o deploy."
            advice = ["Clique em “Deploy agora” para tentar de novo."]
        self.db.audit(actor["username"], "diagnostico.rede", a["name"], verdict[:200])
        return {"host": host, "port": port, "steps": steps, "proxies": proxies, "verdict": verdict, "advice": advice}

    def diagnosis_for(self, dep_id, refresh=False):
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise self.Error("deploy não encontrado", 404)
        if d["status"] not in ("failed", "check_failed"):
            return None
        if d["diagnosis"] and not refresh:
            return json.loads(d["diagnosis"])
        r = self._compute_diagnosis(d)
        self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(r), dep_id))
        return r

    def _compute_diagnosis(self, d):
        st = self.db.one("SELECT name,log FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (d["id"],))
        name, log = (st["name"], st["log"]) if st else ("", "")
        r = analyze(name, log, d.get("note") or "")
        pf = self.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='preflight'", (d["id"],))
        sc = self.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='scan'", (d["id"],))
        r = refine(r, (pf or {}).get("log") or "", (sc or {}).get("log") or "")
        prev = self.db.one("SELECT id FROM deployments WHERE app_id=? AND id<? AND status='success' AND trigger NOT IN ('rollback','scale','check') ORDER BY id DESC LIMIT 1", (d["app_id"], d["id"]))
        if prev:
            r["last_good"] = prev["id"]
            if d["commit_sha"]:
                r["hint"] = f"A última versão que funcionou foi o pipeline #{prev['id']}; o que mudou desde então está nos commits de {d['commit_sha'][:7]}."
        return r

    # ------------------------------------------------------------------ IA opcional
    AI_PROVIDERS = [{"id": "none", "label": "Desligada (somente regras)"},
                    {"id": "gemini", "label": "Google Gemini (AI Studio, tem plano gratuito)", "default_model": GEMINI_DEFAULT_MODEL,
                     "models": GEMINI_MODELS, "key_url": "https://aistudio.google.com/app/apikey"},
                    {"id": "anthropic", "label": "Anthropic (Claude)"},
                    {"id": "openai", "label": "Compatível com OpenAI (OpenAI, Ollama, vLLM, LM Studio…)"}]

    def ai_settings(self, actor=None):
        g = self.db.setting
        k = g("ai_key")
        wait = max(0, int(self._ai_cooldown() - time.time()))
        return {"provider": g("ai_provider") or "none", "model": g("ai_model"), "url": g("ai_url"), "has_key": bool(k), "key_hint": ("…" + k[-4:]) if k else "", "auto": g("ai_auto") == "1",
                "last_test": json.loads(g("ai_last_test") or "null"), "limited_for": wait, "providers": self.AI_PROVIDERS}

    def _ai_cooldown(self):
        return getattr(self, "_ai_limited_until", 0)

    def ai_configure(self, actor, d):
        self.require(actor, "admin")
        prov = str(d.get("provider", "none"))
        if prov not in ("none", "anthropic", "openai", "gemini"):
            raise self.Error("provedor inválido")
        url = str(d.get("url", "")).strip()
        if url and not re.match(r"^https?://[^\s]+$", url):
            raise self.Error("URL inválida")
        model = str(d.get("model", "")).strip()[:100] or (GEMINI_DEFAULT_MODEL if prov == "gemini" else "")
        if prov != "none" and not model:
            raise self.Error("informe o modelo")
        if prov == "gemini" and not re.fullmatch(r"(models/)?[a-z0-9][a-z0-9.\-]{1,80}", model):
            raise self.Error("modelo inválido (ex.: gemini-flash-latest)")
        key = str(d.get("key") or "").strip()
        if key and key != "••••" and (len(key) > 300 or re.search(r"\s", key)):
            raise self.Error("chave inválida (sem espaços nem quebras de linha)")
        if prov == "gemini" and not key and not self.db.setting("ai_key"):
            raise self.Error("cole a chave de API do Google AI Studio")
        if prov != (self.db.setting("ai_provider") or "none"):
            self.db.set_setting("ai_last_test", "")
        self.db.set_setting("ai_provider", prov)
        self.db.set_setting("ai_model", model.removeprefix("models/"))
        self.db.set_setting("ai_url", url)
        self.db.set_setting("ai_auto", "1" if d.get("auto") else "0")
        if key and key != "••••":
            self.db.set_setting("ai_key", key)
        if d.get("clear_key"):
            self.db.set_setting("ai_key", "")
        self._ai_limited_until = 0
        self.db.audit(actor["username"], "ia.configurada", prov, model)      # nunca a chave
        return self.ai_settings()

    def _gemini_base(self):
        return (self.db.setting("ai_url") or "https://generativelanguage.googleapis.com").rstrip("/")

    def _gemini_error(self, status, text, headers=None):
        """Erro do Gemini em português, sem nunca repetir a chave."""
        try:
            err = json.loads(text).get("error", {})
        except (ValueError, AttributeError):
            err = {}
        msg, reason = str(err.get("message", ""))[:200], json.dumps(err.get("details", ""))
        if status == 0:
            return self.Error("sem conexão com a API do Gemini (rede, DNS ou proxy desta máquina)", 502)
        if status == 429:
            m = re.search(r'"retryDelay":\s*"(\d+)', reason)
            wait = int(m.group(1)) if m else 60
            self._ai_limited_until = time.time() + min(wait, 3600)
            daily = "PerDay" in reason or "per day" in msg.lower()
            return self.Error(("limite diário do plano gratuito do Gemini atingido; volta a funcionar amanhã (o contador zera à meia-noite do Pacífico)"
                               if daily else f"limite do plano gratuito do Gemini (requisições por minuto); tente de novo em {wait} s"), 429, {"retry_in": wait})
        if status == 400 and ("API_KEY_INVALID" in reason or "API key not valid" in msg):
            return self.Error("a chave de API do Gemini é inválida: gere outra em aistudio.google.com/app/apikey", 400)
        if status in (401, 403):
            return self.Error("a chave não tem permissão para a API do Gemini (confira se a Generative Language API está ativa no projeto da chave)", 403)
        if status == 404:
            return self.Error(f"modelo {self.db.setting('ai_model')} não encontrado: use “Testar conexão” para ver os modelos disponíveis", 404)
        if status >= 500:
            return self.Error(f"o Gemini está instável agora ({status}); tente em alguns minutos", 502)
        return self.Error(f"o Gemini respondeu {status}: {msg or 'erro'}", 502)

    def _gemini_generate(self, system, prompt, max_tokens=700):
        tr = self.ai_transport or _gh_transport()
        model = self.db.setting("ai_model") or GEMINI_DEFAULT_MODEL
        endpoint = f"{self._gemini_base()}/v1beta/models/{model}:generateContent"
        headers = {"content-type": "application/json", "x-goog-api-key": self.db.setting("ai_key")}      # chave no cabeçalho, nunca na URL
        body = json.dumps({"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                           "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.2}}).encode()
        for attempt in (1, 2):
            status, text, hdrs = tr("POST", endpoint, headers, body, timeout=45)
            if status in (500, 502, 503, 504) and attempt == 1:
                time.sleep(2)
                continue
            break
        if status != 200:
            raise self._gemini_error(status, text, hdrs)
        try:
            data = json.loads(text)
            cand = (data.get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])).strip()
        except (ValueError, AttributeError, IndexError):
            raise self.Error("resposta inesperada do Gemini", 502) from None
        if not out:
            why = cand.get("finishReason") or (data.get("promptFeedback") or {}).get("blockReason") or "vazia"
            raise self.Error(f"o Gemini não devolveu texto (motivo: {why})", 502)
        return out

    def ai_test(self, actor):
        """“Testar conexão”: lista os modelos que a chave enxerga e faz uma pergunta mínima ao modelo escolhido."""
        self.require(actor, "admin")
        g = self.db.setting
        prov = g("ai_provider") or "none"
        if prov == "none":
            raise self.Error("escolha um provedor e salve antes de testar", 409)
        t0 = time.time()
        res = {"provider": prov, "model": g("ai_model"), "ok": False, "models": [], "at": t0}
        try:
            if prov == "gemini":
                tr = self.ai_transport or _gh_transport()
                status, text, hdrs = tr("GET", f"{self._gemini_base()}/v1beta/models?pageSize=200", {"x-goog-api-key": g("ai_key")}, None, timeout=20)
                if status != 200:
                    raise self._gemini_error(status, text, hdrs)
                ms = [m.get("name", "").removeprefix("models/") for m in json.loads(text).get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
                res["models"] = sorted(m for m in ms if m.startswith("gemini"))[:60]
            answer = self.ai_complete("Responda só com a palavra pedida.", "Responda apenas: ok", max_tokens=20)
            res.update(ok=True, answer=answer[:40], detail="conexão ok: o modelo respondeu")
        except self.Error as e:
            res.update(detail=str(e), status=e.status, **({"retry_in": e.extra["retry_in"]} if e.extra.get("retry_in") else {}))
        res["latency_ms"] = int((time.time() - t0) * 1000)
        self.db.set_setting("ai_last_test", json.dumps({k: res[k] for k in ("ok", "detail", "at", "model", "latency_ms", "models")}))
        self.db.audit(actor["username"], "ia.testada", prov, "ok" if res["ok"] else res["detail"][:150])
        return res

    def ai_complete(self, system, prompt, max_tokens=700):
        """Chamada genérica ao provedor configurado. Levanta Error se não houver IA configurada."""
        g = self.db.setting
        prov, model, key, url = g("ai_provider") or "none", g("ai_model"), g("ai_key"), g("ai_url")
        if prov == "none":
            raise self.Error("a IA não está configurada (Configurações → Assistente de IA)", 409)
        wait = int(self._ai_cooldown() - time.time())
        if wait > 0:
            raise self.Error(f"a IA está no limite de uso do plano; tente de novo em {wait} s", 429, {"retry_in": wait})
        if prov == "gemini":
            return self._gemini_generate(system, prompt, max_tokens)
        tr = self.ai_transport or _gh_transport()
        if prov == "anthropic":
            endpoint = (url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]}
        else:
            endpoint = (url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            headers = {"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})}
            body = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        status, text, _ = tr("POST", endpoint, headers, json.dumps(body).encode())
        if status == 429:
            self._ai_limited_until = time.time() + 60
            raise self.Error("a IA recusou por limite de uso (429); tente de novo em 1 minuto", 429, {"retry_in": 60})
        if status != 200:
            raise self.Error(f"a IA respondeu {status}", 502)
        try:
            data = json.loads(text)
            return (data["content"][0]["text"] if prov == "anthropic" else data["choices"][0]["message"]["content"]).strip()
        except (ValueError, KeyError, IndexError):
            raise self.Error("resposta inesperada da IA", 502) from None

    def ai_auto_explain(self, dep_id):
        """“Analisar sozinha toda falha”: roda em segundo plano e nunca derruba o pipeline (sem IA, limite atingido etc.)."""
        g = self.db.setting
        if g("ai_auto") != "1" or (g("ai_provider") or "none") == "none" or self._ai_cooldown() > time.time():
            return None

        def job():
            try:
                self.ai_explain({"username": "sistema", "role": "admin", "id": 0}, dep_id)
            except Exception:  # noqa: BLE001
                pass
        t = threading.Thread(target=job, daemon=True, name=f"ia-{dep_id}")
        t.start()
        return t

    def ai_explain(self, actor, dep_id):
        self.require(actor, "dev")
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        diag = self.diagnosis_for(dep_id)
        if not diag:
            raise self.Error("este pipeline não falhou", 409)
        st = self.db.one("SELECT name,log FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (dep_id,))
        log = redact("\n".join(_lines(st["log"] if st else "")[-60:]))[-5000:]
        prompt = (f"Estágio que falhou: {diag['stage'] or '?'}\nHipótese das regras: {diag['cause']}\nLog (segredos removidos):\n{log}\n\n"
                  "Explique em português, em até 8 linhas, a causa mais provável e os passos exatos para corrigir.")
        out = self.ai_complete("Você é um engenheiro DevOps que diagnostica falhas de pipeline de deploy. Seja direto e prático. Nunca peça segredos.", prompt)
        diag["ai"] = {"text": out, "model": self.db.setting("ai_model"), "redacted": True}
        self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(diag), dep_id))
        self.db.audit(actor["username"], "ia.diagnostico", f"#{dep_id}", self.db.setting("ai_provider"))
        return diag
