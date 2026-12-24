"""Bancos de dados gerenciados e seus vínculos com aplicações."""
import re
import secrets
import time

from .errors import PanelError

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
DB_ENGINES = {
    "postgres": dict(image="postgres:16-alpine", port=5432, mount="/var/lib/postgresql/data", scheme="postgres"),
    "mysql": dict(image="mysql:8.4", port=3306, mount="/var/lib/mysql", scheme="mysql"),
    "redis": dict(image="redis:7-alpine", port=6379, mount="/data", scheme="redis"),
}


class DatabasesMixin:
    def db_url(self, d):
        spec = DB_ENGINES[d["engine"]]
        host = d["container"]
        if d["engine"] == "redis":
            return f"redis://:{d['db_password']}@{host}:{spec['port']}/0"
        return f"{spec['scheme']}://{d['db_user']}:{d['db_password']}@{host}:{spec['port']}/{d['db_name']}"

    IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,120}(:[A-Za-z0-9._-]{1,80})?(@sha256:[a-f0-9]{64})?$")

    def create_database(self, actor, name, engine_name, storage_id=None, image=None, mount=None):
        """Cria o banco. Com `storage_id`, os dados ficam em <local>/terabits/db-<nome>/data (bind mount); sem ele, num volume nomeado do Docker."""
        self.require(actor, "dev")
        if engine_name not in DB_ENGINES:
            raise PanelError("motor inválido (postgres, mysql ou redis)")
        name = name.strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if self.db.one("SELECT id FROM databases WHERE name=?", (name,)):
            raise PanelError("já existe um banco com esse nome", 409)
        spec = DB_ENGINES[engine_name]
        image = image or spec["image"]
        mount = mount or spec["mount"]
        if not self.IMAGE_REF.match(image) or not re.match(r"^/[A-Za-z0-9._/-]{1,120}$", mount):
            raise PanelError("imagem ou pasta de dados inválida")
        self.image_policy_gate(image)
        loc = self.storage_check_for_install(int(storage_id)) if storage_id else None
        pw = secrets.token_urlsafe(18)
        user, dbn = "app", name.replace("-", "_")
        container, volume, data_base = f"tb-db-{name}", f"tb-db-{name}", ""
        if loc:
            ok, out = self.engine.ensure_dirs(loc["path"], [f"terabits/db-{name}/data"], image)
            if not ok:
                raise PanelError(f"não consegui criar a pasta de dados em {loc['path']}: {out}", 500)
            data_base, volume = f"{loc['path']}/terabits/db-{name}", f"{loc['path']}/terabits/db-{name}/data"
        port = self.free_port(15000)
        env, cmd = {}, None
        if engine_name == "postgres":
            env = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": pw, "POSTGRES_DB": dbn}
        elif engine_name == "mysql":
            env = {"MYSQL_ROOT_PASSWORD": pw, "MYSQL_DATABASE": dbn, "MYSQL_USER": user, "MYSQL_PASSWORD": pw}
        else:
            env = {"REDISCLI_AUTH": pw}
            cmd = ["redis-server", "--requirepass", pw, "--save", "300", "1", "--save", "60", "1000", "--appendonly", "no"]
        did = self.db.x("INSERT INTO databases(name,engine,container,volume,db_name,db_user,db_password,port,status,created_at,storage_id,data_base,image,mount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, engine_name, container, volume, dbn, user, self.db.seal(pw), port, "starting", time.time(), loc["id"] if loc else None, data_base, image, mount))
        ok, out = self.engine.start_db(container, image, env, volume, mount, port, spec["port"], cmd)
        self.db.x("UPDATE databases SET status=? WHERE id=?", ("running" if ok else "error", did))
        self.db.audit(actor["username"], "banco.criado", name, f"{engine_name} {image}" + (f" em {loc['name']} ({loc['path']})" if loc else ""))
        if not ok:
            raise PanelError(f"banco criado, mas falhou ao iniciar: {out}", 500)
        return did

    def _storage_label(self, sid):
        r = self.db.one("SELECT name, path FROM storage_locations WHERE id=?", (sid,)) if sid else None
        return {"id": sid, "name": r["name"], "path": r["path"]} if r else None

    def databases(self, actor):
        rows = self.db.q("SELECT * FROM databases ORDER BY name")
        out = []
        for d in rows:
            links = self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (d["id"],))
            out.append({"id": d["id"], "name": d["name"], "engine": d["engine"], "status": self.engine.status(d["container"]) if d["status"] != "error" else "error",
                        "host": d["container"], "port": d["port"], "local_port": d["port"], "links": links, "created_at": d["created_at"], "image": d["image"] or DB_ENGINES[d["engine"]]["image"],
                        "storage": self._storage_label(d["storage_id"]), "data_path": d["volume"] if str(d["volume"]).startswith("/") else "",
                        "url_masked": re.sub(r"(://[^:]*:)[^@]+@", r"\1••••@", self.db_url(d))})
        return out

    def _db(self, db_id):
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        return d

    def database_action(self, actor, db_id, action):
        self.require(actor, "dev")
        d = self._db(db_id)
        if action not in ("start", "stop", "restart"):
            raise PanelError("ação inválida")
        if action in ("start", "restart") and self.engine.status(d["container"]) == "absent":
            # o container não existe (falhou ao criar ou foi removido): recria com o mesmo volume e a mesma senha
            spec, pw, user, dbn = DB_ENGINES[d["engine"]], d["db_password"], d["db_user"], d["db_name"]
            env, cmd = {}, None
            if d["engine"] == "postgres":
                env = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": pw, "POSTGRES_DB": dbn}
            elif d["engine"] == "mysql":
                env = {"MYSQL_ROOT_PASSWORD": pw, "MYSQL_DATABASE": dbn, "MYSQL_USER": user, "MYSQL_PASSWORD": pw}
            else:
                env = {"REDISCLI_AUTH": pw}
                cmd = ["redis-server", "--requirepass", pw, "--save", "300", "1", "--save", "60", "1000", "--appendonly", "no"]
            ok, out = self.engine.start_db(d["container"], d["image"] or spec["image"], env, d["volume"], d["mount"] or spec["mount"], d["port"], spec["port"], cmd)
        else:
            ok, out = self.engine.container_action(d["container"], action)
        self.db.audit(actor["username"], f"banco.{action}", d["name"], "" if ok else out)
        if not ok:
            raise PanelError(f"falhou: {out}", 500)
        self.db.x("UPDATE databases SET status=? WHERE id=?", ("stopped" if action == "stop" else "running", db_id))
        return {"ok": True}

    def database_logs(self, actor, db_id):
        self.require(actor, "dev")
        return {"logs": self.engine.logs(self._db(db_id)["container"], 300)}

    def database_update(self, actor, db_id, d):
        """Edita o banco: limite de memória/CPU e política de reinício do container (os dados não são tocados)."""
        self.require(actor, "admin")
        row = self._db(db_id)
        out = self.docker_update(actor, row["container"], d)
        self.db.audit(actor["username"], "banco.editado", row["name"], str({k: d.get(k) for k in ("memory_mb", "cpus", "restart")}))
        return out

    def database_detail(self, actor, db_id):
        d = self._db(db_id)
        return {"limits": self.engine.container_limits(d["container"]), "links": self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (db_id,))}

    def database_reveal(self, actor, db_id):
        self.require(actor, "admin")
        d = self._db(db_id)
        self.db.audit(actor["username"], "banco.senha_revelada", d["name"])
        internal = self.db_url(d)
        local = internal.replace(f"@{d['container']}:{DB_ENGINES[d['engine']]['port']}", f"@127.0.0.1:{d['port']}")
        return {"url_internal": internal, "url_local": local, "user": d["db_user"], "password": d["db_password"], "database": d["db_name"]}

    def link_database(self, actor, app_id, db_id, env_name=None):
        self.require(actor, "dev")
        a = self.get_app(app_id)
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        env_name = env_name or ("REDIS_URL" if d["engine"] == "redis" else "DATABASE_URL")
        if not ENVKEY.match(env_name):
            raise PanelError("nome de variável inválido")
        self.db.x("INSERT OR REPLACE INTO app_databases(app_id,database_id,env_name) VALUES(?,?,?)", (app_id, db_id, env_name))
        self.db.audit(actor["username"], "banco.vinculado", f"{a['name']}↔{d['name']}", env_name)

    def unlink_database(self, actor, app_id, db_id):
        self.require(actor, "dev")
        self.db.x("DELETE FROM app_databases WHERE app_id=? AND database_id=?", (app_id, db_id))
        self.db.audit(actor["username"], "banco.desvinculado", f"{app_id}↔{db_id}")

    def delete_database(self, actor, db_id, delete_data=False):
        self.require(actor, "admin")
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        if self.db.one("SELECT 1 FROM app_databases WHERE database_id=?", (db_id,)):
            raise PanelError("desvincule o banco das aplicações antes de remover", 409)
        self.engine.stop(d["container"])
        note = "dados preservados"
        if delete_data and d["data_base"] and d["storage_id"]:
            loc = self.db.one("SELECT * FROM storage_locations WHERE id=?", (d["storage_id"],))
            if loc and d["data_base"] == f"{loc['path']}/terabits/db-{d['name']}":
                ok, out = self.engine.remove_dirs(loc["path"], f"terabits/db-{d['name']}", d["image"] or None)
                if not ok:
                    raise PanelError(f"o banco foi parado, mas não consegui apagar os dados: {out}", 500)
                note = "dados APAGADOS do disco"
        self.db.x("DELETE FROM databases WHERE id=?", (db_id,))
        self.db.audit(actor["username"], "banco.removido", d["name"], note + (f" ({d['data_base']})" if d["data_base"] else ""))
