"""Registries privados e a prova de que a imagem publicada é a que passou pela pipeline (atestado e assinatura)."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterator
from typing import Any

from . import devsecops as ds
from .area import Area
from .clientaccess import OWNER

HOST_RX = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,60}[a-z0-9])?(:\d{1,5})?$")
BUILT = re.compile(r"\btb/([a-z0-9-]+)(?:\.[a-z0-9_-]+)?(?::\d+-[0-9a-f]{7}|@sha256:)")      # imagem que o painel constrói: tb/<aplicação>:<publicação>-<commit>


class ImageTrustMixin(Area):
    # ------------------------------------------------------------------ registries privados
    def registries_list(self, actor) -> list[dict[str, Any]]:
        self.require(actor, "admin")
        rows = self.db.q("SELECT id,name,host,username,created_at,last_ok,last_error,updated_at FROM registries ORDER BY name")
        return [{**r, "credential": {"saved": True, "hint": "", "updated_at": r["updated_at"] or r["created_at"], **self.p.access.credential_checks(f"registry:{r['id']}")}} for r in rows]

    def registry_add(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name, host, user, pw = (str(d.get(k, "")).strip() for k in ("name", "host", "username", "password"))
        host = host.lower()
        if not re.match(r"^[A-Za-z0-9 ._-]{1,40}$", name):
            raise self.Error("nome inválido: use letras sem acento, números, espaço, ponto e traço", extra={"field": "name"})
        if not HOST_RX.match(host):
            raise self.Error("host inválido (ex.: ghcr.io, registry.exemplo.com:5000)", extra={"field": "host"})
        if not user or len(user) > 200 or not pw or len(pw) > 2000 or "\n" in pw or "\n" in user:
            raise self.Error("informe usuário e senha/token (sem quebra de linha)", extra={"field": "password" if user and len(user) <= 200 and "\n" not in user else "username"})
        if self.db.one("SELECT 1 FROM registries WHERE host=? OR name=?", (host, name)):
            raise self.Error("já existe um registry com esse nome ou host", 409, extra={"field": "host"})
        rid = self.db.x("INSERT INTO registries(name,host,username,secret,created_at,updated_at) VALUES(?,?,?,?,?,?)", (name, host, user, self.db.seal(pw), time.time(), time.time()))
        self.db.audit(actor["username"], "registry.criado", host, user)
        return {"id": rid, "name": name, "host": host, "username": user}

    def registry_update(self, actor, rid, d) -> dict[str, Any]:
        """Troca a senha ou o usuário sem recadastrar o registry."""
        self.require(actor, "admin")
        r = self.db.one("SELECT host,username FROM registries WHERE id=?", (rid,))
        if not r:
            raise self.Error("registry não encontrado", 404)
        user, pw = str(d.get("username") or r["username"]).strip(), str(d.get("password") or "").strip()
        if len(user) > 200 or len(pw) > 2000 or "\n" in pw + user:
            raise self.Error("usuário ou senha inválidos (sem quebra de linha)")
        self.db.x("UPDATE registries SET username=? WHERE id=?", (user, rid))
        if pw:
            self.db.x("UPDATE registries SET secret=?, updated_at=?, last_error='' WHERE id=?", (self.db.seal(pw), time.time(), rid))
        self.db.audit(actor["username"], "registry.atualizado", r["host"], user + (" (senha trocada)" if pw else ""))
        return {"ok": True}

    def registry_delete(self, actor, rid) -> None:
        self.require(actor, "admin")
        r = self.db.one("SELECT host FROM registries WHERE id=?", (rid,))
        if not r:
            raise self.Error("registry não encontrado", 404)
        self.db.x("DELETE FROM registries WHERE id=?", (rid,))
        self.p.access.credential_forget(f"registry:{rid}")
        self.db.audit(actor["username"], "registry.removido", r["host"])

    def registry_test(self, actor, rid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self.db.one("SELECT * FROM registries WHERE id=?", (rid,))
        if not r:
            raise self.Error("registry não encontrado", 404)
        with self.registry_scope(hosts={r["host"]}) as (cfg, errs):
            ok = cfg is not None and not errs
            msg = "; ".join(errs) if errs else "login ok"
        self.db.x("UPDATE registries SET last_ok=?, last_error=? WHERE id=?", (time.time() if ok else r["last_ok"], "" if ok else msg[:300], rid))
        self.p.access.credential_record(actor["username"], f"registry:{rid}", ok, "ok" if ok else "auth", msg)
        self.db.audit(actor["username"], "registry.testado", r["host"], "ok" if ok else msg[:200])
        return {"ok": ok, "detail": msg}

    @contextlib.contextmanager
    def registry_scope(self, hosts=None, engine=None) -> Iterator[Any]:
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

    def own_images_gate(self, text, app) -> None:
        """As imagens construídas aqui ficam todas no mesmo Docker. Uma aplicação de organização só usa, como base ou pronta, as da mesma organização."""
        owner = self._app_owner(app)
        if owner is None:
            return
        for slug in sorted(set(BUILT.findall(text))):
            other = self.db.one("SELECT * FROM apps WHERE slug=?", (slug,))
            if not other or self._app_owner(other) != owner:
                raise self.Error(f"a imagem tb/{slug} não é desta organização", 409)

    def _app_owner(self, app):
        """A organização da aplicação; a prévia e o teste seguem a de origem."""
        row = self.db.one(f"SELECT {OWNER} AS c FROM apps a WHERE a.id=?", (app["id"],))  # nosec B608: OWNER é constante
        return row and row["c"]

    def image_policy_gate(self, ref, app=None) -> None:
        """Bancos e serviços do catálogo também obedecem à política de imagens: registry fora da lista permitida ou tag mutável com `tags=block`."""
        pol = self.effective_policy(app)
        p = ds.parse_ref(ref)
        if not ds.registry_allowed(p, pol["registry_allow"]):
            raise self.Error(f"a política de segurança não permite imagens do registry {p['registry']}", 409)
        if pol["tags"] == "block" and ds.is_mutable(p):
            raise self.Error(f"a política de segurança bloqueia imagens com tag mutável ({ref}); use uma versão fixa (ex.: {p['repo'].split('/')[-1]}:1.2.3) ou o digest", 409)

    # ------------------------------------------------------------------ atestados (integridade build → deploy)
    def record_artifact(self, dep, app, image, image_id, scan, sbom_source="embutido") -> dict[str, Any]:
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

    def artifact_promote(self, tested, dep, app, image, image_id) -> dict[str, Any] | None:
        """O SBOM e o atestado da imagem testada passam a valer também para o nome dela na produção."""
        r = self.db.one("SELECT sbom_file,sbom_source,summary FROM artifacts WHERE deployment_id=?", (tested["id"],))
        path = self.cfg.data_dir / "sboms" / r["sbom_file"] if r and r["sbom_file"] else None
        if not path or not path.exists():
            return None
        found = [{**c, "dev": c.get("scope") == "optional"} for c in json.loads(path.read_text()).get("components", [])]
        return self.record_artifact(dep, app, image, image_id, {"components": found, "summary": json.loads(r["summary"] or "{}")}, r["sbom_source"])

    def _same_content(self, image, eng, attested) -> bool:
        """Servidores com versões diferentes do Docker dão Ids diferentes à mesma imagem. Vale se a cópia daqui é a atestada e o conteúdo das duas é igual."""
        if eng is self.engine or self.engine.image_id(image) != attested:
            return False
        here = self.engine.image_fingerprint(image)
        return bool(here) and here == eng.image_fingerprint(image)

    def verify_artifact(self, app_id, image, eng=None) -> tuple[str, str]:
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
            if actual and actual != r["image_id"] and not self._same_content(image, eng, r["image_id"]):
                return "tampered", f"a imagem no servidor ({actual[7:19]}) não é a que foi construída e atestada ({r['image_id'][7:19]})"
        self.db.x("UPDATE artifacts SET last_verified_at=?, last_verify='ok' WHERE id=?", (time.time(), r["id"]))
        return "ok", "atestado e imagem conferem" + ("" if self.db.vault else " (sem assinatura: cofre desligado)")

    def gate_artifact(self, app, image, eng, policy, log, label="deploy") -> None:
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

    def artifacts_list(self, actor, app_id) -> list[Any]:
        self.require(actor, "viewer")
        self.p.apps.get_app(app_id)
        rows = self.db.q("SELECT id,deployment_id,image,image_id,commit_sha,sbom_sha256,sbom_source,components,summary,signature,created_at,last_verified_at,last_verify FROM artifacts WHERE app_id=? ORDER BY id DESC LIMIT 50", (app_id,))
        for r in rows:
            r["signed"] = bool(r.pop("signature"))
            r["summary"] = json.loads(r["summary"] or "{}")
        return rows

    def sbom_get(self, actor, dep_id):
        self.require(actor, "viewer")
        r = self.db.one("SELECT sbom_file FROM artifacts WHERE deployment_id=?", (dep_id,))
        if not r or not r["sbom_file"]:
            raise self.Error("esta publicação não tem SBOM", 404)
        p = self.cfg.data_dir / "sboms" / r["sbom_file"]
        if not p.exists():
            raise self.Error("arquivo do SBOM não encontrado", 404)
        return json.loads(p.read_text())

    def artifact_verify_now(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        if not a["current_deployment_id"]:
            raise self.Error("a aplicação ainda não foi publicada", 409)
        cur = self.db.one("SELECT image FROM deployments WHERE id=?", (a["current_deployment_id"],))
        st, msg = self.verify_artifact(app_id, cur["image"], self.engine)
        self.db.audit(actor["username"], "artefato.verificado", a["name"], f"{st}: {msg}")
        return {"state": st, "detail": msg, "image": cur["image"]}
