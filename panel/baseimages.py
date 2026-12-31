"""Imagens base do Dockerfile sem esbarrar no limite de downloads do Docker Hub.

O Docker Hub limita downloads anônimos por IP (100 a cada 6 horas; com conta gratuita, 200 por conta). Cada deploy
consultava o Docker Hub de novo pela mesma imagem base, então várias publicações seguidas esgotavam o limite
("toomanyrequests"). Aqui:
  1. reaproveitamos a cópia local (o build do Docker usa a imagem local sem consultar o registry);
  2. baixamos uma vez, com login no Docker Hub se configurado e novas tentativas em erros passageiros de rede;
  3. se o Docker Hub recusar por limite, tentamos espelhos públicos (mirror.gcr.io, ECR Public) e marcamos a imagem com o
     nome original, para o FROM do Dockerfile continuar igual;
  4. se nada der certo, a mensagem diz exatamente o que fazer.
"""
import re
import time
from typing import Any

from .area import Area
from . import devsecops as ds

DEFAULT_MIRRORS = "mirror.gcr.io,public.ecr.aws/docker"
POLICIES = ("local_first", "always")
RATE_RX = re.compile(r"toomanyrequests|pull rate limit|increase-rate-limit|rate limit exceeded|429 Too Many Requests", re.I)
TRANSIENT_RX = re.compile(r"i/o timeout|TLS handshake timeout|connection reset|connection refused|unexpected EOF|\bEOF\b|"
                          r"503 Service Unavailable|502 Bad Gateway|500 Internal Server Error|net/http: request canceled|"
                          r"tempo esgotado|context deadline exceeded|temporary failure", re.I)
MIRROR_RX = re.compile(r"^[a-z0-9.-]+(:\d+)?(/[a-z0-9._-]+)*$")


def rate_limited(text) -> bool:
    return bool(RATE_RX.search(text or ""))


def rate_limit_message(ref, logged_in) -> str:
    if logged_in:
        how = ("a conta do Docker Hub configurada também atingiu o limite (200 downloads a cada 6 horas no plano gratuito). "
               "Aguarde algumas horas, ative o espelho em Integrações, Docker Hub e registries ou use um plano pago.")
    else:
        how = ("este IP atingiu o limite de downloads anônimos (100 a cada 6 horas). Como resolver: "
               "entre com uma conta gratuita em Integrações, Docker Hub e registries (o limite passa a ser da conta), "
               "ative o espelho público na mesma tela ou aguarde algumas horas.")
    return f"o Docker Hub recusou o download de {ref} por limite de downloads (toomanyrequests): {how}"


def mirror_refs(ref, mirrors) -> list[Any]:
    """Nomes da mesma imagem nos espelhos. Só faz sentido para imagens do Docker Hub."""
    p = ds.parse_ref(ref)
    if p["registry"] != "docker.io":
        return []
    suffix = p["repo"] + (":" + p["tag"] if p["tag"] else "") + ("@" + p["digest"] if p["digest"] else "")
    return [(m, f"{m}/{suffix}") for m in mirrors]


def parse_mirrors(text) -> list[Any]:
    out = []
    for m in re.split(r"[\s,]+", (text or "").strip().lower()):
        m = re.sub(r"^https?://", "", m).strip("/")
        if m and MIRROR_RX.match(m) and m not in out:
            out.append(m)
    return out


class BaseImagesMixin(Area):
    def base_image_settings(self) -> dict[str, Any]:
        g = self.db.setting
        pol = g("base_pull_policy") or "local_first"
        return {"policy": pol if pol in POLICIES else "local_first",
                "mirror_enabled": g("dockerhub_mirror_enabled") != "0",
                "mirrors": parse_mirrors(g("dockerhub_mirrors") or DEFAULT_MIRRORS),
                "retries": 3}

    def _dockerhub_login(self):
        return self.db.one("SELECT id,name,host,username,last_ok,last_error,created_at,updated_at FROM registries WHERE host IN ('docker.io','index.docker.io','registry-1.docker.io')")

    def dockerhub_info(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        s = self.base_image_settings()
        r = self._dockerhub_login()
        return {**s, "default_mirrors": parse_mirrors(DEFAULT_MIRRORS),
                "login": ({"username": r["username"], "id": r["id"], "last_ok": r["last_ok"], "last_error": r["last_error"],
                           "credential": {"saved": True, "hint": "", "updated_at": r["updated_at"] or r["created_at"], **self.p.access.credential_checks(f"registry:{r['id']}")}} if r else None)}

    def dockerhub_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        changes = []
        if "policy" in d:
            if d["policy"] not in POLICIES:
                raise self.Error("política inválida (local_first ou always)")
            self.db.set_setting("base_pull_policy", d["policy"])
            changes.append("politica=" + d["policy"])
        if "mirror_enabled" in d:
            self.db.set_setting("dockerhub_mirror_enabled", "1" if d["mirror_enabled"] else "0")
            changes.append("espelho=" + ("ligado" if d["mirror_enabled"] else "desligado"))
        if "mirrors" in d:
            raw = d["mirrors"] if isinstance(d["mirrors"], str) else ",".join(d["mirrors"] or [])
            ms = parse_mirrors(raw)
            bad = [m for m in re.split(r"[\s,]+", raw.strip()) if m and re.sub(r"^https?://", "", m.lower()).strip("/") not in ms]
            if bad:
                raise self.Error("espelho inválido: " + ", ".join(bad[:3]) + " (ex.: mirror.gcr.io)")
            self.db.set_setting("dockerhub_mirrors", ",".join(ms))
            changes.append("espelhos=" + ",".join(ms))
        if d.get("username") is not None or d.get("token"):
            user, tok = str(d.get("username") or "").strip(), str(d.get("token") or "")
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}", user):
                raise self.Error("informe o usuário do Docker Hub (não o e-mail)")
            cur = self._dockerhub_login()
            if not tok and not cur:
                raise self.Error("informe o token de acesso do Docker Hub")
            if len(tok) > 2000 or "\n" in tok or "\r" in tok:
                raise self.Error("token inválido (sem quebras de linha)")
            if cur:
                if tok:
                    self.db.x("UPDATE registries SET username=?, secret=?, updated_at=?, last_error='' WHERE id=?", (user, self.db.seal(tok), time.time(), cur["id"]))
                else:
                    self.db.x("UPDATE registries SET username=? WHERE id=?", (user, cur["id"]))
            else:
                name = "Docker Hub" if not self.db.one("SELECT 1 FROM registries WHERE name='Docker Hub'") else "Docker Hub (login)"
                self.db.x("INSERT INTO registries(name,host,username,secret,created_at,updated_at) VALUES(?,?,?,?,?,?)", (name, "docker.io", user, self.db.seal(tok), time.time(), time.time()))
            changes.append("login=" + user)
        self.db.audit(actor["username"], "dockerhub.configurado", "", "; ".join(changes))
        return self.dockerhub_info(actor)

    def dockerhub_logout(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._dockerhub_login()
        if r:
            self.db.x("DELETE FROM registries WHERE id=?", (r["id"],))
            self.p.access.credential_forget(f"registry:{r['id']}")
            self.db.audit(actor["username"], "dockerhub.login_removido", "docker.io", r["username"])
        return self.dockerhub_info(actor)

    def dockerhub_test(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._dockerhub_login()
        if not r:
            raise self.Error("nenhum login do Docker Hub configurado", 404)
        return self.registry_test(actor, r["id"])

    # ------------------------------------------------------------------ uso no pipeline
    def ensure_base_image(self, ref, cfg, log, engine=None, fresh=False) -> str:
        """Garante a imagem `ref` disponível localmente. Devolve uma frase curta de como foi obtida; levanta self.Error com
        a explicação quando não deu. `fresh`: consulta o registry mesmo com cópia local. Nunca tenta de novo um limite do Docker Hub no próprio Docker Hub (só piora)."""
        eng = engine or self.engine
        s = self.base_image_settings()
        local = eng.image_exists(ref)
        if local and s["policy"] == "local_first" and not fresh:
            return "cópia local reaproveitada (sem consultar o registry)"
        p = ds.parse_ref(ref)
        hub = p["registry"] == "docker.io"
        out, limited = "", False
        for attempt in range(1, s["retries"] + 1):
            ok, out = eng.pull(ref, cfg)
            if ok:
                return "baixada do registry" + (f" (na {attempt}ª tentativa)" if attempt > 1 else "")
            if rate_limited(out):
                limited = True
                break
            if not TRANSIENT_RX.search(out or "") or attempt == s["retries"]:
                break
            wait = 2 * attempt
            log(f"⚠ falha passageira ao baixar {ref} ({(out or '').strip()[-120:]}); nova tentativa em {wait}s")
            time.sleep(wait)
        if local:
            log(f"⚠ não foi possível atualizar {ref} ({'limite do Docker Hub' if limited else (out or '').strip()[-120:]}); usando a cópia local")
            return "cópia local reaproveitada (registry indisponível)"
        if hub and limited and s["mirror_enabled"]:
            for mirror, mref in mirror_refs(ref, s["mirrors"]):
                ok, mout = eng.pull(mref, None)
                if ok and eng.tag(mref, ref):
                    log(f"⚠ Docker Hub recusou por limite de downloads; {ref} veio do espelho {mirror} ({mref})")
                    return f"baixada do espelho {mirror} (Docker Hub no limite)"
                log(f"⚠ espelho {mirror} não tem {ref}: {(mout or '').strip()[-120:]}")
        if limited:
            raise self.Error(rate_limit_message(ref, bool(self._dockerhub_login())))
        raise self.Error((out or "falha desconhecida").strip()[-300:])
