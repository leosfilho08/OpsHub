"""DevSecOps do painel: política (global/por aplicação), exceções com validade, registries privados, atestados de artefato (SBOM + assinatura),
endurecimento de runtime, auditoria de desvios, postura do host e rotação da chave mestra.

Honestidade sobre os limites:
- O atestado é uma assinatura HMAC interna (chave derivada da chave mestra). Prova que ESTE painel produziu aquele artefato e que ele não mudou
  entre o build e a publicação; NÃO é uma assinatura verificável por terceiros (Sigstore/cosign). Para isso há a verificação opcional com cosign.
- A varredura de código embutida é por padrões. Ferramentas externas (Trivy/Gitleaks/Semgrep) somam quando instaladas.
"""
import fnmatch
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from . import devsecops as ds, security
from .imagetrust import ImageTrustMixin
from .runtimesec import RuntimeSecMixin
from .words import count

WAIVER_FP = re.compile(r"^[A-Za-z0-9_.:@/*?+\-~\[\] ]{5,200}$")


PRESET_NAME = {"inherit": "herdada", "basic": "básica", "standard": "padrão", "strict": "estrita"}


def policy_note(pol, data, before=None) -> str:
    """Linha da auditoria: nível escolhido, opções diferentes dele e o motivo, só com o que existir."""
    name = lambda k: PRESET_NAME.get(k, k)  # noqa: E731
    parts = [f"política {name(pol['preset'])}" + (f" (antes {name(before)})" if before and before != pol["preset"] else "")]
    if pol["overrides"]:
        parts.append("ajustes: " + ", ".join(sorted(pol["overrides"])))
    reason = str((data or {}).get("reason", "")).strip()[:200]
    if reason:
        parts.append("motivo: " + reason)
    return "; ".join(parts)


class OsvCache:
    """Cache em SQLite das respostas da base OSV (7 dias): evita repetir consultas a cada publicação."""
    def __init__(self, db) -> None:
        self.db = db

    def __contains__(self, k) -> bool:
        return self.db.one("SELECT 1 FROM osv_cache WHERE id=? AND fetched>?", (k, time.time() - 7 * 86400)) is not None

    def __getitem__(self, k):
        r = self.db.one("SELECT data FROM osv_cache WHERE id=?", (k,))
        return json.loads(r["data"])

    def __setitem__(self, k, v) -> None:
        self.db.x("INSERT OR REPLACE INTO osv_cache(id,data,fetched) VALUES(?,?,?)", (k, json.dumps(v)[:200000], time.time()))


class SecOpsMixin(ImageTrustMixin, RuntimeSecMixin):
    osv_transport = None          # injetável (testes/ambientes sem internet)
    external_scan_fn = None       # injetável: (repo) -> (achados, linhas de log)

    # ------------------------------------------------------------------ política
    def sec_policy_global(self):
        raw = self.db.setting("security_policy")
        try:
            return ds.normalize_policy(json.loads(raw)) if raw else ds.normalize_policy({})
        except (ValueError, ds.PolicyError):
            return ds.normalize_policy({})

    def set_sec_policy_global(self, actor, data) -> dict[str, Any]:
        self.require(actor, "admin")
        try:
            pol = ds.normalize_policy(data)
        except ds.PolicyError as e:
            raise self.Error(str(e)) from None
        old = self.sec_policy_global()
        if ds.PRESET_ORDER.index(pol["preset"]) < ds.PRESET_ORDER.index(old["preset"]) and not str((data or {}).get("reason", "")).strip():
            raise self.Error("para afrouxar o preset da política global, informe o motivo (campo reason)")
        self.db.set_setting("security_policy", json.dumps(pol))
        self.db.audit(actor["username"], "seguranca.politica", "global", policy_note(pol, data, old['preset']))
        return self.sec_policy_view()

    def sec_policy_app(self, app):
        raw = app.get("sec_policy") or ""
        try:
            return ds.normalize_policy(json.loads(raw), for_app=True) if raw else None
        except (ValueError, ds.PolicyError):
            return None

    def set_sec_policy_app(self, actor, app_id, data) -> dict[str, Any]:
        self.require(actor, "admin")
        a = self.p.apps.get_app(app_id)
        self.p.apps.test_env_guard(a, ("sec_policy",))
        if data is None or data == {} or (data or {}).get("preset") == "inherit" and not (data or {}).get("overrides") and not any(((data or {}).get("runtime") or {}).values()) and not (data or {}).get("registry_allow"):
            self.db.x("UPDATE apps SET sec_policy='' WHERE id=?", (app_id,))
            self.db.audit(actor["username"], "seguranca.politica", a["name"], "volta a herdar a política global")
            return self.sec_policy_view(app_id)
        try:
            pol = ds.normalize_policy(data, for_app=True)
        except ds.PolicyError as e:
            raise self.Error(str(e)) from None
        self.db.x("UPDATE apps SET sec_policy=? WHERE id=?", (json.dumps(pol), app_id))
        self.db.audit(actor["username"], "seguranca.politica", a["name"], policy_note(pol, data))
        return self.sec_policy_view(app_id)

    def _repo_policy(self, app):
        try:
            return json.loads(app.get("sec_repo") or "{}")
        except ValueError:
            return {}

    def effective_policy(self, app=None):
        """Política em vigor: global → aplicação → opsteira.toml (que só pode endurecer)."""
        g = self.sec_policy_global()
        ap = self.sec_policy_app(app) if app else None
        rp = self._repo_policy(app) if app else {}
        eff = ds.resolve_policy(g, ap, rp.get("preset"))
        if rp.get("runtime"):
            try:
                eff["runtime"] = ds.merge_runtime(eff["runtime"], ds.normalize_runtime(rp["runtime"]))
            except ds.PolicyError:
                pass
        return eff

    def sec_policy_view(self, app_id=None) -> dict[str, Any]:
        out = {"presets": ds.PRESETS, "global": self.sec_policy_global()}
        if app_id:
            a = self.p.apps.get_app(app_id)
            out["app"] = self.sec_policy_app(a)
            out["repo"] = self._repo_policy(a)
        out["effective"] = {k: v for k, v in self.effective_policy(self.p.apps.get_app(app_id) if app_id else None).items() if not k.startswith("_")}
        return out

    # ------------------------------------------------------------------ exceções (waivers)
    def waivers_list(self, actor, app_id=None, include_inactive=False) -> list[Any]:
        self.require(actor, "viewer")
        now = time.time()
        rows = self.db.q("SELECT w.*, a.name AS app_name FROM waivers w LEFT JOIN apps a ON a.id=w.app_id ORDER BY w.id DESC LIMIT 500")
        if app_id:
            rows = [r for r in rows if r["app_id"] in (None, int(app_id))]
        for r in rows:
            r["state"] = "revogada" if r["revoked_at"] else ("expirada" if r["expires_at"] <= now else "ativa")
        return rows if include_inactive else [r for r in rows if r["state"] == "ativa"]

    def waiver_add(self, actor, d):
        """Exceção formal: administrador, motivo, VALIDADE obrigatória (dias, limitada pela política) e auditoria."""
        self.require(actor, "admin")
        fp = str(d.get("fingerprint", "")).strip()
        reason = str(d.get("reason", "")).strip()
        if not WAIVER_FP.match(fp) or fp.count(":") < 2:
            raise self.Error("fingerprint inválido: use categoria:regra:alvo (ex.: sca:CVE-2024-1234:lodash@4.17.20; aceita * )")
        cat = fp.split(":", 1)[0]
        if cat not in ("secrets", "history", "sast", "sca", "dockerfile", "tags", "pin", "registry", "runtime", "host", "supply"):
            raise self.Error("categoria inválida na exceção (secrets, history, sast, sca, dockerfile, tags, pin…)")
        if len(reason) < 10:
            raise self.Error("explique o motivo da exceção (mínimo 10 caracteres)")
        try:
            days = float(d.get("days"))
        except (TypeError, ValueError):
            raise self.Error("a validade (days) é obrigatória: toda exceção expira") from None
        app_id = d.get("app_id") or None
        a = self.p.apps.get_app(app_id) if app_id else None
        mx = self.effective_policy(a)["waiver_max_days"]
        if not 0 < days <= mx:
            raise self.Error(f"validade entre 1 e {count(mx, 'dia', 'dias')} (limite da política)")
        if fp.split(":", 2)[2].strip("*?") == "" and not app_id:
            raise self.Error("exceção global com alvo genérico (*) não é permitida: escolha uma aplicação ou o alvo específico")
        now = time.time()
        wid = self.db.x("INSERT INTO waivers(app_id,fingerprint,reason,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)", (app_id, fp, reason[:500], actor["username"], now, now + days * 86400))
        self.db.audit(actor["username"], "seguranca.excecao.criada", fp, f"app={a['name'] if a else 'todas'} até {time.strftime('%d/%m/%Y', time.localtime(now + days * 86400))}: {reason[:200]}")
        return self.db.one("SELECT * FROM waivers WHERE id=?", (wid,))

    def waiver_revoke(self, actor, wid) -> None:
        self.require(actor, "admin")
        w = self.db.one("SELECT * FROM waivers WHERE id=?", (wid,))
        if not w:
            raise self.Error("exceção não encontrada", 404)
        self.db.x("UPDATE waivers SET revoked_at=?, revoked_by=? WHERE id=?", (time.time(), actor["username"], wid))
        self.db.audit(actor["username"], "seguranca.excecao.revogada", w["fingerprint"])

    def active_waivers(self) -> list[Any]:
        return self.db.q("SELECT * FROM waivers WHERE revoked_at IS NULL AND expires_at>?", (time.time(),))

    # ------------------------------------------------------------------ varredura (estágio "scan")
    def _osv_transport(self, method, url, body=None):
        return (self.osv_transport or ds.http_transport)(method, url, body)

    def run_scan(self, app, repo: Path, policy, log, dockerfile: Path) -> dict[str, Any]:
        """Segredos (código e histórico), SCA, SAST e Dockerfile ANTES do build. Devolve dict com achados e componentes."""
        res: dict[str, Any] = {"findings": [], "components": [], "ignored": 0, "notes": [], "tools": []}
        f = res["findings"]
        if policy["secrets"] != "off":
            for s in security.scan_secrets(repo):
                f.append(ds.finding("secrets", re.sub(r"\W+", "-", s["type"]).strip("-").lower(), "high", s["file"], f"{s['file']}:{s['line']}", f"possível segredo: {s['type']}", "remova do código, troque a credencial e use variáveis de ambiente"))
        if policy["history"] != "off":
            if (repo / ".git").exists():
                hist, note = ds.scan_history(repo, [(l, rx) for l, rx in security.SECRET_PATTERNS])
                if note:
                    res["notes"].append(note)
                for h in hist:
                    f.append(ds.finding("history", re.sub(r"\W+", "-", h["type"]).strip("-").lower(), "high", h["file"], f"{h['file']} (commit {h['commit']})", f"segredo no HISTÓRICO do Git: {h['type']}",
                                        "troque a credencial (ela já vazou) e, se quiser, reescreva o histórico (git filter-repo)"))
                shallow = (repo / ".git" / "shallow").exists()
                if shallow:
                    res["notes"].append("o clone é raso (shallow): só o histórico baixado foi analisado")
            else:
                res["notes"].append("sem pasta .git: histórico não analisado")
        if policy["sast"] != "off":
            fs, ig = ds.scan_sast(repo, policy["inline_ignore"])
            f += fs
            res["ignored"] = ig
        comps = []
        if policy["sca"] != "off" or policy["sbom"]:
            comps, hyg, notes = ds.scan_dependencies(repo)
            res["notes"] += notes
            if policy["sca"] != "off":
                f += hyg
                if comps and policy["sca_online"]:
                    vf, warn = ds.osv_lookup(comps, self._osv_transport, OsvCache(self.db))
                    f += vf
                    if warn:
                        res["notes"].append(warn)
                elif comps:
                    res["notes"].append("consulta OSV desligada (sca_online=false): só higiene de dependências")
        res["components"] = comps
        if dockerfile.exists() and any(policy[k] != "off" for k in ("tags", "pin_digest", "dockerfile")):
            _, df = ds.analyze_dockerfile(dockerfile, policy)
            f += df
        if policy.get("external_tools"):
            ex, tl = (self.external_scan_fn or ds.external_scans)(repo)
            f += ds.drop_repeated_secrets(f, ex)
            res["tools"] = tl
        # deduplicação por impressão digital
        seen, uniq = set(), []
        for x in f:
            k = (x["fp"], x["loc"])
            if k not in seen:
                seen.add(k)
                uniq.append(x)
        res["findings"] = uniq
        return res

    # ------------------------------------------------------------------ auditoria de runtime (desvio entre o que foi implantado e o que roda)
    CRIT_KINDS = ("privileged", "docker-sock", "host-net", "image-drift")

    # ------------------------------------------------------------------ achados contínuos (ligado em checks.run_checks)
    def _check_devsecops(self, F) -> None:
        now = time.time()
        for w in self.db.q("SELECT * FROM waivers WHERE revoked_at IS NULL AND expires_at>? AND expires_at<?", (now, now + 7 * 86400)):
            F(f"sec.waiver-expiring:{w['id']}", "supply", "low", f"Exceção de segurança expira em {count(max(0, int((w['expires_at'] - now) / 86400)), 'dia', 'dias')}", f"{w['fingerprint']} — {w['reason'][:120]}", "renove com justificativa ou corrija o problema que ela cobre", str(w["id"]))
        for w in self.db.q("SELECT * FROM waivers WHERE revoked_at IS NULL AND expires_at<=? AND expires_at>?", (now, now - 14 * 86400)):
            F(f"sec.waiver-expired:{w['id']}", "supply", "medium", "Exceção de segurança expirou: o bloqueio voltou a valer", f"{w['fingerprint']}", "corrija o achado ou crie uma nova exceção com justificativa", str(w["id"]))
        for r in self.db.q("SELECT id,name,last_error FROM registries WHERE last_error<>''"):
            F(f"sec.registry:{r['id']}", "supply", "medium", f"Registry '{r['name']}' falhou no último teste", r["last_error"][:200], "confira usuário/token e renove se expirou")
        for a in self.db.q("SELECT * FROM apps"):
            pol = self.effective_policy(a)
            mx = pol["secret_max_age_days"]
            if mx:
                for e in self.db.q("SELECT key, updated_at FROM envs WHERE app_id=? AND secret=1", (a["id"],)):
                    if not e["updated_at"]:
                        self.db.x("UPDATE envs SET updated_at=? WHERE app_id=? AND key=?", (now, a["id"], e["key"]))      # começa a contar agora
                    elif now - e["updated_at"] > mx * 86400:
                        F(f"sec.secret-age:{a['id']}:{e['key']}", "supply", "medium", f"{a['name']}: segredo {e['key']} não é trocado há {int((now - e['updated_at']) / 86400)} dias", f"política: máximo {mx} dias", "gere uma nova credencial, atualize a variável e reinicie a aplicação")
        for x in self.runtime_audit():
            F(x["key"], "runtime", x["severity"], x["title"], x["detail"], x["hint"], x["ref"])
        for h in self.host_posture():
            if h["ok"] is False:
                F(f"host.{h['id']}", "host", h["severity"], h["title"], h["detail"], h["hint"])

    # ------------------------------------------------------------------ rotação da chave mestra
    def rotate_master_key(self, actor) -> dict[str, Any]:
        """Gera chave nova, recifra tudo numa transação e grava a nova chave (a antiga fica em backup 0600). Só com a chave em arquivo."""
        self.require(actor, "admin")
        from .vault import NEXT_KEY, Vault, VaultError, write_key
        if not self.db.vault:
            raise self.Error("o painel está sem cofre")
        if self.db.key_source.startswith("env"):
            raise self.Error("a chave vem da variável PANEL_MASTER_KEY. Gere outra com `python3 -m panel master-key --new`, pare o painel, rode `PANEL_MASTER_KEY=atual PANEL_NEW_MASTER_KEY=nova python3 -m panel master-key --rotate` e troque a variável pela nova", 409)
        kf, bak = self.cfg.data_dir / "master.key", self.cfg.data_dir / f"master.key.{int(time.time())}.bak"
        try:
            new = Vault.from_text(Vault.generate_key())
            if kf.exists():
                write_key(bak, kf.read_text())
            # a chave nova vai para o disco antes de cifrar com ela: se a máquina cair no meio, o painel a encontra ao ligar (db.py)
            write_key(kf.with_name(NEXT_KEY), new.text() + "\n")
            n = self.rekey(new)
            os.replace(kf.with_name(NEXT_KEY), kf)
        except (VaultError, OSError) as e:
            raise self.Error(f"a chave não foi trocada: {e}") from None
        self.db.audit(actor["username"], "seguranca.chave_mestra_rotacionada", "", f"{n} segredo(s) recifrado(s); backup da chave antiga: {bak.name}")
        return {"reencrypted": n, "backup": bak.name}

    def rekey(self, new):
        """Cifra tudo com a chave nova e assina de novo os atestados, que a chave antiga assinou (o painel confia no próprio registro)."""
        n = self.db.rekey(new)
        for r in self.db.q("SELECT id,payload FROM artifacts"):
            self.db.x("UPDATE artifacts SET signature=? WHERE id=?", (self.db.vault.sign(r["payload"].encode()), r["id"]))
        return n

    # ------------------------------------------------------------------ resumo para a tela
    def devsecops_overview(self, actor) -> dict[str, Any]:
        self.require(actor, "viewer")
        now = time.time()
        return {"policy": self.sec_policy_view(), "waivers": {"active": len(self.active_waivers()), "expiring": self.db.one("SELECT COUNT(*) n FROM waivers WHERE revoked_at IS NULL AND expires_at>? AND expires_at<?", (now, now + 7 * 86400))["n"]},
                "registries": self.db.one("SELECT COUNT(*) n FROM registries")["n"], "artifacts": self.db.one("SELECT COUNT(*) n FROM artifacts")["n"],
                "signing": bool(self.db.vault), "tools": {t: bool(shutil.which(t)) for t in ("trivy", "gitleaks", "semgrep", "syft", "cosign")}}


def fp_match(pattern, fp):
    return fnmatch.fnmatchcase(fp, pattern)
