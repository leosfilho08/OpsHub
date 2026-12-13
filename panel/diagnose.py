"""Assistente de diagnóstico: lê o log do estágio que falhou, aponta a causa provável e sugere a correção.
Funciona sem IA (regras); uma IA opcional (ai.py) pode complementar, sempre com segredos removidos do log."""
import json
import re

# (id, estágios onde faz sentido ou None, regex, causa, [correções])
RULES = [
    ("secret_in_code", ("security",), r"possível segredo|possíveis? segredo", "O código contém algo que parece uma senha, chave ou token.",
     ["Remova o valor do código e do histórico do Git (git filter-repo) ou invalide a credencial.", "Cadastre o valor em Variáveis (marcado como segredo) e leia de process.env / os.environ.", "Troque a credencial: ela já esteve no repositório."]),
    ("cve", ("security",), r"CRITICAL|vulnerabilidades? CRITICAL", "A imagem tem vulnerabilidade crítica conhecida (Trivy).",
     ["Atualize a imagem base (ex.: node:22-alpine mais recente) e as dependências.", "Rode `trivy image <imagem>` para ver qual pacote é o culpado.", "Se for falso positivo, desligue o Trivy só nesta aplicação e registre o motivo."]),
    ("dockerfile_copy", ("build",), r"COPY failed|file not found in build context|failed to compute cache key.*not found|no such file or directory.*COPY",
     "O Dockerfile copia um arquivo que não existe no contexto de build.", ["Confira o nome do arquivo e o caminho (maiúsculas/minúsculas importam).", "Veja se o arquivo não está no .dockerignore.", "Confira \"Pasta do código\" (context_dir) na configuração da pipeline."]),
    ("image_pull", ("build", "candidate", "deploy", "test"), r"pull access denied|manifest unknown|repository does not exist|toomanyrequests|not found: manifest",
     "Não foi possível baixar uma imagem (nome errado, privada ou limite do Docker Hub).", ["Confira o nome e a tag da imagem no Dockerfile e nas etapas de teste.", "Se for privada, faça `docker login` na máquina do painel.", "Se for limite de downloads, use um espelho (mirror) ou faça login no Docker Hub."]),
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
    ("wrong_port", ("candidate", "deploy", "smoke"), r"não ficou saudável|health check .* não ficou|sem resposta",
     "A aplicação subiu, mas não respondeu ao health check.", ["Confira se a porta do container (Publicação) é a mesma em que o app escuta.", "Confira se o app escuta em 0.0.0.0 e não só em 127.0.0.1.", "Confira o caminho do health check (ex.: /health) e se ele responde 200 sem login.", "Veja os logs do container no final deste estágio: costuma haver o erro de inicialização."]),
    ("db_conn", ("candidate", "deploy", "smoke", "release"), r"ECONNREFUSED|Connection refused|could not connect to server|password authentication failed|getaddrinfo ENOTFOUND|Can't connect to MySQL|no pg_hba",
     "A aplicação não conseguiu conectar a um serviço (banco/cache) na inicialização.", ["Vincule o banco à aplicação (aba Bancos) e confira o nome da variável (ex.: DATABASE_URL).", "Confirme que o container do banco está rodando (página Bancos de dados).", "Em senha incorreta, revele a URL do banco e compare com a variável da aplicação."]),
    ("missing_env", ("candidate", "deploy", "smoke", "release"), r"(is not set|is required|não definid[ao]|undefined variable|Missing required (env|environment)|KeyError: '[A-Z_]+')",
     "Falta uma variável de ambiente obrigatória.", ["Cadastre a variável na aba Variáveis (ou em Variáveis comuns).", "Compare com o .env.example do repositório."]),
    ("migration", ("release",), r"migra[cç][aã]o falhou|migration|relation .* already exists|duplicate column|Dirty database",
     "O comando de release (migração do banco) falhou.", ["Restaure o backup do banco (aba Backups) se a migração foi parcial.", "Rode a migração localmente contra uma cópia do banco para ver o erro.", "Corrija a migração e faça um novo deploy; a produção não foi alterada."]),
    ("git_auth", ("source",), r"Authentication failed|could not read Username|Permission denied \(publickey\)|Repository not found|403|fatal: repository",
     "O painel não conseguiu acessar o repositório.", ["Confira o endereço do repositório e a branch.", "Em repositório privado, informe um token com permissão de leitura (Configuração → token Git).", "Token expirado? Gere outro no GitHub."]),
    ("toml", ("source",), r"terabits\.toml|seção desconhecida|chave desconhecida", "O arquivo terabits.toml tem erro de formato.", ["Abra Configurar pipeline → Código da pipeline para validar o texto com os erros por linha."]),
    ("ci_gate", ("ci",), r"CI|checks|workflow", "O CI do GitHub não ficou verde para este commit.", ["Abra o workflow no GitHub e corrija o teste/lint que falhou.", "Se o CI é opcional para esta aplicação, desligue \"Exigir CI\"."]),
    ("approval", ("approval",), r"rejeitado|tempo de aprovação", "O deploy não foi aprovado a tempo (ou foi rejeitado).", ["Peça a um administrador para aprovar em Pipelines, e refaça o deploy."]),
    ("disk", ("build", "candidate", "deploy"), r"no space left on device", "Acabou o espaço em disco da máquina.", ["Libere espaço: `docker system prune -a --volumes` (cuidado: remove imagens não usadas).", "Veja Monitoramento → disco e reduza retenção de backups."]),
    ("perm", ("build", "candidate", "deploy", "test"), r"permission denied|EACCES", "Permissão negada dentro do container.", ["Ajuste dono/permissão no Dockerfile (chown) para o USER usado.", "Em volume montado, o usuário do container precisa poder escrever."]),
    ("canary", ("canary", "bluegreen"), r"taxa de erro|latência|canário|verde", "A nova versão apresentou erros ou lentidão durante a troca gradual de tráfego.", ["Veja os passos e métricas na aba do pipeline (Rollout).", "A produção seguiu na versão anterior. Corrija a causa e publique de novo.", "Se o limite está apertado demais, ajuste em Configurar pipeline → Estratégia."]),
]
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
            if rid in ("wrong_port", "ci_gate", "approval", "canary", "toml", "git_auth", "migration"):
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
        pat = re.compile(RULES[[r[0] for r in RULES].index(rid)][2], re.I)
        ev = [ln.strip()[:240] for ln in ev_src if pat.search(ln)][:4] or [ln.strip()[:240] for ln in ev_src[-3:]]
        return {"matched": rid, "stage": stage, "cause": cause, "fix": fixes, "evidence": ev, "confidence": "alta" if best[0] == 2 else "média", "source": "rules"}
    return {"matched": None, "stage": stage, "cause": "Não reconheci este erro automaticamente.", "evidence": [ln.strip()[:240] for ln in ev_src[-TAIL // 8:]],
            "fix": ["Leia as últimas linhas do estágio que falhou: a causa quase sempre está na primeira linha de erro.", "Rode o mesmo comando localmente (mesma imagem) para reproduzir.", "Se tiver IA configurada em Configurações → Assistente, peça ajuda lá."], "confidence": "baixa", "source": "rules"}


_SECRET_RX = [
    (re.compile(r"(?i)\b(gh[pousr]_[A-Za-z0-9]{20,})"), "[TOKEN-GITHUB]"),
    (re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), "[CHAVE-AWS]"),
    (re.compile(r"(?i)(bearer|token|authorization)[\s:=]+[A-Za-z0-9._~+/=-]{12,}"), r"\1 [REMOVIDO]"),
    (re.compile(r"(?i)\b([A-Z0-9_]*(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|CREDENTIAL)[A-Z0-9_]*)\s*[=:]\s*\S+"), r"\1=[REMOVIDO]"),
    (re.compile(r"(?i)((?:postgres|postgresql|mysql|redis|mongodb|amqp|https?)://[^:/\s]+):[^@\s]+@"), r"\1:[REMOVIDO]@"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[CHAVE-PRIVADA]"),
    (re.compile(r"\b[A-Fa-f0-9]{40,}\b"), "[HASH-LONGO]"),
]


def redact(text):
    for rx, rep in _SECRET_RX:
        text = rx.sub(rep, text)
    return text


class DiagnoseMixin:
    ai_transport = None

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
        prev = self.db.one("SELECT id FROM deployments WHERE app_id=? AND id<? AND status='success' AND trigger NOT IN ('rollback','scale','check') ORDER BY id DESC LIMIT 1", (d["app_id"], d["id"]))
        if prev:
            r["last_good"] = prev["id"]
            if d["commit_sha"]:
                r["hint"] = f"A última versão que funcionou foi o pipeline #{prev['id']}; o que mudou desde então está nos commits de {d['commit_sha'][:7]}."
        return r

    # ------------------------------------------------------------------ IA opcional
    def ai_settings(self, actor=None):
        g = self.db.setting
        k = g("ai_key")
        return {"provider": g("ai_provider") or "none", "model": g("ai_model"), "url": g("ai_url"), "has_key": bool(k), "key_hint": ("…" + k[-4:]) if k else "", "auto": g("ai_auto") == "1",
                "providers": [{"id": "none", "label": "Desligada (somente regras)"}, {"id": "anthropic", "label": "Anthropic (Claude)"}, {"id": "openai", "label": "Compatível com OpenAI (OpenAI, Ollama, vLLM, LM Studio…)"}]}

    def ai_configure(self, actor, d):
        self.require(actor, "admin")
        prov = str(d.get("provider", "none"))
        if prov not in ("none", "anthropic", "openai"):
            raise self.Error("provedor inválido")
        url = str(d.get("url", "")).strip()
        if url and not re.match(r"^https?://[^\s]+$", url):
            raise self.Error("URL inválida")
        model = str(d.get("model", "")).strip()[:100]
        if prov != "none" and not model:
            raise self.Error("informe o modelo")
        self.db.set_setting("ai_provider", prov)
        self.db.set_setting("ai_model", model)
        self.db.set_setting("ai_url", url)
        self.db.set_setting("ai_auto", "1" if d.get("auto") else "0")
        if d.get("key") and d["key"] != "••••":
            self.db.set_setting("ai_key", str(d["key"]).strip())
        if d.get("clear_key"):
            self.db.set_setting("ai_key", "")
        self.db.audit(actor["username"], "ia.configurada", prov, model)
        return self.ai_settings()

    def ai_complete(self, system, prompt):
        """Chamada genérica ao provedor configurado. Levanta Error se não houver IA configurada."""
        from . import github as _g
        g = self.db.setting
        prov, model, key, url = g("ai_provider") or "none", g("ai_model"), g("ai_key"), g("ai_url")
        if prov == "none":
            raise self.Error("a IA não está configurada (Configurações → Assistente de IA)", 409)
        tr = self.ai_transport or _g.urllib_transport
        if prov == "anthropic":
            endpoint = (url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            body = {"model": model, "max_tokens": 700, "system": system, "messages": [{"role": "user", "content": prompt}]}
        else:
            endpoint = (url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            headers = {"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})}
            body = {"model": model, "max_tokens": 700, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        status, text, _ = tr("POST", endpoint, headers, json.dumps(body).encode())
        if status != 200:
            raise self.Error(f"a IA respondeu {status}", 502)
        try:
            data = json.loads(text)
            return (data["content"][0]["text"] if prov == "anthropic" else data["choices"][0]["message"]["content"]).strip()
        except (ValueError, KeyError, IndexError):
            raise self.Error("resposta inesperada da IA", 502) from None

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
