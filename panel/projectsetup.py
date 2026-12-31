"""Publicar um projeto inteiro de uma vez: frontend, backend e banco, com testes, migração, backup e variáveis já ligados.

Tudo passa pelas mesmas funções de quem faz passo a passo (create_app, create_database, test_save, set_env). Se uma parte falhar, o que esta
chamada criou é desfeito. As publicações saem em turnos, para o build de um projeto grande não tomar o computador das aplicações no ar."""
import threading
import time
from typing import Any

from . import testdetect
from .area import Area
from .apps import SLUG
from .errors import PanelError
from .firststeps import FRONT_KEY
from .previews import BOT
from .stackbase import KEEP, KEEP_NAME
from .stackdetect import PUBLIC_ENV

MAX_PARTS, AT_ONCE, MAX_TESTS = 12, 2, 10
FIELDS = ("context_dir", "kind", "container_port", "health_path", "release_command", "compose_file", "test_image", "test_command")


class ProjectSetupMixin(Area):
    def project_create(self, actor, d) -> dict[str, Any]:
        """{repo_url, branch, git_token, tag, parts: [...], deploy}. Cada parte: os campos da aplicação, `tests`, `block_tests`, `backup`, `keep` (guardar a pasta do banco em arquivo) e `env`,
        em que cada linha tem um `value`, um `database` (tipo do banco a criar) ou um `uses` (nome de outra parte)."""
        self.require(actor, "dev")
        if actor.get("client_id") is not None:
            raise PanelError("a equipe da plataforma publica projetos com várias partes", 403)
        parts = d.get("parts")
        if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS or not all(isinstance(p, dict) for p in parts):
            raise PanelError(f"escolha de 1 a {MAX_PARTS} partes do projeto")
        if not all(isinstance(p.get(k) or [], list) and all(isinstance(x, dict) for x in p.get(k) or []) for p in parts for k in ("env", "tests")):
            raise PanelError("variáveis e testes de cada parte: envie uma lista de objetos")
        names = [str(p.get("name") or "").strip().lower() for p in parts]
        self._check_part_names(names)
        base = {k: d[k] for k in ("repo_url", "branch", "git_token", "git_account") if d.get(k) is not None}
        tags = [str(d["tag"])] if d.get("tag") else []
        made, databases, notes = {}, {}, []
        try:
            for name, part in zip(names, parts):
                made[name] = self.create_app(actor, {**base, **{k: part[k] for k in FIELDS if part.get(k) not in (None, "")}, "name": name, "tags": tags,
                                                     **({"backup_before_deploy": True} if part.get("backup") else {})})
            for name, part in zip(names, parts):
                if part.get("keep"):
                    self.set_volumes(actor, made[name], [{"name": KEEP_NAME, "path": KEEP}])
                self._part_env(actor, made, name, part, databases, tags, notes)
                tests = [{**t, "name": str(t.get("name") or "").strip()} for t in list(part.get("tests") or [])[:MAX_TESTS]]
                for t in testdetect.distinct(tests):         # uma tela aberta antes da atualização ainda manda nomes repetidos
                    self.p.testing.test_save(actor, made[name], {**{k: t.get(k) for k in ("name", "image", "command", "dir")}, "source": "app", "moment": "before", "blocking": bool(part.get("block_tests"))})
        except Exception:
            self._undo_project(made, databases)
            raise
        order = sorted(names, key=lambda n: any(e.get("uses") for e in parts[names.index(n)].get("env") or []))      # primeiro quem as outras usam
        out: dict[str, Any] = {"apps": [{"id": made[n], "name": n} for n in names], "databases": [db["name"] for db in databases.values()], "notes": notes, "deployment": None}
        self.db.audit(actor["username"], "projeto.criado", (tags or names)[0], ", ".join(names + out["databases"]))
        if d.get("deploy", True):
            out.update(self._publish_in_turn(actor, [made[n] for n in order]))
        return out

    def _check_part_names(self, names) -> None:
        bad = next((n for n in names if not SLUG.match(n)), None)
        if bad is not None:
            raise PanelError(f"nome «{bad[:40]}»: use de 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name", "value": bad})
        if len(set(names)) != len(names):
            raise PanelError("cada parte precisa de um nome diferente")
        taken = self.db.one(f"SELECT name FROM apps WHERE slug IN ({','.join('?' * len(names))})", tuple(names))
        if taken:
            raise PanelError(f"já existe uma aplicação chamada {taken['name']}", 409, {"field": "name", "value": taken["name"]})

    def _part_env(self, actor, made, name, part, databases, tags, notes) -> None:
        """Variáveis de uma parte. Partes que pedem o mesmo tipo de banco usam o mesmo: é um projeto só."""
        plain = []
        for e in part.get("env") or []:
            key, engine, uses = str(e.get("key") or ""), e.get("database"), str(e.get("uses") or "")
            if engine:
                if engine not in databases:
                    databases[engine] = {"name": self._new_database_name(tags[0] if tags else name, engine, databases)}
                    databases[engine]["id"] = self.p.data.create_database(actor, databases[engine]["name"], engine)
                self.p.data.link_database(actor, made[name], databases[engine]["id"], key)
            elif uses:
                if uses not in made or uses == name:
                    raise PanelError(f"{key}: escolha uma das outras partes do projeto")
                plain.append({"key": key, "value": self._part_address(key, self.get_app(made[uses]), notes), "secret": False})
            elif str(e.get("value") or "").strip():
                plain.append({"key": key, "value": str(e["value"]).strip(), "secret": bool(e.get("secret", True))})
        if plain:
            self.set_env(actor, made[name], plain)

    def _part_address(self, key, target, notes) -> str:
        """Quem abre o endereço decide a forma dele: o navegador da pessoa usa o de fora; outro container, o nome dentro da rede do Docker."""
        if PUBLIC_ENV.match(key) or FRONT_KEY.search(key):
            notes.append(f"{key} ficou com o endereço deste servidor (porta {target['host_port']}). Quando cadastrar o domínio de {target['name']}, troque o valor e publique de novo.")
            return self.p.network.app_address(target)
        return f"http://tb-{target['slug']}:{target['container_port']}"

    def _new_database_name(self, base, engine, databases) -> str:
        """projeto-db; com mais de um tipo de banco, projeto-redis. Se já existir, ganha um número."""
        slug = "".join(c if c.isascii() and c.isalnum() else "-" for c in base.lower()).strip("-")[:30].strip("-") or "projeto"
        name, n, first = "", 1, f"{slug}-{engine if databases else 'db'}"
        while not name or self.db.one("SELECT 1 FROM databases WHERE name=?", (name,)):
            name, n = first if n == 1 else f"{first}-{n}", n + 1
        return name

    def _undo_project(self, made, databases) -> None:
        for aid in made.values():
            self.delete_app(BOT, aid)
        for db in databases.values():
            row = self.db.one("SELECT id,volume FROM databases WHERE name=?", (db["name"],))
            if row:
                self.p.data.delete_database(BOT, row["id"])
                self.engine.remove_volume(row["volume"])        # nasceu agora, vazio; com a senha antiga, atrapalharia a próxima tentativa

    def _publish_in_turn(self, actor, ids) -> dict[str, Any]:
        """A primeira publicação sai já; as outras, até duas ao mesmo tempo, conforme as anteriores terminam."""
        first = self.p.deploys.request_deploy(actor, ids[0], queue=True)        # fora do horário de publicar, espera a abertura

        def rest() -> None:
            for aid in ids[1:]:
                while len(self.p._running & set(ids)) >= AT_ONCE and not self.p.stop_flag.is_set():
                    time.sleep(0.5)
                if self.p.stop_flag.is_set():
                    return
                try:
                    self.p.deploys.request_deploy(actor, aid, queue=True)
                except PanelError as e:         # apagada ou já publicada enquanto esperava
                    self.db.audit("sistema", "projeto.publicacao_adiada", str(aid), str(e)[:200])
        if len(ids) > 1:
            t = threading.Thread(target=rest, daemon=True, name=f"projeto-{ids[0]}")
            t.start()
            self.p.threads.append(t)
        return first
