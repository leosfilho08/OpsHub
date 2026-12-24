"""Assistente de IA opcional: provedor, chave, teste de conexão e a chamada em si (o diagnóstico usa `ai_complete`)."""
import json
import re
import time

GEMINI_URL = "https://generativelanguage.googleapis.com"
GEMINI_DEFAULT_MODEL = "gemini-flash-latest"       # apelido do Google que sempre aponta para o Flash atual (plano gratuito)
GEMINI_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"]
GEMINI_KEY = re.compile(r"[A-Za-z0-9_.\-]{30,300}")
GEMINI_THINKING = 3000      # os modelos Gemini "pensam" antes de responder, e esse texto sai do mesmo limite de tokens
MASK = "••••"
SETTINGS = ("ai_provider", "ai_model", "ai_url", "ai_auto", "ai_key", "ai_key_for")


def key_problem(provider, url, key):
    """Motivo para nem tentar esta chave, ou "". Pega o caso comum de o navegador preencher o campo com uma senha salva:
    sem isto a senha da pessoa seria enviada ao provedor. Com endereço próprio (proxy da empresa) o formato é livre."""
    if provider != "gemini" or not key or (url and url.rstrip("/") != GEMINI_URL) or GEMINI_KEY.fullmatch(key):
        return ""
    return (f"isto não parece uma chave do Gemini: tem {len(key)} caracteres, e a de verdade tem perto de 40 ou mais e começa com “AIza” ou “AQ.”. "
            "Pode ser uma senha que o navegador preencheu sozinho; copie a chave no Google AI Studio e cole de novo")


class AssistantMixin:
    ai_transport = None         # os testes trocam por um transporte falso
    AI_PROVIDERS = [{"id": "none", "label": "Desligada (somente regras)"},
                    {"id": "gemini", "label": "Google Gemini (AI Studio, tem plano gratuito)", "short": "Google Gemini", "default_model": GEMINI_DEFAULT_MODEL,
                     "models": GEMINI_MODELS, "key_url": "https://aistudio.google.com/app/apikey"},
                    {"id": "anthropic", "label": "Anthropic (Claude)", "short": "Anthropic"},
                    {"id": "openai", "label": "Compatível com OpenAI (OpenAI, Ollama, vLLM, LM Studio…)", "short": "OpenAI ou compatível"}]

    def ai_settings(self, actor=None):
        g = self.db.setting
        k, prov = g("ai_key"), g("ai_provider") or "none"
        bad = key_problem(prov, g("ai_url"), k)
        wait = max(0, int(self._ai_cooldown() - time.time()))
        return {"provider": prov, "model": g("ai_model"), "url": g("ai_url"), "has_key": bool(k), "key_hint": ("…" + k[-4:]) if k and not bad else "", "key_problem": bad,
                "auto": g("ai_auto") == "1", "last_test": json.loads(g("ai_last_test") or "null"), "limited_for": wait, "providers": self.AI_PROVIDERS}

    def _ai_cooldown(self):
        return getattr(self, "_ai_limited_until", 0)

    def ai_configure(self, actor, d):
        self.require(actor, "admin")
        g = self.db.setting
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
        key = "" if key == MASK else key
        if key and (len(key) > 300 or re.search(r"\s", key)):
            raise self.Error("chave inválida (sem espaços nem quebras de linha)")
        if key_problem(prov, url, key):
            raise self.Error(key_problem(prov, url, key))
        old_key, old_for = g("ai_key"), g("ai_key_for") or g("ai_provider") or "none"
        # a chave de um provedor nunca vai para outro
        foreign = prov != "none" and old_for not in ("none", prov)
        if prov == "gemini" and not key and (foreign or not old_key):
            raise self.Error("cole a chave de API do Google AI Studio")
        if key or prov != (g("ai_provider") or "none") or model.removeprefix("models/") != g("ai_model") or url != g("ai_url"):
            self.db.set_setting("ai_last_test", "")             # o resultado antigo não vale para a configuração nova
        self.db.set_setting("ai_provider", prov)
        self.db.set_setting("ai_model", model.removeprefix("models/"))
        self.db.set_setting("ai_url", url)
        self.db.set_setting("ai_auto", "1" if d.get("auto") else "0")
        if key:
            self.db.set_setting("ai_key", key)
            self.db.set_setting("ai_key_for", prov)
        elif d.get("clear_key") or foreign:
            self.db.set_setting("ai_key", "")
            self.db.set_setting("ai_key_for", "")
        elif old_key:
            self.db.set_setting("ai_key_for", old_for)
        self._ai_limited_until = 0
        self.db.audit(actor["username"], "ia.configurada", prov, model)      # nunca a chave
        return self.ai_settings()

    def ai_connect(self, actor, d):
        """“Salvar e testar”: se o provedor recusar uma chave nova, a configuração que funcionava antes volta."""
        self.require(actor, "admin")
        before = {k: self.db.setting(k) for k in SETTINGS}
        worked = bool((self.ai_settings()["last_test"] or {}).get("ok"))
        self.ai_configure(actor, d)
        res = self.ai_test(actor)
        if not res["ok"] and res.get("status") in (400, 401, 403) and d.get("key") and worked:
            for k, v in before.items():
                self.db.set_setting(k, v)
            self.db.set_setting("ai_last_test", "")
            res.update(restored=True, detail=res["detail"] + ". A chave anterior, que funcionava, foi mantida")
        return res

    def _gemini_base(self):
        return (self.db.setting("ai_url") or GEMINI_URL).rstrip("/")

    def _gemini_error(self, status, text, headers=None):
        """Erro do Gemini em português, sem nunca repetir a chave."""
        try:
            err = json.loads(text).get("error", {})
        except (ValueError, AttributeError):
            err = {}
        msg, reason = str(err.get("message", ""))[:200], json.dumps(err.get("details", ""))
        key = self.db.setting("ai_key")
        if key:
            msg = msg.replace(key, MASK)
        said = f" Resposta do Google: “{msg}”" if msg else ""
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
            return self.Error("a chave de API do Gemini é inválida: gere outra em aistudio.google.com/app/apikey e cole inteira", 400)
        if status == 400 and "FAILED_PRECONDITION" in text:
            return self.Error("o plano gratuito do Gemini não está disponível para esta conta ou região; é preciso ativar o faturamento no AI Studio." + said, 400)
        if status == 401:
            return self.Error("o Google não aceitou esta chave (incompleta, apagada ou ainda não ativada). Crie uma nova no AI Studio e espere alguns minutos." + said, 401)
        if status == 403:
            return self.Error("a chave não tem permissão para a API do Gemini. No AI Studio, crie uma chave nova ou restrinja a sua só à Gemini API." + said, 403)
        if status == 404:
            return self.Error(f"modelo {self.db.setting('ai_model')} não encontrado: escolha outro na lista de modelos", 404)
        if status >= 500:
            return self.Error(f"o Gemini está instável agora ({status}); tente em alguns minutos", 502)
        return self.Error(f"o Gemini respondeu {status}: {msg or 'erro'}", 502)

    def _gemini_generate(self, system, prompt, max_tokens=700):
        model = self.db.setting("ai_model") or GEMINI_DEFAULT_MODEL
        endpoint = f"{self._gemini_base()}/v1beta/models/{model}:generateContent"
        headers = {"content-type": "application/json", "x-goog-api-key": self.db.setting("ai_key")}      # chave no cabeçalho, nunca na URL
        body = json.dumps({"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                           "generationConfig": {"maxOutputTokens": max_tokens + GEMINI_THINKING, "temperature": 0.2}}).encode()
        for attempt in (1, 2):
            status, text, hdrs = self._ai_http()("POST", endpoint, headers, body, timeout=45)
            if status in (500, 502, 503, 504) and attempt == 1:
                time.sleep(2)
                continue
            break
        if status != 200:
            raise self._gemini_error(status, text, hdrs)
        try:
            data = json.loads(text)
            cand = (data.get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought")).strip()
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
            bad = key_problem(prov, g("ai_url"), g("ai_key"))
            if bad:
                raise self.Error("a chave salva não foi enviada, porque " + bad, 400)
            if prov == "gemini":
                status, text, hdrs = self._ai_http()("GET", f"{self._gemini_base()}/v1beta/models?pageSize=200", {"x-goog-api-key": g("ai_key")}, None, timeout=20)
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

    def _ai_http(self):
        from .github import urllib_transport
        return self.ai_transport or urllib_transport

    def ai_complete(self, system, prompt, max_tokens=700):
        """Chamada genérica ao provedor configurado. Levanta Error se não houver IA configurada."""
        g = self.db.setting
        prov, model, key, url = g("ai_provider") or "none", g("ai_model"), g("ai_key"), g("ai_url")
        if prov == "none":
            raise self.Error("a IA não está configurada (Configurações → Assistente de IA)", 409)
        if key_problem(prov, url, key):
            raise self.Error("a chave da IA precisa ser colada de novo (Configurações → Assistente de IA)", 409)
        wait = int(self._ai_cooldown() - time.time())
        if wait > 0:
            raise self.Error(f"a IA está no limite de uso do plano; tente de novo em {wait} s", 429, {"retry_in": wait})
        if prov == "gemini":
            return self._gemini_generate(system, prompt, max_tokens)
        if prov == "anthropic":
            endpoint = (url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]}
        else:
            endpoint = (url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            headers = {"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})}
            body = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        status, text, _ = self._ai_http()("POST", endpoint, headers, json.dumps(body).encode())
        if status == 429:
            self._ai_limited_until = time.time() + 60
            raise self.Error("a IA recusou por limite de uso (429); tente de novo em 1 minuto", 429, {"retry_in": 60})
        if status != 200:
            raise self.Error({0: "sem conexão com o endereço da IA (confira a URL e se o serviço está ligado)", 401: "a IA recusou a chave (401): confira se ela foi colada inteira",
                              404: f"a IA não encontrou o modelo {model} neste endereço (404)"}.get(status, f"a IA respondeu {status}"), status if status == 401 else 502)
        try:
            data = json.loads(text)
            return (data["content"][0]["text"] if prov == "anthropic" else data["choices"][0]["message"]["content"]).strip()
        except (ValueError, KeyError, IndexError):
            raise self.Error("resposta inesperada da IA", 502) from None
