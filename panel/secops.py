"""DevSecOps do painel: política (global/por aplicação), exceções com validade, registries privados, atestados de artefato (SBOM + assinatura),
endurecimento de runtime, auditoria de desvios, postura do host e rotação da chave mestra.

Honestidade sobre os limites:
- O atestado é uma assinatura HMAC interna (chave derivada da chave mestra). Prova que ESTE painel produziu aquele artefato e que ele não mudou
  entre o build e o deploy; NÃO é uma assinatura verificável por terceiros (Sigstore/cosign). Para isso há a verificação opcional com cosign.
- A varredura de código embutida é por padrões. Ferramentas externas (Trivy/Gitleaks/Semgrep) somam quando instaladas.
"""
import contextlib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import devsecops as ds
from . import security

WAIVER_FP = re.compile(r"^[A-Za-z0-9_.:@/*?+\-~\[\] ]{5,200}$")
HOST_RX = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,60}[a-z0-9])?(:\d{1,5})?$")


class OsvCache:
    """Cache em SQLite das respostas da base OSV (7 dias): evita repetir consultas a cada deploy."""
    def __init__(self, db):
        self.db = db

    def __contains__(self, k):
        return self.db.one("SELECT 1 FROM osv_cache WHERE id=? AND fetched>?", (k, time.time() - 7 * 86400)) is not None

    def __getitem__(self, k):
        r = self.db.one("SELECT data FROM osv_cache WHERE id=?", (k,))
        return json.loads(r["data"])

    def __setitem__(self, k, v):
        self.db.x("INSERT OR REPLACE INTO osv_cache(id,data,fetched) VALUES(?,?,?)", (k, json.dumps(v)[:200000], time.time()))


class SecOpsMixin:
    osv_transport = None          # injetável (testes/ambientes sem internet)
    external_scan_fn = None       # injetável: (repo) -> (achados, linhas de log)

    # ------------------------------------------------------------------ política
    def sec_policy_global(self):
        raw = self.db.setting("security_policy")
        try:
            return ds.normalize_policy(json.loads(raw)) if raw else ds.normalize_policy({})
        except (ValueError, ds.PolicyError):
            return ds.normalize_policy({})

    def set_sec_policy_global(self, actor, data):
        self.require(actor, "admin")
        try:
            pol = ds.normalize_policy(data)
        except ds.PolicyError as e:
            raise self.Error(str(e)) from None
        old = self.sec_policy_global()
        if ds.PRESET_ORDER.index(pol["preset"]) < ds.PRESET_ORDER.index(old["preset"]) and not str((data or {}).get("reason", "")).strip():
            raise self.Error("para afrouxar o preset da política global, informe o motivo (campo reason)")
        self.db.set_setting("security_policy", json.dumps(pol))
        self.db.audit(actor["username"], "seguranca.politica", "global", f"preset {old['preset']} → {pol['preset']}; ajustes: {sorted(pol['overrides'])}; motivo: {str((data or {}).get('reason', ''))[:200]}")
        return self.sec_policy_view()

    def sec_policy_app(self, app):
        raw = app.get("sec_policy") or ""
        try:
            return ds.normalize_policy(json.loads(raw), for_app=True) if raw else None
        except (ValueError, ds.PolicyError):
            return None

    def set_sec_policy_app(self, actor, app_id, data):
        self.require(actor, "admin")
        a = self.get_app(app_id)
        if data is None or data == {} or (data or {}).get("preset") == "inherit" and not (data or {}).get("overrides") and not any(((data or {}).get("runtime") or {}).values()) and not (data or {}).get("registry_allow"):
            self.db.x("UPDATE apps SET sec_policy='' WHERE id=?", (app_id,))
            self.db.audit(actor["username"], "seguranca.politica", a["name"], "volta a herdar a política global")
            return self.sec_policy_view(app_id)
        try:
            pol = ds.normalize_policy(data, for_app=True)
        except ds.PolicyError as e:
            raise self.Error(str(e)) from None
        self.db.x("UPDATE apps SET sec_policy=? WHERE id=?", (json.dumps(pol), app_id))
        self.db.audit(actor["username"], "seguranca.politica", a["name"], f"preset {pol['preset']}; ajustes: {sorted(pol['overrides'])}; motivo: {str((data or {}).get('reason', ''))[:200]}")
        return self.sec_policy_view(app_id)

    def _repo_policy(self, app):
        try:
            return json.loads(app.get("sec_repo") or "{}")
        except ValueError:
            return {}

    def effective_policy(self, app=None):
        """Política em vigor: global → aplicação → terabits.toml (que só pode endurecer)."""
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

    def sec_policy_view(self, app_id=None):
        out = {"presets": ds.PRESETS, "global": self.sec_policy_global()}
        if app_id:
            a = self.get_app(app_id)
            out["app"] = self.sec_policy_app(a)
            out["repo"] = self._repo_policy(a)
        out["effective"] = {k: v for k, v in self.effective_policy(self.get_app(app_id) if app_id else None).items() if not k.startswith("_")}
        return out

    # ------------------------------------------------------------------ exceções (waivers)
    def waivers_list(self, actor, app_id=None, include_inactive=False):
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
        a = self.get_app(app_id) if app_id else None
        mx = self.effective_policy(a)["waiver_max_days"]
        if not 0 < days <= mx:
            raise self.Error(f"validade entre 1 e {mx} dia(s) (limite da política)")
        if fp.split(":", 2)[2].strip("*?") == "" and not app_id:
            raise self.Error("exceção global com alvo genérico (*) não é permitida: escolha uma aplicação ou o alvo específico")
        now = time.time()
        wid = self.db.x("INSERT INTO waivers(app_id,fingerprint,reason,created_by,created_at,expires_at) VALUES(?,?,?,?,?,?)", (app_id, fp, reason[:500], actor["username"], now, now + days * 86400))
        self.db.audit(actor["username"], "seguranca.excecao.criada", fp, f"app={a['name'] if a else 'todas'} até {time.strftime('%d/%m/%Y', time.localtime(now + days * 86400))}: {reason[:200]}")
        return self.db.one("SELECT * FROM waivers WHERE id=?", (wid,))

    def waiver_revoke(self, actor, wid):
        self.require(actor, "admin")
        w = self.db.one("SELECT * FROM waivers WHERE id=?", (wid,))
        if not w:
            raise self.Error("exceção não encontrada", 404)
        self.db.x("UPDATE waivers SET revoked_at=?, revoked_by=? WHERE id=?", (time.time(), actor["username"], wid))
        self.db.audit(actor["username"], "seguranca.excecao.revogada", w["fingerprint"])

    def active_waivers(self):
        return self.db.q("SELECT * FROM waivers WHERE revoked_at IS NULL AND expires_at>?", (time.time(),))

    # ------------------------------------------------------------------ registries privados
    def registries_list(self, actor):
        self.require(actor, "admin")
        return self.db.q("SELECT id,name,host,username,created_at,last_ok,last_error FROM registries ORDER BY name")

    def registry_add(self, actor, d):
        self.require(actor, "admin")
        name, host, user, pw = (str(d.get(k, "")).strip() for k in ("name", "host", "username", "password"))
        host = host.lower()
        if not re.match(r"^[A-Za-z0-9 ._-]{1,40}$", name):
            raise self.Error("nome inválido")
        if not HOST_RX.match(host):
            raise self.Error("host inválido (ex.: ghcr.io, registry.exemplo.com:5000)")
        if not user or len(user) > 200 or not pw or len(pw) > 2000 or "\n" in pw or "\n" in user:
            raise self.Error("informe usuário e senha/token (sem quebra de linha)")
        if self.db.one("SELECT 1 FROM registries WHERE host=? OR name=?", (host, name)):
            raise self.Error("já existe um registry com esse nome ou host", 409)
        rid = self.db.x("INSERT INTO registries(name,host,username,secret,created_at) VALUES(?,?,?,?,?)", (name, host, user, self.db.seal(pw), time.time()))
        self.db.audit(actor["username"], "registry.criado", host, user)
        return {"id": rid, "name": name, "host": host, "username": user}

    def registry_delete(self, actor, rid):
        self.require(actor, "admin")
        r = self.db.one("SELECT host FROM registries WHERE id=?", (rid,))
        if not r:
            raise self.Error("registry não encontrado", 404)
        self.db.x("DELETE FROM registries WHERE id=?", (rid,))
        self.db.audit(actor["username"], "registry.removido", r["host"])

    def registry_test(self, actor, rid):
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM registries WHERE id=?", (rid,))
        if not r:
            raise self.Error("registry não encontrado", 404)
        with self.registry_scope(hosts={r["host"]}) as (cfg, errs):
            ok = cfg is not None and not errs
            msg = "; ".join(errs) if errs else "login ok"
        self.db.x("UPDATE registries SET last_ok=?, last_error=? WHERE id=?", (time.time() if ok else r["last_ok"], "" if ok else msg[:300], rid))
        self.db.audit(actor["username"], "registry.testado", r["host"], "ok" if ok else msg[:200])
        return {"ok": ok, "detail": msg}

    @contextlib.contextmanager
    def registry_scope(self, hosts=None, engine=None):
        """Pasta DOCKER_CONFIG isolada (0700) só com os logins necessários; a senha entra pela entrada padrão e a pasta é apagada ao sair.
        Devolve (pasta | None, [erros])."""
        regs = self.db.q("SELECT * FROM registries")
        if hosts is not None:
            regs = [r for r in regs if r["host"] in hosts]
        if not regs:
            yield None, []
            return
        eng = engine or self.engine
        d = tempfile.mkdtemp(prefix="tb-docker-")
        os.chmod(d, 0o700)
        errs = []
        try:
            for r in regs:
                ok, out = eng.login_registry(r["host"], r["username"], r["secret"], d)
                if not ok:
                    errs.append(f"login em {r['host']} falhou: {out}"[:300])
            yield d, errs
        finally:
            shutil.rmtree(d, ignore_errors=True)

    # ------------------------------------------------------------------ perfis seccomp
    def _seccomp_dir(self):
        d = self.cfg.data_dir / "seccomp"
        d.mkdir(exist_ok=True)
        os.chmod(d, 0o700)
        return d

    def seccomp_list(self, actor):
        self.require(actor, "admin")
        return self.db.q("SELECT name,sha256,created_by,created_at FROM seccomp_profiles ORDER BY name")

    def seccomp_put(self, actor, name, content):
        self.require(actor, "admin")
        if not ds.NAME_RX.match(name or "") or name in ("unconfined", "default"):
            raise self.Error("nome de perfil inválido (letras minúsculas, números, . _ -)")
        text = content if isinstance(content, str) else json.dumps(content)
        if len(text) > 200_000:
            raise self.Error("perfil muito grande (máximo 200 KB)")
        try:
            prof = json.loads(text)
        except ValueError:
            raise self.Error("o perfil precisa ser um JSON válido (formato do Docker)") from None
        if not isinstance(prof, dict) or prof.get("defaultAction") not in ("SCMP_ACT_ERRNO", "SCMP_ACT_KILL", "SCMP_ACT_KILL_PROCESS", "SCMP_ACT_TRAP", "SCMP_ACT_LOG", "SCMP_ACT_ALLOW") or not isinstance(prof.get("syscalls", []), list):
            raise self.Error("perfil seccomp inválido: precisa de defaultAction e syscalls")
        if prof["defaultAction"] == "SCMP_ACT_ALLOW" and not prof.get("syscalls"):
            raise self.Error("perfil que permite tudo sem restrições equivale a 'unconfined' e é recusado")
        h = hashlib.sha256(text.encode()).hexdigest()
        path = self._seccomp_dir() / f"{name}.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        self.db.x("INSERT OR REPLACE INTO seccomp_profiles(name,content,sha256,created_by,created_at) VALUES(?,?,?,?,?)", (name, text, h, actor["username"], time.time()))
        self.db.audit(actor["username"], "seccomp.perfil", name, h[:12])
        return {"name": name, "sha256": h}

    def seccomp_delete(self, actor, name):
        self.require(actor, "admin")
        self.db.x("DELETE FROM seccomp_profiles WHERE name=?", (name,))
        (self._seccomp_dir() / f"{name}.json").unlink(missing_ok=True)
        self.db.audit(actor["username"], "seccomp.removido", name)

    def seccomp_path(self, name):
        if not ds.NAME_RX.match(name or ""):
            return None
        p = self._seccomp_dir() / f"{name}.json"
        if not p.exists():
            r = self.db.one("SELECT content FROM seccomp_profiles WHERE name=?", (name,))
            if not r:
                return None
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(r["content"])
        return p

    # ------------------------------------------------------------------ opções de runtime (usadas em TODOS os caminhos que iniciam containers)
    def runtime_for(self, app, eng=None, log=None, local=True):
        """Opções de endurecimento para engine.start(runtime=…): rootfs somente leitura, tmpfs, seccomp/AppArmor, usuário, limite de processos e rede própria."""
        rt = self.effective_policy(app)["runtime"]
        out = {"read_only": bool(rt["read_only"]), "tmpfs": list(rt["tmpfs"]), "apparmor": rt["apparmor"], "user": rt["user"], "pids_limit": rt["pids_limit"]}
        say = log or (lambda m: None)
        if rt["seccomp"]:
            p = self.seccomp_path(rt["seccomp"]) if local else None
            if p:
                out["seccomp_path"] = str(p)
            else:
                say(f"⚠ perfil seccomp '{rt['seccomp']}' indisponível {'neste servidor' if not local else '(não cadastrado)'}; usando o padrão do Docker")
        if rt["network_isolation"] and eng is not None and not hasattr(eng, "ns"):
            net = f"tb-app-{app['slug']}"
            ok, msg = eng.ensure_net(net)
            if not ok:
                say(f"⚠ não foi possível criar a rede {net}: {msg}")
            else:
                for r in self.db.q("SELECT d.name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app["id"],)):
                    eng.connect_net(net, f"tb-db-{r['name']}")
                out["network"] = net
        return {k: v for k, v in out.items() if v not in ("", None, [], False) or k in ("pids_limit",)}

    def image_policy_gate(self, ref, app=None):
        """Bancos e serviços do catálogo também obedecem à política de imagens: registry fora da lista permitida ou tag mutável com `tags=block`."""
        pol = self.effective_policy(app)
        p = ds.parse_ref(ref)
        if not ds.registry_allowed(p, pol["registry_allow"]):
            raise self.Error(f"a política de segurança não permite imagens do registry {p['registry']}", 409)
        if pol["tags"] == "block" and ds.is_mutable(p):
            raise self.Error(f"a política de segurança bloqueia imagens com tag mutável ({ref}); use uma versão fixa (ex.: {p['repo'].split('/')[-1]}:1.2.3) ou o digest", 409)

    # ------------------------------------------------------------------ varredura (estágio "scan")
    def _osv_transport(self, method, url, body=None):
        return (self.osv_transport or ds.http_transport)(method, url, body)

    def run_scan(self, app, repo: Path, policy, log, dockerfile: Path):
        """Segredos (código e histórico), SCA, SAST e Dockerfile ANTES do build. Devolve dict com achados e componentes."""
        res = {"findings": [], "components": [], "ignored": 0, "notes": [], "tools": []}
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
            f += ex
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

    # ------------------------------------------------------------------ atestados (integridade build → deploy)
    def record_artifact(self, dep, app, image, image_id, scan, sbom_source="embutido"):
        sbom = ds.build_sbom(scan.get("components", []), app["slug"], (dep.get("commit_sha") or "")[:7] or "dev")
        raw = json.dumps(sbom, sort_keys=True, separators=(",", ":"))
        sha = hashlib.sha256(raw.encode()).hexdigest()
        d = self.cfg.data_dir / "sboms"
        d.mkdir(exist_ok=True)
        os.chmod(d, 0o700)
        fn = f"{dep['id']}.cdx.json"
        fd = os.open(d / fn, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(raw)
        payload = json.dumps({"v": 1, "deployment": dep["id"], "app": app["id"], "image": image, "image_id": image_id or "", "commit": dep.get("commit_sha") or "", "sbom_sha256": sha}, sort_keys=True, separators=(",", ":"))
        sig = self.db.vault.sign(payload.encode()) if self.db.vault else ""
        summary = scan.get("summary", {})
        self.db.x("INSERT OR REPLACE INTO artifacts(deployment_id,app_id,image,image_id,commit_sha,sbom_sha256,sbom_file,sbom_source,components,summary,payload,signature,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (dep["id"], app["id"], image, image_id or "", dep.get("commit_sha") or "", sha, fn, sbom_source, len(sbom["components"]), json.dumps(summary), payload, sig, time.time()))
        return {"sbom_sha256": sha, "components": len(sbom["components"]), "signed": bool(sig)}

    def verify_artifact(self, app_id, image, eng=None):
        """→ (estado, detalhe): ok | missing | tampered. Confere assinatura, campos, SBOM e o ID real da imagem no motor."""
        r = self.db.one("SELECT * FROM artifacts WHERE app_id=? AND image=? ORDER BY id DESC LIMIT 1", (app_id, image))
        if not r:
            return "missing", "sem atestado para esta imagem (build anterior ao recurso de atestado)"
        try:
            p = json.loads(r["payload"])
        except ValueError:
            return "tampered", "atestado ilegível"
        if self.db.vault:
            if not r["signature"] or not self.db.vault.verify(r["payload"].encode(), r["signature"]):
                return "tampered", "assinatura do atestado inválida (registro alterado ou chave mestra diferente)"
        for k, col in (("image", "image"), ("image_id", "image_id"), ("commit", "commit_sha"), ("sbom_sha256", "sbom_sha256")):
            if str(p.get(k, "")) != str(r[col] or ""):
                return "tampered", f"o campo {k} do atestado não confere com o registro"
        f = self.cfg.data_dir / "sboms" / (r["sbom_file"] or "x")
        if r["sbom_file"]:
            if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != r["sbom_sha256"]:
                return "tampered", "o SBOM guardado não confere com o atestado"
        if eng is not None and r["image_id"]:
            actual = eng.image_id(image)
            if actual and actual != r["image_id"]:
                return "tampered", f"a imagem no servidor ({actual[7:19]}) não é a que foi construída e atestada ({r['image_id'][7:19]})"
        self.db.x("UPDATE artifacts SET last_verified_at=?, last_verify='ok' WHERE id=?", (time.time(), r["id"]))
        return "ok", "atestado e imagem conferem" + ("" if self.db.vault else " (sem assinatura: cofre desligado)")

    def gate_artifact(self, app, image, eng, policy, log, label="deploy"):
        """Aplica a política `attest` (off/warn/block). Levanta PanelError(409) quando deve bloquear."""
        mode = policy["attest"]
        if mode == "off":
            return
        st, msg = self.verify_artifact(app["id"], image, eng)
        if st == "ok":
            log(f"✔ integridade do artefato ({label}): {msg}")
        elif st == "missing":
            log(f"⚠ integridade do artefato ({label}): {msg}")
        else:
            if mode == "block":
                raise self.Error(f"integridade do artefato violada ({label}): {msg}", 409)
            log(f"⚠ integridade do artefato ({label}): {msg} (política em modo aviso)")

    def artifacts_list(self, actor, app_id):
        self.require(actor, "viewer")
        self.get_app(app_id)
        rows = self.db.q("SELECT id,deployment_id,image,image_id,commit_sha,sbom_sha256,sbom_source,components,summary,signature,created_at,last_verified_at,last_verify FROM artifacts WHERE app_id=? ORDER BY id DESC LIMIT 50", (app_id,))
        for r in rows:
            r["signed"] = bool(r.pop("signature"))
            r["summary"] = json.loads(r["summary"] or "{}")
        return rows

    def sbom_get(self, actor, dep_id):
        self.require(actor, "viewer")
        r = self.db.one("SELECT sbom_file FROM artifacts WHERE deployment_id=?", (dep_id,))
        if not r or not r["sbom_file"]:
            raise self.Error("este deploy não tem SBOM", 404)
        p = self.cfg.data_dir / "sboms" / r["sbom_file"]
        if not p.exists():
            raise self.Error("arquivo do SBOM não encontrado", 404)
        return json.loads(p.read_text())

    def artifact_verify_now(self, actor, app_id):
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if not a["current_deployment_id"]:
            raise self.Error("a aplicação ainda não foi publicada", 409)
        cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],))
        st, msg = self.verify_artifact(app_id, cur["image"], self.engine)
        self.db.audit(actor["username"], "artefato.verificado", a["name"], f"{st}: {msg}")
        return {"state": st, "detail": msg, "image": cur["image"]}

    # ------------------------------------------------------------------ auditoria de runtime (desvio entre o que foi implantado e o que roda)
    CRIT_KINDS = ("privileged", "docker-sock", "host-net", "image-drift")

    def runtime_audit(self, apply_response=True):
        """Inspeciona os containers das aplicações e devolve achados; em modo `quarantine`, para o container com desvio crítico."""
        out = []
        for a in self.db.q("SELECT * FROM apps"):
            if not a["current_deployment_id"]:
                continue
            pol = self.effective_policy(a)
            cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],))
            art = self.db.one("SELECT image_id FROM artifacts WHERE app_id=? AND image=? ORDER BY id DESC LIMIT 1", (a["id"], (cur or {}).get("image", "")))
            try:
                act, _ = self.placements(a, persist=False)
            except Exception:  # noqa: BLE001
                continue
            for pl in act:
                if pl.get("k8s"):
                    continue
                try:
                    eng = self.engine.for_server(pl["server"])
                    info = eng.inspect_runtime(pl["name"])
                except Exception:  # noqa: BLE001
                    continue
                if not info:
                    continue
                f = []
                if info["privileged"]:
                    f.append(("privileged", "critical", "container PRIVILEGIADO", "dá ao container quase o mesmo poder do host"))
                extra_caps = [c for c in info["cap_add"] if c not in ("NET_BIND_SERVICE",)]
                if extra_caps:
                    f.append(("caps", "high", f"capacidades extras: {', '.join(extra_caps)}", "o painel sobe containers só com NET_BIND_SERVICE"))
                if any(m.rstrip("/").endswith("docker.sock") for m in info["mounts"]):
                    f.append(("docker-sock", "critical", "docker.sock montado no container", "controla o Docker do host (equivale a root)"))
                if info["network_mode"] == "host" or info["pid_mode"] == "host":
                    f.append(("host-net", "critical", "container usa a rede/PID do host", "isola menos do que o esperado"))
                if info["devices"]:
                    f.append(("devices", "high", "dispositivos do host expostos", "o painel não expõe dispositivos"))
                if pol["runtime"]["read_only"] and not info["read_only"]:
                    f.append(("rw-root", "medium", "rootfs gravável, mas a política exige somente leitura", "reaplique (reinicie) a aplicação"))
                if art and art["image_id"] and info["image_id"] and info["image_id"] != art["image_id"]:
                    f.append(("image-drift", "critical", "a imagem em execução não é a imagem atestada no deploy", "possível troca de imagem fora do painel"))
                if info["oom_killed"]:
                    f.append(("oom", "medium", "container foi encerrado por falta de memória (OOM)", "aumente o limite de memória ou corrija o vazamento"))
                if info["restart_count"] >= 5:
                    f.append(("restarts", "medium", f"{info['restart_count']} reinícios automáticos", "veja os logs: pode ser crash em laço"))
                for kind, sev, title, hint in f:
                    out.append({"key": f"runtime.{pl['name']}.{kind}", "category": "runtime", "severity": sev, "title": f"{a['name']}: {title}", "detail": f"container {pl['name']}", "hint": hint, "ref": pl["name"], "kind": kind, "_eng": eng, "_pol": pol, "_app": a})
        if apply_response:
            for x in out:
                if x["kind"] in self.CRIT_KINDS and x["_pol"]["runtime_response"] == "quarantine":
                    ok, msg = x["_eng"].container_action(x["ref"], "stop")
                    self.db.audit("sistema", "runtime.quarentena", x["ref"], f"{x['kind']} · parado={ok}")
                    self.notifier.send("alert.firing", f"Quarentena: {x['ref']} foi parado", f"{x['title']}\nA política exige resposta automática (runtime_response=quarantine). Reinicie pela aplicação após corrigir.")
                    x["detail"] += " · PARADO automaticamente (quarentena)"
        for x in out:
            for k in ("_eng", "_pol", "_app"):
                x.pop(k, None)
        return out

    # ------------------------------------------------------------------ postura do host (CIS-lite)
    def host_posture(self, root="/", engine=None):
        """Conferências simples de configuração do host/Docker. `root` é injetável nos testes. Cada item: {id, ok|None, severity, title, detail, hint}."""
        R = Path(root)
        res = []

        def add(i, ok, sev, title, detail="", hint=""):
            res.append({"id": i, "ok": ok, "severity": sev, "title": title, "detail": detail, "hint": hint})

        def mode(p):
            try:
                return (R / str(p).lstrip("/")).stat().st_mode & 0o777
            except OSError:
                return None
        info = None
        try:
            info = (engine or self.engine).daemon_info()
        except Exception:  # noqa: BLE001
            info = None
        if info is None:
            add("docker.info", None, "info", "Não foi possível ler a configuração do Docker", "docker info indisponível", "rode o painel num usuário do grupo docker")
        else:
            opts = " ".join(info.get("SecurityOptions") or [])
            add("docker.seccomp", "seccomp" in opts, "medium", "Perfil seccomp padrão do Docker ativo", opts[:120], "não use --security-opt seccomp=unconfined no daemon")
            add("docker.userns", "userns" in opts or "rootless" in opts, "low", "Remapeamento de usuários (userns) ou Docker rootless", "", "considere o modo rootless (docs.docker.com/engine/security/rootless)")
            add("docker.live-restore", bool(info.get("LiveRestoreEnabled")), "low", "live-restore ativo (containers sobrevivem a reinício do daemon)", "", 'adicione {"live-restore": true} em /etc/docker/daemon.json')
            add("docker.log", (info.get("LoggingDriver") or "") not in ("", "none"), "low", "Driver de log configurado", str(info.get("LoggingDriver")), "")
        sock = mode("/var/run/docker.sock")
        if sock is not None:
            add("docker.sock", sock & 0o007 == 0, "high", "docker.sock sem acesso para 'outros'", f"modo {oct(sock)}", "chmod 660 /var/run/docker.sock (grupo docker)")
        dj = mode("/etc/docker/daemon.json")
        if dj is not None:
            add("docker.daemon-json", dj & 0o022 == 0, "medium", "daemon.json não gravável por grupo/outros", f"modo {oct(dj)}", "chmod 644 /etc/docker/daemon.json")
        sshd = R / "etc/ssh/sshd_config"
        if sshd.exists():
            txt = sshd.read_text(errors="ignore")
            def opt(name, default):
                m = re.findall(rf"(?im)^\s*{name}\s+(\S+)", txt)
                return (m[-1] if m else default).lower()
            add("ssh.root", opt("PermitRootLogin", "prohibit-password") in ("no", "prohibit-password", "without-password"), "high", "SSH não permite login de root com senha", f"PermitRootLogin {opt('PermitRootLogin', '(padrão)')}", "defina PermitRootLogin no")
            add("ssh.password", opt("PasswordAuthentication", "yes") == "no", "medium", "SSH só com chave (sem senha)", f"PasswordAuthentication {opt('PasswordAuthentication', '(padrão: yes)')}", "defina PasswordAuthentication no depois de instalar sua chave")
        ufw = R / "etc/ufw/ufw.conf"
        if ufw.exists():
            add("fw.ufw", bool(re.search(r"(?im)^ENABLED=yes", ufw.read_text(errors="ignore"))), "medium", "Firewall (ufw) ativo", "", "sudo ufw enable (libere antes a porta do SSH)")
        ua = R / "etc/apt/apt.conf.d/20auto-upgrades"
        if ua.exists():
            add("os.unattended", 'Unattended-Upgrade "1"' in ua.read_text(errors="ignore"), "low", "Atualizações automáticas de segurança do sistema", "", "sudo dpkg-reconfigure -plow unattended-upgrades")
        d = self.cfg.data_dir
        dm = d.stat().st_mode & 0o777
        add("panel.data", dm & 0o077 == 0, "high", "Pasta de dados do painel só acessível pelo dono", f"modo {oct(dm)}", f"chmod 700 {d}")
        mk = d / "master.key"
        if mk.exists():
            m = mk.stat().st_mode & 0o777
            add("panel.master-key", m & 0o077 == 0, "critical", "master.key só legível pelo dono", f"modo {oct(m)}", f"chmod 600 {mk}")
        try:
            free = shutil.disk_usage(d).free / 1e9
            add("disk.free", free >= 5, "medium" if free >= 1 else "high", "Espaço livre em disco para builds e imagens", f"{free:.1f} GB livres", "limpe imagens antigas (docker image prune) ou aumente o disco")
        except OSError:
            pass
        return res

    # ------------------------------------------------------------------ achados contínuos (ligado em checks.run_checks)
    def _check_devsecops(self, F):
        now = time.time()
        for w in self.db.q("SELECT * FROM waivers WHERE revoked_at IS NULL AND expires_at>? AND expires_at<?", (now, now + 7 * 86400)):
            F(f"sec.waiver-expiring:{w['id']}", "supply", "low", f"Exceção de segurança expira em {max(0, int((w['expires_at'] - now) / 86400))} dia(s)", f"{w['fingerprint']} — {w['reason'][:120]}", "renove com justificativa ou corrija o problema que ela cobre", str(w["id"]))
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
    def rotate_master_key(self, actor):
        """Gera chave nova, recifra tudo numa transação e grava a nova chave (a antiga fica em backup 0600). Só com a chave em arquivo."""
        self.require(actor, "admin")
        from .vault import Vault, VaultError
        if not self.db.vault:
            raise self.Error("o painel está sem cofre")
        if self.db.key_source.startswith("env"):
            raise self.Error("a chave vem da variável PANEL_MASTER_KEY: gere uma nova (python -m panel master-key --new), atualize a variável e use `python -m panel master-key --rotate-env` com a chave antiga e a nova", 409)
        try:
            new = Vault.from_text(Vault.generate_key())
            kf = self.cfg.data_dir / "master.key"
            bak = self.cfg.data_dir / f"master.key.{int(time.time())}.bak"
            if kf.exists():
                fd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(kf.read_text())
            n = self.db.rekey(new)
            import base64
            tmp = kf.with_suffix(".new")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(base64.urlsafe_b64encode(new.key).decode().rstrip("=") + "\n")
            os.replace(tmp, kf)
        except VaultError as e:
            raise self.Error(str(e)) from None
        # atestados assinados com a chave antiga deixam de valer: reassina (o painel confia no próprio registro)
        for r in self.db.q("SELECT id,payload FROM artifacts"):
            self.db.x("UPDATE artifacts SET signature=? WHERE id=?", (self.db.vault.sign(r["payload"].encode()), r["id"]))
        self.db.audit(actor["username"], "seguranca.chave_mestra_rotacionada", "", f"{n} segredo(s) recifrado(s); backup da chave antiga: {bak.name}")
        return {"reencrypted": n, "backup": bak.name}

    # ------------------------------------------------------------------ resumo para a tela
    def devsecops_overview(self, actor):
        self.require(actor, "viewer")
        now = time.time()
        return {"policy": self.sec_policy_view(), "waivers": {"active": len(self.active_waivers()), "expiring": self.db.one("SELECT COUNT(*) n FROM waivers WHERE revoked_at IS NULL AND expires_at>? AND expires_at<?", (now, now + 7 * 86400))["n"]},
                "registries": self.db.one("SELECT COUNT(*) n FROM registries")["n"], "artifacts": self.db.one("SELECT COUNT(*) n FROM artifacts")["n"],
                "signing": bool(self.db.vault), "tools": {t: bool(shutil.which(t)) for t in ("trivy", "gitleaks", "semgrep", "syft", "cosign")}}


def fp_match(pattern, fp):
    return fnmatch.fnmatchcase(fp, pattern)
