"""Bancos de dados gerenciados e seus vínculos com aplicações."""
import json
import os
import re
import secrets
import time
from typing import Any

from . import dbengines, dbtrouble, legacy
from .area import Area
from .dbengines import DB_ENGINES, ENGINE_NAMES
from .db import next_id
from .diagnose import redact
from .errors import PanelError

ENGINE_LOGOS = {k: f"/img/catalog/{f}.svg" for k, f in (("postgres", "postgresql"), ("mysql", "mysql"), ("mariadb", "mariadb"), ("mongo", "mongodb"), ("redis", "redis"))}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class DatabasesMixin(Area):
    def db_url(self, d):
        return dbengines.url(d)

    IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,120}(:[A-Za-z0-9._-]{1,80})?(@sha256:[a-f0-9]{64})?$")

    def create_database(self, actor, name, engine_name, storage_id=None, image=None, mount=None, version="", store_item="") -> int:
        """Cria o banco. Com `storage_id`, os dados ficam em <local>/opsteira/db-<nome>/data (bind mount); sem ele, num volume nomeado do Docker."""
        self.require(actor, "dev")
        if engine_name not in DB_ENGINES:
            raise PanelError(f"motor inválido (use um destes: {ENGINE_NAMES})")
        name = name.strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        if self.db.one("SELECT id FROM databases WHERE name=?", (name,)):
            raise PanelError("já existe um banco com esse nome", 409, {"field": "name"})
        spec = DB_ENGINES[engine_name]
        if version and version not in dbengines.VERSIONS[engine_name]:
            raise PanelError(f"versão inválida (use uma destas: {', '.join(dbengines.VERSIONS[engine_name])})", 400, {"field": "version"})
        chosen = version and dbengines.VERSIONS[engine_name][version]
        if chosen and dbengines.needs_avx(chosen) and self.engine.no_avx():
            raise PanelError(f"o processador deste servidor não tem AVX, e o MongoDB {version} não liga sem ele: escolha a versão 4.4", 400, {"field": "version"})
        image = self.image_that_runs(image or chosen or spec["image"])
        mount = mount or spec["mount"]
        if not self.IMAGE_REF.match(image) or not re.match(r"^/[A-Za-z0-9._/-]{1,120}$", mount):
            raise PanelError("imagem ou pasta de dados inválida")
        self.p.security.image_policy_gate(image)
        loc = self.p.machines.storage_check_for_install(int(storage_id)) if storage_id else None
        pw = secrets.token_urlsafe(18)
        user, dbn = "app", name.replace("-", "_")
        container, volume, data_base = f"tb-db-{name}", f"tb-db-{name}", ""
        if loc:
            folder = legacy.data_folder(loc["path"], f"db-{name}")
            ok, out = self.engine.ensure_dirs(loc["path"], [f"{folder}/data"], image)
            if not ok:
                raise PanelError(f"não consegui criar a pasta de dados em {loc['path']}: {out}", 500)
            data_base, volume = f"{loc['path']}/{folder}", f"{loc['path']}/{folder}/data"
        port = self.p.apps.free_port("databases")
        env, cmd = dbengines.start_config({"engine": engine_name, "db_user": user, "db_password": pw, "db_name": dbn, "image": image})
        did = self.db.x(f"INSERT INTO databases(id,name,engine,container,volume,db_name,db_user,db_password,port,status,created_at,storage_id,data_base,image,mount,store_item) VALUES({next_id('databases', 'database')},?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, engine_name, container, volume, dbn, user, self.db.seal(pw), port, "starting", time.time(), loc["id"] if loc else None, data_base, image, mount, store_item))
        ok, out = self.engine.start_db(container, image, env, volume, mount, port, spec["port"], cmd)
        self.db.x("UPDATE databases SET status=?, start_error=? WHERE id=?", ("running" if ok else "error", "" if ok else redact(out), did))
        self.db.audit(actor["username"], "banco.criado", name, f"{engine_name} {image}" + (f" em {loc['name']} ({loc['path']})" if loc else ""))
        if not ok:
            raise PanelError(f"banco criado, mas falhou ao iniciar: {out}", 500)
        return did

    def _storage_label(self, sid) -> dict[str, Any] | None:
        r = self.db.one("SELECT name, path FROM storage_locations WHERE id=?", (sid,)) if sid else None
        return {"id": sid, "name": r["name"], "path": r["path"]} if r else None

    def databases(self, actor) -> list[Any]:
        rows, store = self.db.q("SELECT * FROM databases ORDER BY name"), self.p.apps.store_logos()
        out = []
        for d in rows:
            now = self.database_now(d)
            links = self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (d["id"],))
            out.append({"id": d["id"], "name": d["name"], "engine": d["engine"], "status": now["status"], "trouble": now["trouble"],
                        "host": d["container"], "inner_port": DB_ENGINES[d["engine"]]["port"], "env_name": DB_ENGINES[d["engine"]]["env"], "exposed": bool(d["origin"]) and json.loads(d["origin"])["expose"], "port": d["port"], "local_port": d["port"], "links": links, "created_at": d["created_at"], "pitr_days": d["pitr_days"], "pitr": d["engine"] == "postgres" and not d["origin"], "image": d["image"] or DB_ENGINES[d["engine"]]["image"],
                        "logo": store.get(d["store_item"], ("", ""))[1] or ENGINE_LOGOS.get(d["engine"], ""), "storage": self._storage_label(d["storage_id"]), "data_path": d["volume"] if str(d["volume"]).startswith("/") else "",
                        "url_masked": re.sub(r"(://[^:]*:)[^@]+@", r"\1••••@", self.db_url(d))})
        return out

    def _db(self, db_id):
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        return d

    def database_action(self, actor, db_id, action) -> dict[str, Any]:
        self.require(actor, "dev")
        d = self._db(db_id)
        if action not in ("start", "stop", "restart"):
            raise PanelError("ação inválida")
        if action in ("start", "restart") and self.engine.status(d["container"]) == "absent":
            # o container não existe (falhou ao criar ou foi removido): recria com o mesmo volume e a mesma senha
            ok, out = self._recreate_database(d)
            if ok:
                self.p.network.settle_database(d)
        else:
            ok, out = self.engine.container_action(d["container"], action)
        self.db.audit(actor["username"], f"banco.{action}", d["name"], "" if ok else out)
        self.db.x("UPDATE databases SET start_error=? WHERE id=?", ("" if ok else redact(out), db_id))
        if not ok:
            raise PanelError(f"falhou: {out}", 500)
        self.db.x("UPDATE databases SET status=? WHERE id=?", ("stopped" if action == "stop" else "running", db_id))
        return {"ok": True}

    # ------------------------------------------------------------------ quando o banco não liga
    def image_that_runs(self, image):
        """A imagem pedida, ou a 4.4 quando é um MongoDB que este processador não roda."""
        return dbengines.MONGO_NO_AVX if dbengines.needs_avx(image) and self.engine.no_avx() else image

    def database_now(self, d) -> dict[str, Any]:
        """{status, trouble}: `trouble` diz por que o banco não fica no ar e o que fazer; None quando está tudo certo ou alguém o parou."""
        image = d["image"] or DB_ENGINES[d["engine"]]["image"]
        if d["status"] == "error":
            return {"status": "error", "trouble": dbtrouble.explain(d["engine"], image, {"exit": 0, "oom": False}, d["start_error"])}
        f = self.engine.fate(d["container"])
        if f["status"] == "running" and f["restarts"] and f["up"] < dbtrouble.STEADY:
            f["status"] = "restarting"            # entre uma queda e outra ele aparece ligado por um instante
        if not dbtrouble.failing(f):
            return {"status": f["status"], "trouble": None}
        return {"status": f["status"], "trouble": dbtrouble.explain(d["engine"], image, f, self.engine.logs(d["container"], 80))}

    def database_switch(self, actor, db_id, version) -> dict[str, Any]:
        """Troca a versão de um banco que nunca chegou a ligar. Só com a pasta de dados vazia: outra versão não abre os arquivos que já existem."""
        self.require(actor, "admin")
        d = self._db(db_id)
        trouble = self.database_now(d)["trouble"]
        if not trouble or trouble["switch_to"] != version:
            raise PanelError("esta troca só vale para um banco que não liga por causa da versão", 409)
        image = dbengines.VERSIONS[d["engine"]][version]
        with self._only_one(d):
            ok, out = self.engine.pull_progress(image)
            if not ok and not self.engine.image_exists(image):
                raise PanelError(f"não consegui baixar {image}: {redact(out)[-300:]}", 502)
            self.engine.container_action(d["container"], "stop")
            names = self.engine.data_names(d["volume"], image)
            if names is None or set(names) - dbtrouble.EMPTY:
                self.engine.container_action(d["container"], "start")
                raise PanelError("não consegui olhar a pasta de dados; nada foi trocado" if names is None else
                                 f"já há dados deste banco, e o MongoDB {version} não abre os arquivos de outra versão. Nada foi trocado: restaure um backup em um banco novo", 409)
            self.db.x("UPDATE databases SET image=? WHERE id=?", (image, db_id))
            d = self._db(db_id)
            ok, out = self._recreate_database(d)
            self.db.x("UPDATE databases SET status=?, start_error=? WHERE id=?", ("running" if ok else "error", "" if ok else redact(out), db_id))
            self.db.audit(actor["username"], "banco.versao_trocada", d["name"], image if ok else out)
            if not ok:
                raise PanelError(f"falhou: {out}", 500)
            self.p.network.settle_database(d)
        return {"ok": True}

    def _recreate_database(self, d):
        spec = DB_ENGINES[d["engine"]]
        if d["origin"]:
            o = json.loads(d["origin"])
            return self.engine.start_service(d["container"], d["image"], o["env"], [tuple(p) for p in o["ports"]], [tuple(m) for m in o["mounts"]], o["command"], "1g", "0.0.0.0" if o["expose"] else "127.0.0.1")  # nosec B104 - escolha de quem instalou
        env, cmd = dbengines.start_config(d)
        history, extra = self.pitr_options(d)
        return self.engine.start_db(d["container"], d["image"] or spec["image"], env, d["volume"], d["mount"] or spec["mount"], d["port"], spec["port"], history or cmd, extra)

    def database_dirs(self, d, base) -> list[Any]:
        """Pastas de dados do banco dentro do local de armazenamento `base` (caminhos relativos)."""
        sources = [m[0] for m in json.loads(d["origin"])["mounts"]] if d["origin"] else [d["volume"]]
        return [os.path.relpath(s, base) for s in sources]

    # ------------------------------------------------------------------ bancos que vieram do catálogo como serviço
    def adopt_service_database(self, sid) -> int | None:
        """MariaDB ou MongoDB instalado como serviço passa a ser um banco do painel: backup automático, URL e vínculo.
        O container não é tocado; o jeito de recriá-lo fica guardado em `origin`. Devolve o id do banco, ou None se não der."""
        s = self.db.one("SELECT * FROM services WHERE id=?", (sid,))
        env, mounts = json.loads(s["env"] or "{}"), json.loads(s["mounts"] or "[]")
        info = dbengines.recognize(s["image"], env)
        if not info or not mounts or self.db.one("SELECT 1 FROM databases WHERE name=?", (s["name"],)):
            return None
        spec = DB_ENGINES[info["engine"]]
        ports = [(p["host_port"], p["container_port"], p["proto"]) for p in self.db.q("SELECT * FROM service_ports WHERE service_id=? ORDER BY container_port", (sid,))]
        port = next((h for h, c, _ in ports if c == spec["port"]), 0)
        source, mount = next((m for m in mounts if m[1] == spec["mount"]), mounts[0])
        origin = {"env": env, "command": json.loads(s["command"]) if s["command"] else None, "mounts": mounts, "ports": ports, "expose": bool(s["expose"])}
        with self.db.lock:
            did = self.db.x(f"INSERT INTO databases(id,name,engine,container,volume,db_name,db_user,db_password,port,status,created_at,storage_id,data_base,image,mount,origin,store_item) VALUES({next_id('databases', 'database')},?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (s["name"], info["engine"], s["container"], source, info["db_name"], info["db_user"], self.db.seal(info["db_password"]), port, s["status"], s["created_at"],
                             s["storage_id"], s["data_base"], s["image"], mount, self.db.seal(json.dumps(origin)), f"{s['source']}/{s['item_key']}" if s["item_key"] else ""))
            self.db.x("DELETE FROM service_ports WHERE service_id=?", (sid,))
            self.db.x("DELETE FROM services WHERE id=?", (sid,))
        self.db.audit("sistema", "banco.integrado", s["name"], f"{spec['label']} do catálogo agora tem backup automático")
        return did

    def _adopt_catalog_databases(self) -> None:
        """Quem já tinha instalado MariaDB ou MongoDB ganha o backup automático ao atualizar o painel."""
        for s in self.db.q("SELECT id FROM services WHERE is_db=1"):
            self.adopt_service_database(s["id"])

    def database_logs(self, actor, db_id) -> dict[str, Any]:
        self.require(actor, "dev")
        return {"logs": self.engine.logs(self._db(db_id)["container"], 300)}

    def database_update(self, actor, db_id, d):
        """Edita o banco: limite de memória/CPU e política de reinício do container (os dados não são tocados)."""
        self.require(actor, "admin")
        row = self._db(db_id)
        out = self.p.machines.docker_update(actor, row["container"], d)
        self.db.audit(actor["username"], "banco.editado", row["name"], str({k: d.get(k) for k in ("memory_mb", "cpus", "restart")}))
        return out

    def database_detail(self, actor, db_id) -> dict[str, Any]:
        d = self._db(db_id)
        return {"limits": self.engine.container_limits(d["container"]), "links": self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (db_id,))}

    def database_reveal(self, actor, db_id) -> dict[str, Any]:
        self.require(actor, "admin")
        d = self._db(db_id)
        self.db.audit(actor["username"], "banco.senha_revelada", d["name"])
        internal = self.db_url(d)
        local = internal.replace(f"{d['container']}:{DB_ENGINES[d['engine']]['port']}", f"127.0.0.1:{d['port']}")
        return {"url_internal": internal, "url_local": local, "user": d["db_user"], "password": d["db_password"], "database": d["db_name"]}

    def link_database(self, actor, app_id, db_id, env_name=None) -> None:
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        self._same_org_database(a, d)
        env_name = env_name or self.p.apps.wanted_env(a, d["engine"])
        if not ENVKEY.match(env_name):
            raise PanelError("nome de variável inválido", 400, {"field": "env_name"})
        self.db.x("INSERT OR REPLACE INTO app_databases(app_id,database_id,env_name) VALUES(?,?,?)", (app_id, db_id, env_name))
        self.p.network.settle_database(d)
        self.db.audit(actor["username"], "banco.vinculado", f"{a['name']}↔{d['name']}", env_name)

    def _same_org_database(self, a, d) -> None:
        """Um banco usado por uma organização com rede separada não pode ser aberto para quem está fora dela."""
        for o in self.db.q("SELECT a.* FROM app_databases x JOIN apps a ON a.id=x.app_id WHERE x.database_id=? AND x.app_id<>?", (d["id"], a["id"])):
            if self.p.network.org_network(o) != self.p.network.org_network(a):
                raise PanelError(f"o banco {d['name']} já é usado por {o['name']}, que é de outra organização; crie um banco para esta aplicação", 409)

    def unlink_database(self, actor, app_id, db_id) -> None:
        self.require(actor, "dev")
        self.db.x("DELETE FROM app_databases WHERE app_id=? AND database_id=?", (app_id, db_id))
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if d:
            self.p.network.settle_database(d)
        self.db.audit(actor["username"], "banco.desvinculado", f"{app_id}↔{db_id}")

    def delete_database(self, actor, db_id, delete_data=False) -> None:
        self.require(actor, "admin")
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        if self.db.one("SELECT 1 FROM app_databases WHERE database_id=?", (db_id,)):
            raise PanelError("desvincule o banco das aplicações antes de remover", 409)
        if self._pitr_busy(db_id):
            raise PanelError("espere terminar a volta ao minuto deste banco antes de remover", 409)
        self.engine.stop(d["container"])
        note = "dados preservados"
        if delete_data and d["data_base"] and d["storage_id"]:
            loc = self.db.one("SELECT * FROM storage_locations WHERE id=?", (d["storage_id"],))
            rel = legacy.own_folder(loc["path"], d["data_base"], f"db-{d['name']}", f"svc-{d['name']}") if loc else None
            if rel:
                ok, out = self.engine.remove_dirs(loc["path"], rel, d["image"] or None)
                if not ok:
                    raise PanelError(f"o banco foi parado, mas não consegui apagar os dados: {out}", 500)
                note = "dados APAGADOS do disco"
                if d["pitr_days"]:
                    self.pitr_forget(d)
        self.pitr_drop_state(d)
        self.db.x("DELETE FROM databases WHERE id=?", (db_id,))
        self.db.x("DELETE FROM network_links WHERE kind='database' AND ref_id=?", (db_id,))
        self.db.audit(actor["username"], "banco.removido", d["name"], note + (f" ({d['data_base']})" if d["data_base"] else ""))
