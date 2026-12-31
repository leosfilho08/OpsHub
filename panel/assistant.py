"""Assistente de IA opcional: provedor, chave, teste de conexão e a chamada em si (o diagnóstico usa `ai_complete`)."""
import json
import re
import time
from typing import Any

from .area import Area
from .credentials import LABELS, TEMPORARY, failure_kind

LONG_ANSWER = 180          # segundos: escrever uma correção demora bem mais que explicar uma falha
GEMINI_URL = "https://generativelanguage.googleapis.com"
GEMINI_DEFAULT_MODEL = "gemini-flash-latest"       # apelido do Google que sempre aponta para o Flash atual (plano gratuito)
GEMINI_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"]
GEMINI_KEY = re.compile(r"[A-Za-z0-9_.\-]{30,300}")
GEMINI_THINKING = 3000      # os modelos Gemini "pensam" antes de responder, e esse texto sai do mesmo limite de tokens
MASK = "••••"
IDS = ("gemini", "anthropic", "openai")
LABEL = {"gemini": "Google Gemini", "anthropic": "Anthropic Claude", "openai": "OpenAI ou compatível"}
OFFICIAL = {"gemini": GEMINI_URL, "anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1"}


def key_problem(provider, url, key) -> str:
    """Motivo para nem tentar esta chave, ou "". Pega o caso comum de o navegador preencher o campo com uma senha salva:
    sem isto a senha da pessoa seria enviada ao provedor. Com endereço próprio (proxy da empresa) o formato é livre."""
    if provider != "gemini" or not key or (url and url.rstrip("/") != GEMINI_URL) or GEMINI_KEY.fullmatch(key):
        return ""
    return (f"isto não parece uma chave do Gemini: tem {len(key)} caracteres, e a de verdade tem perto de 40 ou mais e começa com “AIza” ou “AQ.”. "
            "Pode ser uma senha que o navegador preencheu sozinho; copie a chave no Google AI Studio e cole de novo")


class AssistantMixin(Area):
    """Cada provedor guarda a própria chave, modelo e endereço; um deles está em uso. Trocar de provedor não mexe na chave dos outros,
    e nenhum teste apaga credencial: só `ai_remove_key` faz isso."""
    _ai_limited_until: dict[str, float] = {}      # sempre trocado por um novo, nunca alterado no lugar
    ai_transport = None         # os testes trocam por um transporte falso
    AI_PROVIDERS: list[dict[str, Any]] = [{"id": "none", "label": "Desligada (somente regras)"},
                    {"id": "gemini", "label": "Google Gemini (AI Studio, tem plano gratuito)", "short": LABEL["gemini"], "default_model": GEMINI_DEFAULT_MODEL,
                     "models": GEMINI_MODELS, "key_url": "https://aistudio.google.com/app/apikey"},
                    {"id": "anthropic", "label": "Anthropic (Claude)", "short": LABEL["anthropic"], "default_model": "claude-sonnet-5-6",
                     "models": ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6"], "key_url": "https://platform.claude.com/settings/keys"},
                    {"id": "openai", "label": "Compatível com OpenAI (OpenAI, Ollama, vLLM, LM Studio…)", "short": LABEL["openai"],
                     "key_url": "https://platform.openai.com/api-keys"}]

    # ------------------------------------------------------------------ configuração guardada
    def _ai_migrate(self) -> None:
        """Até dezembro de 2026 havia uma chave só para todos os provedores: passa para o provedor dono dela."""
        g, s = self.db.setting, self.db.set_setting
        key, model, url = g("ai_key"), g("ai_model"), g("ai_url")
        if not (key or model or url):
            return
        owner, active = g("ai_key_for") or g("ai_provider"), g("ai_provider")
        if key and owner in IDS and not g("ai_key_" + owner):
            s("ai_key_" + owner, key)
        if active in IDS and not g("ai_cfg_" + active):
            s("ai_cfg_" + active, json.dumps({"model": model, "url": url}))
        for k in ("ai_key", "ai_model", "ai_url", "ai_key_for", "ai_last_test"):
            s(k, "")

    def _ai_config(self, prov) -> dict[str, Any]:
        """Tudo que a chamada precisa. Uso interno: contém a chave."""
        self._ai_migrate()
        c = json.loads(self.db.setting("ai_cfg_" + prov) or "{}") if prov in IDS else {}
        return {"provider": prov, "model": c.get("model", ""), "url": c.get("url", ""), "key": self.db.setting("ai_key_" + prov) if prov in IDS else ""}

    def ai_active(self) -> dict[str, Any]:
        return self._ai_config(self.db.setting("ai_provider") or "none")

    def ai_limited_for(self, prov=None) -> int:
        until = self._ai_limited_until.get(prov or self.db.setting("ai_provider"), 0)
        return max(0, int(until - time.time()))

    def _ai_limit(self, prov, seconds) -> None:
        self._ai_limited_until = {**self._ai_limited_until, prov: time.time() + seconds}

    def _ai_view(self, spec) -> dict[str, Any]:
        """Um provedor como a tela mostra: nunca inclui a chave."""
        c = self._ai_config(spec["id"])
        bad = key_problem(c["provider"], c["url"], c["key"])
        changed = max(self.db.setting_at("ai_cfg_" + c["provider"]) or 0, self.db.setting_at("ai_key_" + c["provider"]) or 0)
        cred = {**self.p.access.credential_info("ai:" + c["provider"], "ai_key_" + c["provider"]), **self.p.access.credential_checks("ai:" + c["provider"], changed)}
        last, wait = cred["last_test"], self.ai_limited_for(c["provider"])
        if bad:
            state, cred["hint"] = "invalid_key", ""
        elif not c["model"] or not (c["key"] or c["url"]):
            state = "saved" if c["key"] else "none"
        elif wait:
            state = "rate_limited"
        else:
            state = "saved" if not last else "connected" if last["ok"] else last["kind"]
        return {**spec, "model": c["model"], "url": c["url"], "official_url": OFFICIAL[c["provider"]], "credential": cred, "key_problem": bad, "state": state, "limited_for": wait,
                "seen_models": json.loads(self.db.setting("ai_models_" + c["provider"]) or "[]")}

    def ai_settings(self, actor=None) -> dict[str, Any]:
        self._ai_migrate()
        active = self.db.setting("ai_provider") or "none"
        views = [self._ai_view(p) if p["id"] in IDS else {**p, "state": "none"} for p in self.AI_PROVIDERS]
        cur = next((v for v in views if v["id"] == active and active in IDS), None)
        cred = cur["credential"] if cur else {"saved": False, "hint": "", "last_test": None}
        # os campos soltos descrevem o provedor em uso e mantêm a resposta que a API já dava
        return {"provider": active, "auto": self.db.setting("ai_auto") == "1", "fix": self.db.setting("ai_fix") == "1", "providers": views, "model": cur["model"] if cur else "", "url": cur["url"] if cur else "",
                "has_key": cred["saved"], "key_hint": cred["hint"], "key_problem": cur["key_problem"] if cur else "", "last_test": cred["last_test"], "limited_for": cur["limited_for"] if cur else 0}

    def _ai_known(self, prov):
        if prov not in IDS:
            raise self.Error("provedor inválido", 404)
        return prov

    def ai_save(self, actor, prov, d) -> dict[str, Any]:
        """Grava só o que veio: trocar o modelo não pede a chave, e trocar a chave não mexe no modelo."""
        self.require(actor, "admin")
        cur = self._ai_config(self._ai_known(prov))
        url = str(d["url"] or "").strip() if "url" in d else cur["url"]
        if url and not re.match(r"^https?://[^\s]+$", url):
            raise self.Error("URL inválida")
        default = next(p for p in self.AI_PROVIDERS if p["id"] == prov).get("default_model", "")
        model = (str(d["model"] or "").strip()[:100] if "model" in d else cur["model"]) or (default if prov == "gemini" or "model" not in d else "")
        if not model:
            raise self.Error("informe o modelo")
        if prov == "gemini" and not re.fullmatch(r"(models/)?[a-z0-9][a-z0-9.\-]{1,80}", model):
            raise self.Error("modelo inválido (ex.: gemini-flash-latest)")
        model = model.removeprefix("models/")
        key = str(d.get("key") or "").strip()
        key = "" if key == MASK else key
        if key and (len(key) > 300 or re.search(r"\s", key)):
            raise self.Error("chave inválida (sem espaços nem quebras de linha)")
        if key_problem(prov, url, key):
            raise self.Error(key_problem(prov, url, key))
        if prov == "gemini" and not key and not cur["key"]:
            raise self.Error("cole a chave de API do Google AI Studio")
        if (model, url) != (cur["model"], cur["url"]):
            self.db.set_setting("ai_cfg_" + prov, json.dumps({"model": model, "url": url}))
        if key:
            self.db.set_setting("ai_key_" + prov, key)
            self._ai_limit(prov, 0)             # o limite era da chave anterior
        if (self.db.setting("ai_provider") or "none") == "none" and not d.get("keep_off"):
            self.db.set_setting("ai_provider", prov)
        self.db.audit(actor["username"], "ia.chave_trocada" if key and cur["key"] else "ia.configurada", prov, model)      # nunca a chave
        return self.ai_settings()

    def ai_use(self, actor, d) -> dict[str, Any]:
        """Escolhe o provedor em uso (ou desliga) e se toda falha é analisada sozinha. Não mexe em chave nenhuma."""
        self.require(actor, "admin")
        if "provider" in d:
            prov = str(d["provider"] or "none")
            if prov != "none" and not self._ai_config(self._ai_known(prov))["model"]:
                raise self.Error("configure este provedor antes de usar", 409)
            self.db.set_setting("ai_provider", prov)
            self.db.audit(actor["username"], "ia.em_uso", prov)
        if "auto" in d:
            self.db.set_setting("ai_auto", "1" if d["auto"] else "0")
        if "fix" in d:
            self.db.set_setting("ai_fix", "1" if d["fix"] else "0")
            self.db.audit(actor["username"], "ia.correcao_por_pull_request", "", "ligada" if d["fix"] else "desligada")
        return self.ai_settings()

    def ai_remove_key(self, actor, prov) -> dict[str, Any]:
        """Remove a chave de um provedor. Se era o que estava em uso, a IA desliga; os outros continuam como estão."""
        self.require(actor, "admin")
        self._ai_migrate()
        self.db.set_setting("ai_key_" + self._ai_known(prov), "")
        self._ai_limit(prov, 0)
        if self.db.setting("ai_provider") == prov:
            self.db.set_setting("ai_provider", "none")
        self.db.audit(actor["username"], "ia.chave_removida", prov)
        return self.ai_settings()

    def ai_configure(self, actor, d):
        """Formato antigo da API (um provedor por vez): salva o provedor e o coloca em uso."""
        self.require(actor, "admin")
        self._ai_migrate()
        prov = str(d.get("provider", "none"))
        if prov != "none":
            self.ai_save(actor, prov, {k: d.get(k, "") for k in ("key", "url", "model")})
        elif d.get("clear_key") and self.db.setting("ai_provider") in IDS:
            self.ai_remove_key(actor, self.db.setting("ai_provider"))
        return self.ai_use(actor, {"provider": prov, "auto": bool(d.get("auto"))})

    def ai_connect(self, actor, d) -> dict[str, Any]:
        """Formato antigo de “salvar e testar”."""
        self.require(actor, "admin")
        prov = self._ai_known(str(d["provider"]))
        res = self.ai_test_provider(actor, prov, {k: d.get(k, "") for k in ("key", "url", "model")})
        self.ai_use(actor, {"provider": prov, "auto": bool(d.get("auto"))})
        return res

    # ------------------------------------------------------------------ chamadas ao provedor
    def _gemini_error(self, c, status, text):
        """Erro do Gemini em português, sem nunca repetir a chave."""
        try:
            err = json.loads(text).get("error", {})
        except (ValueError, AttributeError):
            err = {}
        msg, reason = str(err.get("message", ""))[:200], json.dumps(err.get("details", ""))
        if c["key"]:
            msg = msg.replace(c["key"], MASK)
        said = f" Resposta do Google: “{msg}”" if msg else ""

        def error(kind, text, code, **extra):
            return self.Error(text, code, {"kind": kind, **extra})
        if status == 0:
            return error("network", "sem conexão com a API do Gemini (rede, DNS ou proxy desta máquina)", 502)
        if status == 429:
            m = re.search(r'"retryDelay":\s*"(\d+)', reason)
            wait = int(m.group(1)) if m else 60
            self._ai_limit("gemini", min(wait, 3600))
            daily = "PerDay" in reason or "per day" in msg.lower()
            return error("rate_limited", "limite diário do plano gratuito do Gemini atingido; volta a funcionar amanhã (o contador zera à meia-noite do Pacífico)"
                         if daily else f"limite do plano gratuito do Gemini (requisições por minuto); tente de novo em {wait} s", 429, retry_in=wait)
        if status == 400 and ("API_KEY_INVALID" in reason or "API key not valid" in msg):
            return error("invalid_key", "a chave de API do Gemini é inválida: gere outra em aistudio.google.com/app/apikey e cole inteira", 400)
        if status == 400 and "FAILED_PRECONDITION" in text:
            return error("other", "o plano gratuito do Gemini não está disponível para esta conta ou região; é preciso ativar o faturamento no AI Studio." + said, 400)
        if status == 401:
            return error("auth", "o Google não aceitou esta chave (incompleta, apagada ou ainda não ativada). Crie uma nova no AI Studio e espere alguns minutos." + said, 401)
        if status == 403:
            return error("auth", "a chave não tem permissão para a API do Gemini. No AI Studio, crie uma chave nova ou restrinja a sua só à Gemini API." + said, 403)
        if status == 404:
            return error("model_unavailable", f"modelo {c['model']} não encontrado: escolha outro na lista de modelos", 404)
        if status >= 500:
            return error("provider_down", f"o Gemini está instável agora ({status}); tente em alguns minutos", 502)
        return error("other", f"o Gemini respondeu {status}: {msg or 'erro'}", 502)

    def _gemini_generate(self, c, system, prompt, max_tokens=700) -> str:
        endpoint = f"{(c['url'] or GEMINI_URL).rstrip('/')}/v1beta/models/{c['model'] or GEMINI_DEFAULT_MODEL}:generateContent"
        headers = {"content-type": "application/json", "x-goog-api-key": c["key"]}      # chave no cabeçalho, nunca na URL
        body = json.dumps({"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                           "generationConfig": {"maxOutputTokens": max_tokens + GEMINI_THINKING, "temperature": 0.2}}).encode()
        for attempt in (1, 2):
            status, text, _ = self._ai_http()("POST", endpoint, headers, body, timeout=45 if max_tokens <= 1000 else LONG_ANSWER)
            if status in (500, 502, 503, 504) and attempt == 1:
                time.sleep(2)
                continue
            break
        if status != 200:
            raise self._gemini_error(c, status, text)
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

    def ai_test(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        prov = self.db.setting("ai_provider") or "none"
        if prov == "none":
            raise self.Error("escolha um provedor e salve antes de testar", 409)
        return self.ai_test_provider(actor, prov)

    def _ai_list_models(self, c) -> list[Any]:
        """Só o Gemini: confirma a chave antes de gastar uma pergunta e devolve os modelos que ela enxerga."""
        status, text, _ = self._ai_http()("GET", f"{(c['url'] or GEMINI_URL).rstrip('/')}/v1beta/models?pageSize=200", {"x-goog-api-key": c["key"]}, None, timeout=20)
        if status != 200:
            raise self._gemini_error(c, status, text)
        ms = [m.get("name", "").removeprefix("models/") for m in json.loads(text).get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
        return sorted(m for m in ms if m.startswith("gemini"))[:60]

    def ai_test_provider(self, actor, prov, d=None) -> dict[str, Any]:
        """“Testar conexão”. Com `d`, salva antes ("Salvar e testar"); se o provedor recusar uma chave nova e a anterior funcionava, ela volta."""
        self.require(actor, "admin")
        before, worked = self._ai_config(self._ai_known(prov)), False
        if d:
            worked = bool((self._ai_view(next(p for p in self.AI_PROVIDERS if p["id"] == prov))["credential"]["last_test"] or {}).get("ok"))
            self.ai_save(actor, prov, d)
        c, t0 = self._ai_config(prov), time.time()
        res = {"provider": prov, "model": c["model"], "ok": False, "models": [], "at": t0, "kind": "ok"}
        try:
            bad = key_problem(prov, c["url"], c["key"])
            if bad:
                raise self.Error("a chave salva não foi enviada, porque " + bad, 400, {"kind": "invalid_key"})
            if not (c["key"] or c["url"]):
                raise self.Error("cadastre a chave antes de testar", 409, {"kind": "invalid_key"})
            if prov == "gemini":
                res["models"] = self._ai_list_models(c)
                self.db.set_setting("ai_models_gemini", json.dumps(res["models"]))
            answer = self.ai_complete("Responda só com a palavra pedida.", "Responda apenas: ok", max_tokens=20, config=c)
            res.update(ok=True, answer=answer[:40], detail="conexão ok: o modelo respondeu")
        except self.Error as e:
            kind = e.extra.get("kind") or "other"
            res.update(detail=str(e), status=e.status, kind=kind, soft=kind in TEMPORARY, **({"retry_in": e.extra["retry_in"]} if e.extra.get("retry_in") else {}))
        res["latency_ms"] = int((time.time() - t0) * 1000)
        res["label"] = LABELS[res["kind"]]
        self.p.access.credential_record(actor["username"], "ai:" + prov, res["ok"], res["kind"], res["detail"], c["model"], res["latency_ms"])
        self.db.audit(actor["username"], "ia.testada", prov, "ok" if res["ok"] else res["detail"][:150])
        if res["kind"] in ("auth", "invalid_key") and worked and c["key"] != before["key"]:
            self.ai_save(actor, prov, {k: before[k] for k in ("key", "model", "url")})
            res.update(restored=True, detail=res["detail"] + ". A chave anterior, que funcionava, foi mantida")
        return res

    def _ai_http(self):
        from .github import urllib_transport
        return self.ai_transport or urllib_transport

    def ai_complete(self, system, prompt, max_tokens=700, config=None):
        """Pergunta ao provedor em uso (ou ao de `config`). Levanta Error se não houver IA configurada."""
        c = config or self.ai_active()
        prov, model, key, url = c["provider"], c["model"], c["key"], c["url"]
        if prov not in IDS:
            raise self.Error("a IA não está configurada (Integrações, Assistente de IA)", 409)
        if key_problem(prov, url, key):
            raise self.Error("a chave da IA precisa ser colada de novo (Integrações, Assistente de IA)", 409, {"kind": "invalid_key"})
        wait = self.ai_limited_for(prov)
        if wait > 0:
            raise self.Error(f"a IA está no limite de uso do plano; tente de novo em {wait} s", 429, {"kind": "rate_limited", "retry_in": wait})
        if prov == "gemini":
            return self._gemini_generate(c, system, prompt, max_tokens)
        if prov == "anthropic":
            endpoint = (url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            body = {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": prompt}]}
        else:
            endpoint = (url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            headers = {"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})}
            body = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        status, text, _ = self._ai_http()("POST", endpoint, headers, json.dumps(body).encode(), **({"timeout": LONG_ANSWER} if max_tokens > 1000 else {}))
        if status == 429:
            self._ai_limit(prov, 60)
            raise self.Error("a IA recusou por limite de uso (429); tente de novo em 1 minuto", 429, {"kind": "rate_limited", "retry_in": 60})
        if status != 200:
            kind = "model_unavailable" if status == 404 else failure_kind(status)
            text = {"network": "sem conexão com o endereço da IA (confira a URL e se o serviço está ligado)", "auth": f"a IA recusou a chave ({status}): confira se ela foi colada inteira",
                    "model_unavailable": f"a IA não encontrou o modelo {model} neste endereço (404)", "provider_down": f"{LABEL[prov]} está instável agora ({status}); tente em alguns minutos"}
            raise self.Error(text.get(kind, f"a IA respondeu {status}"), status if status == 401 else 502, {"kind": kind})
        try:
            data = json.loads(text)
            return (data["content"][0]["text"] if prov == "anthropic" else data["choices"][0]["message"]["content"]).strip()
        except (ValueError, KeyError, IndexError):
            raise self.Error("resposta inesperada da IA", 502) from None
