"""Assistente de diagnóstico: lê o log do estágio que falhou, aponta a causa provável e sugere a correção.
Funciona sem IA (regras); uma IA opcional (assistant.py) pode complementar, sempre com segredos removidos do log."""
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .area import Area
from . import legacy


def own_service():
    """Nome do serviço do systemd em que o painel está rodando (o de fábrica, se ele não roda como serviço)."""
    try:
        m = re.search(r"/system\.slice/([\w-]+-panel)\.service", Path("/proc/self/cgroup").read_text())
    except OSError:
        m = None
    return m[1] if m else "opsteira-panel"


# (id, estágios onde faz sentido ou None, regex, causa, [correções])
RULES = [
    ("not_linux", ("preflight",), r"não roda em container Linux: ", "Este projeto não roda em container Linux.",
     ["Siga o caminho indicado acima, envie o commit e publique de novo.", "Se o projeto roda em Linux e o painel se enganou, acrescente um Dockerfile ao repositório: ele sempre vale no lugar do reconhecimento."]),
    ("no_dockerfile", ("preflight", "build"), r"Dockerfile n[ãa]o encontrado|failed to read dockerfile|unable to prepare context: .*Dockerfile|no such file or directory.*Dockerfile",
     "O repositório não tem o arquivo de build (Dockerfile) no caminho configurado, e a Opsteira não reconheceu a tecnologia para gerar um sozinha (ela reconhece Node.js, Python, Java, Go, .NET, PHP, Ruby, Rust, C, C++, programas prontos para Linux e sites estáticos).",
     ["Confira, em Configuração da aplicação, a pasta (contexto) e o nome do Dockerfile; repositórios com subpastas costumam precisar de ex.: `backend`.", "Se a linguagem é outra, um administrador pode cadastrá-la em Pipeline padrão, Linguagens, e publicar de novo.", "Se o projeto não tem Dockerfile, crie um na raiz (ou escolha um modelo na tela de criação da aplicação (ele sugere o Dockerfile)) e faça commit.", "Confirme que o commit que falhou é o esperado: o painel clona a branch configurada, não a sua pasta local."]),
    ("disk", ("preflight", "build", "test", "candidate", "deploy", "backup"), r"no space left on device|ENOSPC|pouco espaço em disco", "Acabou o espaço em disco da máquina.",
     ["Em Containers, use a limpeza de imagens e do cache de build que ninguém usa.", "Veja em Monitoramento o que ocupa o disco e reduza a guarda de backups e logs.", "Se o projeto é grande, aumente o disco do servidor."]),
    ("dockerhub_rate", None, r"toomanyrequests|pull rate limit|increase-rate-limit",
     "O Docker Hub recusou o download de uma imagem por limite de downloads: sem login, cada IP pode baixar 100 imagens a cada 6 horas, e publicações seguidas esgotam esse limite.",
     ["Em Integrações, Docker Hub e registries, entre com uma conta gratuita (usuário e token de acesso): o limite passa a ser da conta e o login é usado em todo pipeline.", "Na mesma tela, deixe o espelho público ligado: quando o Docker Hub recusar, a Opsteira baixa a mesma imagem de mirror.gcr.io ou do ECR Public.", "A Opsteira reaproveita a cópia local da imagem base nas próximas publicações; depois do primeiro download bem-sucedido o limite deixa de ser problema.", "Sem login nem espelho, aguarde algumas horas e refaça a publicação."]),
    ("net_dns", None, r"Could not resolve (host|proxy)|Temporary failure in name resolution|Name or service not known|getaddrinfo (EAI_AGAIN|ENOTFOUND)|no such host|nodename nor servname|lookup [\w.-]+ on [\d.:]+: (no such host|server misbehaving)",
     "O servidor da Opsteira não conseguiu resolver um nome de rede (DNS): sem internet, DNS quebrado ou proxy errado.",
     ["Teste na máquina do painel: `getent hosts github.com` e `ping -c1 1.1.1.1`. Se o ping funciona e o nome não, o problema é o DNS.", "Veja o DNS em uso: `resolvectl status` e `cat /etc/resolv.conf`; tente 1.1.1.1 ou 8.8.8.8.", "Use o botão “Testar conexão do repositório” nesta página: ele mostra onde a rede falha."]),
    ("net_tls", None, r"SSL certificate problem|certificate verify failed|x509: certificate (signed by unknown|has expired|is not valid)|(?:unable to get (?:local )?issuer|self[- ]signed) certificate|SELF_SIGNED_CERT|UNABLE_TO_(?:GET_ISSUER|VERIFY_LEAF)|CERT_HAS_EXPIRED|CERTIFICATE_VERIFY_FAILED|invalid peer certificate|UnknownIssuer|SSL_ERROR|TLS handshake (error|failure)",
     "Falha de certificado/TLS ao falar com o servidor (certificado desconhecido, vencido ou rede que intercepta HTTPS).",
     ["Confira a data e hora da máquina do painel (certificado “vencido” costuma ser relógio errado): `timedatectl`.", "Em rede de empresa/escola com inspeção de HTTPS, instale o certificado da rede: `sudo cp ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`.", "Nunca desligue a verificação (`sslVerify=false`): isso abre a porta para interceptação."]),
    ("net_timeout", None, r"Connection timed out|Operation timed out|timed out after|Failed to connect to [\w.-]+ port|Network is unreachable|No route to host|i/o timeout|Connection reset by peer|early EOF|RPC failed|The requested URL returned error: 5\d\d|TLS handshake timeout|HTTP/2 stream .* not closed cleanly",
     "A conexão com o servidor (Git, registry ou internet) demorou demais ou foi interrompida.",
     ["Costuma ser instabilidade passageira: refaça a publicação. A Opsteira já tenta de novo sozinha na etapa do código.", "Se repete: teste a rota com “Testar conexão do repositório” e veja firewall/proxy/VPN da máquina do painel.", "Em repositórios muito grandes use clone raso (shallow) ou aumente `http.lowSpeedTime`."]),
    ("git_branch", ("source",), r"Remote branch .* not found|couldn't find remote ref|fatal: invalid reference|--detach does not take a path argument|pathspec .* did not match|origin/[\w./-]+' is not a commit|unknown revision",
     "A branch (ou commit) configurada não existe no repositório.",
     ["Abra Configuração e confira o nome da branch (maiúsculas importam; algumas contas usam “master” em vez de “main”).", "No repositório: `git branch -r` mostra as branches disponíveis.", "Se a publicação é de um commit específico, confira se ele não foi apagado por um force-push."]),
    ("git_rate", ("source", "ci"), r"rate limit|API rate|429|secondary rate", "O GitHub/GitLab limitou as requisições (rate limit).",
     ["Cadastre um token em Integrações, GitHub e GitLab: com token o limite é muito maior.", "Espere alguns minutos e refaça; evite várias publicações simultâneos do mesmo repositório."]),
    ("docker_daemon", None, r"Cannot connect to the Docker daemon|permission denied while trying to connect to the (Docker|docker) daemon|docker: command not found|Is the docker daemon running",
     "A Opsteira não consegue falar com o Docker desta máquina.",
     ["Confira se o Docker está ativo: `systemctl status docker` (e `sudo systemctl start docker`).", "O usuário que roda o painel precisa estar no grupo docker: `sudo usermod -aG docker $USER` e reiniciar o serviço.", "O Diagnóstico mostra o que falta e o comando para corrigir."]),
    ("secret_in_code", ("security", "scan"), r"possível segredo|possíveis? segredo", "O código contém algo que parece uma senha, chave ou token.",
     ["Remova o valor do código e do histórico do Git (git filter-repo) ou invalide a credencial.", "Cadastre o valor em Variáveis (marcado como segredo) e leia de process.env / os.environ.", "Troque a credencial: ela já esteve no repositório."]),
    ("sast_sca", ("scan",), r"SCA |SAST |CVE-|GHSA-|bloquead[oa]s? pela política",
     "A análise do código/dependências encontrou algo que a política bloqueia.", ["Abra o log do estágio 'Análise do código': cada item mostra arquivo, linha, regra e como corrigir.", "Atualize a dependência para a versão corrigida indicada.", "Se for falso positivo ou risco aceito, peça a um administrador uma exceção COM validade (Regras de segurança, Exceções)."]),
    ("preflight_image", ("preflight",), r"imagem base .* indispon|manifest unknown|unauthorized|authentication required|login em .* falhou|registry",
     "Uma imagem do Dockerfile não pôde ser obtida ou o login no registry falhou (descoberto antes do build).", ["Cadastre/renove as credenciais do registry em Integrações, Docker Hub e registries e use 'Testar'.", "Confira o nome e a tag da imagem no FROM.", "Em registry privado, o usuário precisa de permissão de leitura (read:packages no GHCR)."]),
    ("app_test", ("test", "candidate", "verify"), r"teste que barra a publicação falhou",
     "Um teste da aba Testes, marcado para barrar a publicação, não passou.", ["Abra a aba Testes da aplicação e veja o caso que falhou, com a mensagem e o log.", "Se o teste estiver errado, corrija e rode só ele pelo botão Rodar, sem publicar.",
      "Se a falha não deve segurar uma publicação, mude o teste para «Só avisar»."]),
    ("integrity", ("candidate", "deploy"), r"integridade do artefato violada",
     "A imagem a publicar não é a que foi construída e atestada neste pipeline.", ["Não publique: alguém pode ter trocado a imagem no servidor ou alterado o registro do painel.", "Rode uma nova publicação (rebuild) e confira a Auditoria.", "Se você rotacionou a chave mestra fora do painel, atestados antigos não validam: publique de novo."]),
    ("cve", ("security",), r"CRITICAL|vulnerabilidades? CRITICAL", "A imagem tem vulnerabilidade crítica conhecida (Trivy).",
     ["Atualize a imagem base (ex.: node:22-alpine mais recente) e as dependências.", "Rode `trivy image <imagem>` para ver qual pacote é o culpado.", "Se for falso positivo, desligue «CVE crítica bloqueia a publicação» só nesta aplicação: ela continua sendo avisada."]),
    ("dockerfile_copy", ("build",), r"COPY failed|file not found in build context|failed to compute cache key.*not found|no such file or directory.*COPY",
     "O Dockerfile copia um arquivo que não existe no contexto de build.", ["Confira o nome do arquivo e o caminho (maiúsculas/minúsculas importam).", "Veja se o arquivo não está no .dockerignore.", "Confira \"Pasta do código\" (context_dir) na configuração da pipeline."]),
    ("image_pull", ("build", "candidate", "deploy", "test"), r"pull access denied|manifest unknown|repository does not exist|toomanyrequests|not found: manifest",
     "Não foi possível baixar uma imagem (nome errado, privada ou limite do Docker Hub).", ["Confira o nome e a tag da imagem no Dockerfile e nas etapas de teste.", "Se for privada, faça `docker login` na máquina do painel.", "Se for limite de downloads, use um espelho (mirror) ou faça login no Docker Hub."]),
    ("test_cmd_path", ("test",), r"Cannot find module '(/[^']*/)?(test|tests|__tests__|spec)/?'",
     "O comando de teste aponta para uma PASTA, mas o Node 21+ trata esse argumento como um arquivo (não varre pastas): a dependência não está faltando.",
     ["Troque o comando de teste por `node --test` (sem argumento, ele acha os arquivos *.test.js e a pasta test/ sozinho) ou use um padrão: `node --test \"test/**/*.test.js\"`.", "Em Configurar pipeline (ou no opsteira.toml, seção [test]) ajuste o campo `command`; o ajuste vale na próxima publicação."]),
    ("no_program", ("build", "test", "release", "candidate", "deploy"), r"(?:sh|bash)(?::(?: line)? ?\d+)?: ([\w@./-]+): (?:command )?not found|exec: \"([^\"]+)\": executable file not found",
     "Um comando do projeto usa um programa que não existe na imagem.",
     ["Se o programa é uma ferramenta do projeto, acrescente-a às dependências e envie o commit.", "Com Dockerfile próprio, instale o programa nele ou troque a imagem da linha FROM por uma que já o traga.", "Nos testes, confira a imagem de teste em Configurar, Pipeline."]),
    ("py_folders", ("build", "test"), r"Multiple top-level (?:packages|modules) discovered in a flat-layout|Unable to determine which files to ship",
     "O projeto em Python tem várias pastas na raiz, e o instalador não sabe qual delas é o pacote.",
     ["Sem Dockerfile no repositório, a Opsteira instala só as dependências: apague o Dockerfile, se ele não for necessário, e publique de novo.", "Com Dockerfile próprio, instale as dependências em vez do projeto: `pip install -r requirements.txt` ou `uv sync --no-install-project`.",
      "Se o projeto deve mesmo virar um pacote, diga a pasta em `[tool.setuptools] packages = [\"minha_pasta\"]`."]),
    ("lang_version", None, r"Composer detected issues in your platform|Your Composer dependencies require a PHP version|requires a different Python|Unsupported engine|EBADENGINE.*\n.*npm (?:ERR|error)|The engine \"node\" is incompatible|PHP Parse error: |syntax error, unexpected (?:token|identifier)|requires go >= ",
     "A versão da linguagem na imagem não é a que o projeto pede.",
     ["Diga a versão no projeto e publique de novo: `.nvmrc` (Node), `.python-version` (Python) ou `php` em `require` no composer.json (PHP).", "Com Dockerfile próprio, troque a versão na linha FROM."]),
    ("npm_install", ("build", "test"), r"npm ERR!|npm error|ERESOLVE|Cannot find module|MODULE_NOT_FOUND",
     "Falha ao instalar ou encontrar dependências do Node.", ["Rode `npm ci` localmente e confira se package-lock.json está commitado.", "Em ERESOLVE, alinhe as versões conflitantes (ou use --legacy-peer-deps conscientemente).", "Em Cannot find module, confirme se a dependência está em dependencies e não só em devDependencies."]),
    ("pip_install", ("build", "test"), r"No matching distribution|Could not find a version that satisfies|ModuleNotFoundError|ImportError",
     "Falha ao instalar ou importar dependências do Python.", ["Fixe versões no requirements.txt e confira o nome do pacote.", "Se o pacote compila código (psycopg2, lxml), use a versão -binary ou instale as bibliotecas de sistema no Dockerfile.", "Confira a versão do Python da imagem base."]),
    ("maven_gradle", ("build", "test"), r"BUILD FAILURE|COMPILATION ERROR|Could not resolve dependencies|Execution failed for task",
     "Falha de compilação ou de dependências Java (Maven/Gradle).", ["Rode o build local (mvn -B verify / ./gradlew build) para ver o primeiro erro.", "Confira a versão do JDK na imagem base e no pom.xml/build.gradle.", "Se faltam dependências, verifique acesso ao repositório Maven."]),
    ("test_failed", ("test",), r"testes falharam|\d+ (tests?|testes?) failed|FAIL |AssertionError|saiu com código [1-9]|failed, \d+ passed|Tests:\s+\d+ failed",
     "Um ou mais testes automatizados falharam.", ["Abra o log do estágio Testes e procure o primeiro teste vermelho.", "Rode o mesmo comando localmente na mesma imagem de testes.", "Se o teste depende de banco ou variável, configure-os no comando ou numa etapa extra."]),
    ("oom", ("candidate", "deploy", "smoke", "build"), r"OOMKilled|Killed|exit(ed)? (with )?(code )?137|out of memory|JavaScript heap out of memory|Cannot allocate memory",
     "O processo foi encerrado por falta de memória.", ["Aumente a memória em Configurar, Pipeline, Publicação (ex.: de 512m para 1g).", "Procure vazamento de memória; em Node, ajuste --max-old-space-size.", "No build, libere memória do host ou reduza paralelismo."]),
    ("port_in_use", ("candidate", "deploy"), r"address already in use|EADDRINUSE|porta indisponível|port is already allocated|bind: address already in use",
     "A porta já está sendo usada por outro processo/container.", ["Veja a página Verificações automáticas (conflito de portas) e Containers para achar quem usa a porta.", "Pare o container que sobrou ou escolha outra porta."]),
    ("app_not_web", ("candidate", "deploy", "smoke"), r"EOFError|EOF when reading a line|Escolha uma op[cç][aã]o|Press (Enter|any key)|Digite |Enter your ",
     "Este programa parece ser de terminal (ele ficou esperando alguém digitar), não um site: por isso nunca respondeu à verificação de saúde.",
     ["Se ele não atende por HTTP, em Configuração mude o Tipo da aplicação para Sem porta (fica ligada) ou Agendada.", "Se deveria ser um site, o `CMD` do Dockerfile precisa iniciar o servidor web (ex.: flask/uvicorn/node server.js) e não o menu de terminal.", "Para só conferir que o código funciona, deixe os testes automáticos como critério e use o tipo Sem porta."]),
    ("health_404", ("candidate", "deploy", "smoke"), r"está no ar, mas não tem a rota",
     "A aplicação subiu, mas o caminho da verificação de saúde não existe nela.", ["Em Configuração, troque o caminho da verificação de saúde por um que exista (/ serve para a maioria dos sites).", "Ou crie a rota na aplicação, respondendo 200 (ex.: GET /health)."]),
    ("app_5xx", ("candidate", "deploy", "smoke"), r"último status: 5\d\d",
     "A aplicação subiu e respondeu, mas com erro interno (5xx).", ["Veja os logs do container no final deste estágio: a causa costuma estar ali.", "Confira se o banco, as variáveis e as tabelas que ela usa existem.", "Se o caminho da verificação de saúde consulta o banco, um banco fora do ar também dá esse erro."]),
    ("streamlit", ("candidate", "deploy", "smoke"), r"streamlit run |missing ScriptRunContext",
     "Este é um projeto Streamlit, e ele não liga com `python arquivo.py`.",
     ["Sem Dockerfile no repositório, a Opsteira monta o Streamlit sozinha: publique de novo.", "Com Dockerfile próprio, troque o CMD por: streamlit run app.py --server.port=$PORT --server.address=0.0.0.0"]),
    ("file_db", ("candidate", "deploy", "smoke", "release"), r"unable to open database file|attempt to write a readonly database|SQLITE_(?:CANTOPEN|READONLY)",
     "O projeto guarda os dados em um arquivo (SQLite), e o container não consegue gravar nele.",
     ["Para dados que não podem sumir, crie um banco PostgreSQL e vincule em Variáveis e bancos.", "Para continuar com o arquivo, crie uma pasta guardada em Configurar, Geral, e aponte o projeto para ela."]),
    ("laravel_key", ("candidate", "deploy", "smoke", "release"), r"No application encryption key has been specified|MissingAppKeyException|Unsupported cipher or incorrect key length",
     "Falta a APP_KEY do Laravel, a chave que protege as sessões.",
     ["Na aba Variáveis, cadastre APP_KEY como segredo. Para criar uma: `php artisan key:generate --show`.", "Reinicie a aplicação depois de salvar."]),
    ("py_missing_main", ("candidate", "deploy", "smoke"), r"ModuleNotFoundError: No module named '([\w.]+)'",
     "O programa usa uma biblioteca que não foi instalada.",
     ["Acrescente a biblioteca ao requirements.txt e envie o commit. O nome dela está no log acima.", "Confira se o nome do pacote é o mesmo do import: `import cv2` pede `opencv-python-headless`, por exemplo."]),
    ("dev_server", ("candidate", "deploy", "smoke"), r"^(?![\s\S]*(?:Network:\s+https?://\d|all addresses \(0\.0\.0\.0\)))[\s\S]*?(?:(?:Local|Local URL):\s+https?://(?:localhost|127\.0\.0\.1)|use --host to expose|website is running at:? ?.?https?://localhost|"
     r"(?:Running|running|listening|started) (?:on|at):? ?https?://(?:localhost|127\.0\.0\.1))",
     "O programa ligou, mas só atende dentro do próprio container (localhost). Costuma ser o servidor de desenvolvimento.",
     ["Sem Dockerfile no repositório, a Opsteira já monta a versão de produção de Vite, Angular, Astro, Docusaurus, SvelteKit, Nuxt e Next.js: publique de novo.", "Com Dockerfile próprio, use o comando de produção no CMD, e não o de desenvolvimento.",
      "Se é um servidor seu, faça-o escutar em 0.0.0.0 e na porta da variável PORT."]),
    ("wrong_port", ("candidate", "deploy", "smoke"), r"não ficou saudável|health check .* não ficou|sem resposta",
     "A aplicação subiu, mas não respondeu à verificação de saúde.", ["Confira se a porta do container (Publicação) é a mesma em que o app escuta.", "Confira se o app escuta em 0.0.0.0 e não só em 127.0.0.1.", "Confira o caminho da verificação de saúde (ex.: /health) e se ele responde 200 sem login.", "Veja os logs do container no final deste estágio: costuma haver o erro de inicialização."]),
    ("db_conn", ("candidate", "deploy", "smoke", "release"), r"ECONNREFUSED|Connection refused|could not connect to server|password authentication failed|getaddrinfo ENOTFOUND|Can't connect to MySQL|no pg_hba",
     "A aplicação não conseguiu conectar a um serviço (banco/cache) na inicialização.", ["Vincule o banco à aplicação (aba Variáveis e bancos) e confira o nome da variável (ex.: DATABASE_URL).", "Confirme que o container do banco está rodando (página Bancos de dados).", "Em senha incorreta, revele a URL do banco e compare com a variável da aplicação."]),
    ("missing_env", ("candidate", "deploy", "smoke", "release"), r"(is not set|is required|não definid[ao]|undefined variable|Missing required (env|environment)|KeyError: '[A-Z_]+')",
     "Falta uma variável de ambiente obrigatória.", ["Cadastre a variável na aba Variáveis e bancos (ou em Variáveis comuns).", "Compare com o .env.example do repositório."]),
    ("migration", ("release",), r"migra[cç][aã]o falhou|migration|relation .* already exists|duplicate column|Dirty database",
     "O comando de release (migração do banco) falhou.", ["Restaure o backup do banco (tela Backups) se a migração foi parcial.", "Rode a migração localmente contra uma cópia do banco para ver o erro.", "Corrija a migração e publique de novo; a produção não foi alterada."]),
    ("git_auth", ("source",), r"Authentication failed|could not read Username|Permission denied \(publickey\)|Repository not found|403|fatal: repository",
     "O painel não conseguiu acessar o repositório.", ["Confira o endereço do repositório e a branch.", "Em repositório privado, informe um token com permissão de leitura (em Configurar, Geral, da aplicação).", "Token expirado? Gere outro no GitHub ou GitLab."]),
    ("toml", ("source",), rf"({legacy.ANY})\.toml|seção desconhecida|chave desconhecida", "O arquivo opsteira.toml tem erro de formato.", ["Abra Configurar, Pipeline para validar o texto com os erros por linha."]),
    ("ci_gate", ("ci",), r"CI|checks|workflow", "O CI do GitHub/GitLab não ficou verde para este commit.", ["Abra o workflow (GitHub Actions) ou o pipeline (GitLab CI) e corrija o teste/lint que falhou.", "Se o CI é opcional para esta aplicação, desligue \"Exigir CI\"."]),
    ("approval", ("approval",), r"rejeitado|tempo de aprovação", "A publicação não foi aprovada a tempo (ou foi rejeitada).", ["Peça a um administrador para aprovar em Publicações, e refaça a publicação."]),
    ("perm", ("build", "candidate", "deploy", "test"), r"permission denied|EACCES", "Permissão negada dentro do container.", ["Ajuste dono/permissão no Dockerfile (chown) para o USER usado.", "Em volume montado, o usuário do container precisa poder escrever."]),
    ("canary", ("canary", "bluegreen"), r"taxa de erro|latência|canário|verde", "A nova versão apresentou erros ou lentidão durante a troca gradual de tráfego.", ["Veja os passos e métricas na aba do pipeline (Rollout).", "A produção seguiu na versão anterior. Corrija a causa e publique de novo.", "Se o limite está apertado demais, ajuste em Configurar, Tipo e estratégia."]),
]
# categoria e se vale tentar de novo sozinho (falha passageira)
META = {"not_linux": ("tecnologia", False), "no_dockerfile": ("configuração", False), "dockerhub_rate": ("limite do Docker Hub", False), "net_dns": ("rede", True), "net_tls": ("rede", False), "net_timeout": ("rede", True), "git_branch": ("repositório", False), "git_rate": ("repositório", True), "docker_daemon": ("infraestrutura", False),
        "secret_in_code": ("segurança", False), "sast_sca": ("segurança", False), "preflight_image": ("segurança", False), "integrity": ("segurança", False), "cve": ("segurança", False),
        "dockerfile_copy": ("build", False), "image_pull": ("rede", True), "npm_install": ("build", False), "test_cmd_path": ("testes", False), "pip_install": ("build", False), "maven_gradle": ("build", False),
        "test_failed": ("testes", False), "oom": ("recursos", False), "port_in_use": ("infraestrutura", False), "wrong_port": ("configuração", False), "app_5xx": ("aplicação", False), "app_not_web": ("configuração", False), "db_conn": ("configuração", False),
        "streamlit": ("configuração", False), "file_db": ("banco de dados", False), "lang_version": ("configuração", False), "laravel_key": ("configuração", False), "py_missing_main": ("aplicação", False),
        "missing_env": ("configuração", False), "migration": ("banco de dados", False), "git_auth": ("repositório", False), "toml": ("configuração", False), "ci_gate": ("CI", False),
        "approval": ("aprovação", False), "disk": ("recursos", False), "no_program": ("build", False), "py_folders": ("build", False), "dev_server": ("configuração", False), "perm": ("build", False), "canary": ("publicação", False)}
TRANSIENT_RX = re.compile("|".join(r[2] for r in RULES if META.get(r[0], ("", False))[1]), re.I)
STAGE_LABEL = {"source": "Código", "ci": "CI", "preflight": "Pré-verificação", "scan": "Análise do código", "test": "Testes", "build": "Build", "security": "Segurança", "approval": "Aprovação", "backup": "Backup",
               "release": "Release", "candidate": "Candidato", "deploy": "Colocar no ar", "smoke": "Conferência", "verify": "Testes depois de publicar", "canary": "Canário", "bluegreen": "Blue/green"}
ERR_LINE = re.compile(r"✘|\b(error|erro|fatal|failed|falhou|exception|denied|refused|panic|traceback)\b", re.I)


def is_transient(text) -> bool:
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
                [f"Procure o proxy: `git config --global --get http.proxy`, `git config --system --get http.proxy` e `env | grep -i proxy`.", f"Se “{shown}” é um proxy antigo/errado, remova: `git config --global --unset http.proxy` e retire HTTP(S)_PROXY de /etc/environment e do serviço do painel (`systemctl edit {own_service()}`).",
                 "Se o proxy é necessário na sua rede, use o endereço correto dele (ou o IP) e ponha o domínio do repositório em NO_PROXY.", "Use “Testar conexão do repositório” nesta página para confirmar o que está respondendo."])
    return cause.replace("um nome de rede (DNS)", f"o nome “{shown}” (DNS)"), fixes

TAIL = 40


def _lines(text) -> list[Any]:
    return [ln for ln in (text or "").splitlines() if ln.strip()]


_ENV_NAME = re.compile(r"KeyError: '([A-Z][A-Z0-9_]+)'|\b([A-Z][A-Z0-9]*_[A-Z0-9_]+)\b[\"'`]? (?:is not set|is required|não definid[ao])")


def analyze(stage, log, note="") -> dict[str, Any]:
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
        if best is None or score > best[0] or score == best[0] and best[1] == "wrong_port":      # «não respondeu» é a consequência; qualquer causa que o log mostre vale mais
            best = (score, rid, cause, fixes, m)
        if score == 2 and rid not in ("wrong_port",):
            break
    ev_src = _lines(log)
    if best:
        _, rid, cause, fixes, m = best
        if rid == "net_dns":
            cause, fixes = _net_refine(text, cause, fixes)
        if rid == "no_program" and (name := m[1] or m[2]):
            cause = f"O projeto chama o programa «{name}», que não existe na imagem."
            if name in ("bun", "bunx"):
                fixes = ["Envie o arquivo bun.lock do projeto: com ele, a Opsteira usa a imagem do Bun sozinha.", *fixes[1:]]
        if rid == "missing_env" and (name := _ENV_NAME.search(text)):
            cause, fixes = f"O projeto pede a variável {name[1] or name[2]}, e ela não foi cadastrada.", [f"Cadastre {name[1] or name[2]} em Variáveis e bancos e publique de novo.", *fixes[1:]]
        pat = re.compile(RULES[[r[0] for r in RULES].index(rid)][2], re.I)
        ev = [redact(ln.strip())[:240] for ln in ev_src if pat.search(ln)][:4] or [redact(ln.strip())[:240] for ln in ev_src[-3:]]
        cat, transient = META.get(rid, ("outro", False))
        return {"matched": rid, "stage": stage, "cause": cause, "fix": fixes, "evidence": ev, "confidence": "alta" if best[0] == 2 else "média", "source": "rules", "category": cat, "transient": transient,
                "summary": f"{STAGE_LABEL.get(stage, stage or 'Pipeline')} falhou: {cause}"[:300], "first_error": first_error(log)}
    return {"matched": None, "stage": stage, "category": "outro", "transient": False, "first_error": first_error(log),
            "summary": f"{STAGE_LABEL.get(stage, stage or 'Pipeline')} falhou" + (f": {first_error(log)}" if first_error(log) else "; não encontrei a linha do erro no log."),
            "cause": "Não reconheci este erro." + (f" A linha que parece ser a causa: {first_error(log)}" if first_error(log) else ""), "evidence": [redact(ln.strip())[:240] for ln in ev_src[-TAIL // 8:]],
            "fix": ["Leia as últimas linhas do estágio que falhou: a causa quase sempre está na primeira linha de erro.", "Rode o mesmo comando localmente (mesma imagem) para reproduzir.", "Se tiver IA configurada em Integrações, Assistente de IA, peça ajuda lá."], "confidence": "baixa", "source": "rules"}


_SECRET_RX = [
    (re.compile(r"(?i)\b(gh[pousr]_[A-Za-z0-9]{20,})"), "[TOKEN-GITHUB]"),
    (re.compile(r"\b(gl(?:pat|dt|rt|oas|ft|cbt|imt)-[A-Za-z0-9_-]{20,}(?:\.[0-9a-z]{2}\.[0-9a-z]{9})?)"), "[TOKEN-GITLAB]"),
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
    if m == "not_linux":
        r["cause"] = next((ln.split("não roda em container Linux: ", 1)[1] for ln in r["evidence"] if "não roda em container Linux: " in ln), r["cause"])
        r["summary"] = f"{STAGE_LABEL['preflight']} falhou: {r['cause'].split('. ')[0]}"
    if m in ("wrong_port", "app_not_web") and _PORT_WARN.search(preflight_log or ""):
        cfg, exp = _PORT_WARN.search(preflight_log).groups()      # type: ignore[union-attr]
        exp = ", ".join(x.strip() for x in exp.split(",") if x.strip())
        r.update(matched="wrong_port", category="configuração", confidence="alta",
                 cause=f"A porta está errada: a aplicação está configurada na porta {cfg}, mas o Dockerfile dela expõe a porta {exp}. O painel tentou falar na {cfg} e ninguém respondeu.",
                 fix=[f"Em Configurar, Pipeline, Publicação, troque a porta do container de {cfg} para {exp.split(',')[0]} e clique em Publicar."] + [f for f in r["fix"] if "porta do container" not in f])
        r["summary"] = f"{STAGE_LABEL.get(r.get('stage'), 'Pipeline')} falhou: porta configurada ({cfg}) diferente da porta do Dockerfile ({exp})"
        r.setdefault("evidence", []).insert(0, f"Pré-verificação já avisou: porta configurada {cfg}, Dockerfile expõe {exp}")
    if m == "secret_in_code":
        hit = _SECRET_FOUND.search(scan_log or "")
        hist = _HISTORY_FOUND.search(scan_log or "")
        if hit:
            what, where = hit.groups()
            r["cause"] = f"O código tem «{what}» em {where}. A Opsteira bloqueia a publicação para a senha não ir parar em produção."
            fixes = [f"Abra {where.split(':')[0]}" + (f" na linha {where.split(':')[1]}" if ":" in where else "") + " e troque o valor fixo por uma variável de ambiente."]
            if where.split(":")[0].startswith(("test", "tests", "spec")) or "/test" in where:
                fixes.append("Se for só uma senha de teste inventada, peça a um administrador uma exceção com validade em Regras de segurança, Exceções.")
            if hist:
                fixes.append(f"Esse valor também está no histórico do Git (commit {hist.group(3)[:7]}): se era uma senha de verdade, troque-a; se era de teste, nada vazou.")
            r["fix"] = fixes + [f for f in r["fix"] if "Cadastre o valor" in f]
            r["summary"] = f"{STAGE_LABEL.get(r.get('stage'), 'Pipeline')} falhou: segredo no código ({where})"
    return r


def redact(text):
    for rx, rep in _SECRET_RX:
        text = rx.sub(rep, text)
    return text


def mask_proxy(v) -> str:
    """Esconde usuário e senha de uma URL de proxy (user:senha@host → ***@host)."""
    return re.sub(r"//[^/@\s]*@", "//***@", v or "")


def repo_host(url) -> tuple[Any, int] | None:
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

    def run() -> None:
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


class DiagnoseMixin(Area):
    # ------------------------------------------------------------------ teste de conexão do repositório (mostra ONDE a rede falha)
    @staticmethod
    def _net_resolve(host) -> list[Any]:
        return sorted({a[4][0] for a in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})

    @staticmethod
    def _net_connect(host, port) -> bool:
        with socket.create_connection((host, port), timeout=4):
            return True

    @staticmethod
    def _net_proxies() -> list[Any]:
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

    def net_check(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self.db.one("SELECT name, repo_url FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        target = repo_host(a["repo_url"])
        if not target:
            raise self.Error("o endereço do repositório não é um servidor de rede testável (repositório local ou inválido)", 400)
        host, port = target
        steps, advice = [], []

        def step(id_, label, fn) -> bool:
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
            advice = [f"Remova ou corrija: {bad_proxy[0]['source']}.", "Para o Git: `git config --global --unset http.proxy` (e https.proxy).", f"Para o serviço do painel: `sudo systemctl edit {own_service()}` e tire HTTP(S)_PROXY; reinicie."]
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
            verdict = "A rede está normal agora. A falha foi passageira ou já foi corrigida: refaça a publicação."
            advice = ["Clique em “Publicar” para tentar de novo."]
        self.db.audit(actor["username"], "diagnostico.rede", a["name"], verdict[:200])
        return {"host": host, "port": port, "steps": steps, "proxies": proxies, "verdict": verdict, "advice": advice}

    def diagnosis_for(self, dep_id, refresh=False):
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise self.Error("publicação não encontrada", 404)
        if d["status"] not in ("failed", "check_failed"):
            return None
        if d["diagnosis"] and not refresh:
            return json.loads(d["diagnosis"])
        r = self._compute_diagnosis(d)
        self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(r), dep_id))
        return r

    def _rollback_diagnosis(self, d, stage, r):
        """Versão antiga que não sobe depois de uma migração: a causa provável é o banco, que já mudou, e não a porta."""
        later = self.p.deploys.migrations_after(d["app_id"], d["rollback_of"])
        if not later:
            return r
        cause = "A versão antiga não funcionou com o banco atual: ele foi alterado por uma migração depois dela. A versão nova continua no ar."
        # pelo horário da publicação, e não pela anotação: backups feitos por versões antigas do painel não têm anotação
        saved = self.db.one("SELECT b.created_at FROM backups b JOIN app_databases ad ON ad.database_id=b.ref_id AND ad.app_id=? JOIN deployments m ON m.id=? "
                            "WHERE b.kind='database' AND b.status='ok' AND b.trigger='pre-deploy' AND b.created_at BETWEEN m.started_at AND m.finished_at ORDER BY b.id LIMIT 1", (d["app_id"], later[0]))
        fix = [f"Na tela Backups, restaure o backup do banco feito antes de publicar #{later[0]} ({time.strftime('%d/%m às %H:%M', time.localtime(saved['created_at']))}) e volte a versão logo em seguida. O que foi gravado depois dele se perde; o painel guarda antes uma cópia do banco atual." if saved
               else "Não há backup do banco de antes dessa migração. Ligue \"backup antes de publicar\" para ter um nas próximas vezes.",
               "Ou corrija o problema na versão nova e publique de novo: assim nenhum dado se perde.",
               "Para as próximas: primeiro crie a coluna nova e só apague ou renomeie a antiga em uma publicação seguinte. Assim dá para voltar de versão."]
        return {**r, "matched": "rollback_db", "cause": cause, "fix": fix, "category": "banco de dados", "confidence": "média", "summary": f"{STAGE_LABEL.get(stage, stage)} falhou: {cause}"[:300]}

    def _compute_diagnosis(self, d):
        st = self.db.one("SELECT name,log FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (d["id"],))
        name, log = (st["name"], st["log"]) if st else ("", "")
        r = analyze(name, log, d.get("note") or "")
        pf = self.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='preflight'", (d["id"],))
        sc = self.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='scan'", (d["id"],))
        r = refine(r, (pf or {}).get("log") or "", (sc or {}).get("log") or "")
        if d["trigger"] != "rollback":
            r = self.p.apps.need_diagnosis(d, r, name, log or "")
        if d["trigger"] == "rollback" and name in ("candidate", "deploy", "smoke"):
            r = self._rollback_diagnosis(d, name, r)
        elif d["trigger"] != "rollback":
            r["action"] = self.suggest_fix(d, r, name)
        prev = self.db.one("SELECT id FROM deployments WHERE app_id=? AND id<? AND status='success' AND trigger NOT IN ('rollback','scale','check') ORDER BY id DESC LIMIT 1", (d["app_id"], d["id"]))
        if prev:
            r["last_good"] = prev["id"]
            if d["commit_sha"]:
                r["hint"] = f"A última versão que funcionou foi a da publicação #{prev['id']}; o que mudou desde então está nos commits de {d['commit_sha'][:7]}."
        return r

    # ------------------------------------------------------------------ explicação pela IA (opcional; conexão em assistant.py)
    def ai_auto_explain(self, dep_id):
        """“Analisar sozinha toda falha”: roda em segundo plano e nunca derruba o pipeline (sem IA, limite atingido etc.)."""
        g = self.db.setting
        if g("ai_auto") != "1" or (g("ai_provider") or "none") == "none" or self.ai_limited_for() > 0:
            return None

        def job() -> None:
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
            raise self.Error("esta publicação não falhou", 409)
        st = self.db.one("SELECT name,log FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (dep_id,))
        log = redact("\n".join(_lines(st["log"] if st else "")[-60:]))[-5000:]
        prompt = (f"Estágio que falhou: {diag['stage'] or '?'}\nHipótese das regras: {diag['cause']}\nLog (segredos removidos):\n{log}\n\n"
                  "Explique em português, em até 8 linhas, a causa mais provável e os passos exatos para corrigir.")
        out = self.ai_complete("Você é um engenheiro DevOps que diagnostica falhas de pipeline de publicação. Seja direto e prático. Nunca peça segredos.", prompt)
        diag["ai"] = {"text": out, "model": self.ai_active()["model"], "redacted": True}
        self.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(diag), dep_id))
        self.db.audit(actor["username"], "ia.diagnostico", f"#{dep_id}", self.db.setting("ai_provider"))
        return diag
