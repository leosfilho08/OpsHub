"""Duplicar uma aplicação e organizar a lista com etiquetas.

A cópia nasce com a mesma configuração e com vida própria: nada do que mudar em uma muda a outra. O que identifica a original não vai junto:
domínio, versões, logs, dados de volumes e de bancos, segredo do webhook.
"""
import json
import time
from typing import Any
from urllib.parse import urlsplit

from . import gitops
from .area import Area
from .db import ident
from .errors import PanelError
from .previews import BOT, DB_URL

COPIED = ("branch", "context_dir", "dockerfile", "container_port", "health_path", "kind", "schedule", "run_command", "compose_file", "compose_service", "replicas", "server_ids", "memory", "cpus",
          "test_image", "test_command", "custom_stages", "pipeline_toml", "pipeline_follow", "trivy", "trivy_block", "sec_policy", "require_ci", "require_approval", "backup_before_deploy", "release_command",
          "auto_deploy", "deploy_window", "strategy", "rollout", "terminal_enabled", "client_id", "tags", "alert_limits")
TEST_COLUMNS = ("name", "source", "kind", "config", "image", "command", "dir", "repo_url", "branch", "token", "opens_app", "env_keys", "moment", "schedule", "blocking", "enabled", "locked", "minutes", "memory")
MAX_TAGS, TAG_SIZE = 8, 30


def _host(url):
    """Servidor Git do endereço, para saber se o token ainda serve."""
    return (urlsplit(url).hostname or url.partition("@")[2].partition(":")[0] or "").lower()


class DuplicateMixin(Area):
    # ------------------------------------------------------------------ etiquetas
    def known_tags(self) -> list[Any]:
        """As etiquetas em uso, em ordem, sem repetir."""
        found = {t.casefold(): t for r in self.db.q("SELECT tags FROM apps WHERE tags NOT IN ('','[]')") for t in json.loads(r["tags"])}
        return sorted(found.values(), key=str.casefold)

    def clean_tags(self, tags) -> list[Any]:
        """Uma etiqueta que já existe mantém a grafia: «Loja» e «loja» são a mesma."""
        if not isinstance(tags, list):
            raise PanelError("etiquetas: envie uma lista")
        known, out = {t.casefold(): t for t in self.known_tags()}, {}
        for raw in tags:
            tag = " ".join(str(raw).split())
            if not tag:
                continue
            if len(tag) > TAG_SIZE or any(c in tag for c in ",;<>\""):
                raise PanelError(f"etiqueta inválida: {tag[:40]} (até {TAG_SIZE} caracteres, sem vírgula)")
            out.setdefault(tag.casefold(), known.get(tag.casefold(), tag))
        if len(out) > MAX_TAGS:
            raise PanelError(f"no máximo {MAX_TAGS} etiquetas por aplicação")
        return sorted(out.values(), key=str.casefold)

    # ------------------------------------------------------------------ duplicar
    @staticmethod
    def _duplicate_refusal(app) -> str:
        if app["preview_of"]:
            return "isto é uma cópia de outra aplicação: duplique a original"
        return "aplicativo do Catálogo: instale outro pelo Catálogo, com outro nome" if app["store_item"] else ""

    def duplicate_plan(self, app_id) -> dict[str, Any]:
        """O que a tela mostra antes: nome livre, o que há para copiar e o que não vai junto."""
        a = self.get_app(app_id)
        return {"refusal": self._duplicate_refusal(a), "name": self._free_name(a["slug"], "-copia"), "tests": self.db.one("SELECT COUNT(*) n FROM app_tests WHERE app_id=?", (app_id,))["n"],
                "envs": self.db.one("SELECT COUNT(*) n FROM envs WHERE app_id=?", (app_id,))["n"], "databases": [d["name"] for d in self._linked_databases(app_id)], "has_token": bool(a["git_token"]),
                "domain": a["domain"], "repo_url": gitops.redact_url(a["repo_url"]), "branch": a["branch"], "context_dir": a["context_dir"], "volumes": 0 if a["kind"] == "compose" else len(self.volumes(app_id))}

    def _linked_databases(self, app_id) -> list[Any]:
        return self.db.q("SELECT d.name, d.engine, d.container, x.env_name FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=? ORDER BY d.name", (app_id,))

    def duplicate_app(self, actor, app_id, d) -> dict[str, Any]:
        """Cria a cópia. Devolve o id, as variáveis que ficaram de fora, os avisos e a primeira publicação, se foi pedido."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if self._duplicate_refusal(a):
            raise PanelError(self._duplicate_refusal(a), 409)
        url = str(d.get("repo_url") or "").strip() or a["repo_url"]
        notes, keep_token = [], bool(a["git_token"]) and _host(url) == _host(a["repo_url"])
        if a["git_token"] and not keep_token:
            notes.append("O repositório é de outro servidor Git: cadastre o token dele em Configurar, Geral.")
        cid = self.create_app(actor, {"name": d.get("name"), "repo_url": url, "branch": str(d.get("branch") or "").strip() or a["branch"], "context_dir": str(d.get("context_dir") or "").strip() or a["context_dir"],
                                      **{k: a[k] for k in ("kind", "schedule", "run_command", "compose_file", "compose_service")}, "pipeline_follow": False, **({"git_token": a["git_token"]} if keep_token else {})})
        try:
            cols = {k: a[k] for k in COPIED if k not in ("branch", "context_dir")}
            if url == a["repo_url"]:
                cols["git_account"] = a["git_account"]
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in cols)} WHERE id=?", (*cols.values(), cid))
            if a["kind"] != "compose":
                for v in self.volumes(app_id):
                    self.db.x("INSERT INTO app_volumes(app_id,name,path) VALUES(?,?,?)", (cid, v["name"], v["path"]))
            skipped = self._duplicate_envs(app_id, cid) if d.get("env", True) else []
            if d.get("tests", True):
                self._duplicate_tests(actor, app_id, cid)
            if d.get("databases"):
                notes += self._duplicate_databases(actor, app_id, cid)
                skipped = [k for k in skipped if k not in {r["env_name"] for r in self._linked_databases(cid)}]
        except Exception:
            self.delete_app(BOT, cid)
            raise
        copy = self.get_app(cid)
        if a["domain"]:
            notes.append(f"O domínio {a['domain']} continua só na original.")
        self.db.audit(actor["username"], "app.duplicada", a["name"], copy["name"])
        return {"id": cid, "name": copy["name"], "skipped": skipped, "notes": notes, "deployment": self.p.deploys.start_deploy(actor["username"], cid) if d.get("deploy") else None}

    def _duplicate_envs(self, src, dst) -> list[Any]:
        """Variáveis próprias e grupos vinculados. As que apontam para um banco da original ficam de fora: a cópia não grava nos dados dela."""
        containers, skipped = [r["container"] for r in self._linked_databases(src)], []
        for e in self.db.q("SELECT key,value,secret FROM envs WHERE app_id=? ORDER BY key", (src,)):
            if DB_URL.match(e["value"]) or any(n in e["value"] for n in containers):
                skipped.append(e["key"])
                continue
            self.db.x("INSERT INTO envs(app_id,key,value,secret) VALUES(?,?,?,?)", (dst, e["key"], self.db.seal(e["value"]), e["secret"]))
        self.db.x("INSERT OR IGNORE INTO app_env_groups(app_id,group_id) SELECT ?,group_id FROM app_env_groups WHERE app_id=?", (dst, src))
        return skipped

    def _duplicate_tests(self, actor, src, dst) -> None:
        now = time.time()
        for t in self.db.q("SELECT * FROM app_tests WHERE app_id=? ORDER BY id", (src,)):
            values = [self.db.seal(t[k]) if k == "token" and t[k] else t[k] for k in TEST_COLUMNS]
            self.db.x(f"INSERT INTO app_tests(app_id,created_by,created_at,updated_at,{','.join(TEST_COLUMNS)}) VALUES(?,?,?,?{',?' * len(values)})", (dst, actor["username"], now, now, *values))

    def _duplicate_databases(self, actor, src, dst) -> list[Any]:
        """Um banco vazio do mesmo tipo para cada banco vinculado, na mesma variável."""
        notes, name = [], self.get_app(dst)["slug"]
        for i, r in enumerate(self._linked_databases(src)):
            new = f"{name[:34].rstrip('-')}-db{i + 1 if i else ''}"
            self.p.data.create_database(actor, new, r["engine"])
            self.p.data.link_database(actor, dst, self.db.one("SELECT id FROM databases WHERE name=?", (new,))["id"], r["env_name"])
            notes.append(f"Banco {new} criado vazio, no lugar de {r['name']}.")
        return notes
