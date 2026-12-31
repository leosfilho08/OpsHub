"""Instalações do catálogo em segundo plano: a pessoa clica em Instalar, vê o andamento e pode sair da tela (ou fechar o navegador).

Cada instalação é uma linha em `catalog_installs`. O número que muda toda hora (MB baixados) fica só em memória; o que importa para
continuar depois (etapa, resultado, erro) vai para o banco. Se o painel reiniciar no meio, ela aparece como interrompida e dá para tentar de novo."""
import json
import re
import threading
import time
from typing import Any

from . import inbox
from .area import Area
from .catalogart import logo_url
from .imagepull import friendly

STEPS = {"image": "Baixar a imagem", "container": "Criar o container", "check": "Conferir se ficou no ar", "deploy": "Publicar a aplicação", "copy": "Copiar os dados", "save": "Guardar uma cópia dos dados"}
WEIGHT = {"service": (("image", 80), ("container", 8), ("check", 12)), "app": (("image", 60), ("deploy", 40))}
WEIGHT["database"] = WEIGHT["service"]
WEIGHT["move"] = (("copy", 85), ("check", 15))
WEIGHT["update"] = (("image", 55), ("save", 20), ("container", 5), ("check", 20))
ACTIVE = ("queued", "running")
KEEP_DAYS = 7
PARALLEL = 2
DEPLOY_ALIVE = ("queued", "pending", "running", "waiting")


class Cancelled(Exception):
    pass


class CatalogInstallMixin(Area):
    install_watch = 8            # segundos olhando o container novo antes de dizer que deu certo

    def _installs_init(self) -> None:
        self._inst_live, self._inst_stop, self._inst_mu, self._inst_slots = {}, set(), threading.Lock(), threading.Semaphore(PARALLEL)
        if not self.p.owns_work:
            return
        self.db.x("UPDATE catalog_installs SET status='failed', finished_at=?, error=CASE kind WHEN 'update' THEN ? ELSE ? END WHERE status IN ('queued','running')",
                  (time.time(), "o painel foi reiniciado no meio da atualização; se o serviço estiver desligado, ligue e tente de novo (os dados de antes estão em Backups)",
                   "o painel foi reiniciado no meio da instalação"))
        self.db.x("DELETE FROM catalog_installs WHERE finished_at IS NOT NULL AND finished_at<?", (time.time() - KEEP_DAYS * 86400,))

    # ------------------------------------------------------------------ pedir, ver, cancelar
    def install_start(self, actor, item_id, d) -> int:
        """Confere tudo o que dá para conferir na hora (o erro aparece no formulário) e segue em segundo plano."""
        self.require(actor, "admin")
        item = self.catalog_item(item_id)
        with self._inst_mu:
            name = self.install_check(item, d)
            if self.db.one("SELECT 1 FROM catalog_installs WHERE name=? AND status IN ('queued','running')", (name,)):
                raise self.Error("já existe uma instalação em andamento com esse nome", 409)
            kind = "app" if item["stack"] else "database" if item["engine"] else "service"
            self.db.x("DELETE FROM catalog_installs WHERE name=? AND status NOT IN ('queued','running')", (name,))      # o aviso antigo não vale mais
            iid = self.db.x("INSERT INTO catalog_installs(name,title,item_id,kind,status,step,payload,created_by,created_at) VALUES(?,?,?,?,'queued','image',?,?,?)",
                            (name, item["title"], item_id, kind, self.db.seal(json.dumps({"item": item, "d": d})), actor["username"], time.time()))
        self.db.audit(actor["username"], "catalogo.instalacao_iniciada", name, f"{item['source']}/{item['key']}")
        self._install_spawn(iid, actor)
        return iid

    def service_move_start(self, actor, sid, storage_id) -> int:
        """Muda os dados de um serviço para outro local, com o mesmo acompanhamento de uma instalação."""
        self.require(actor, "admin")
        with self._inst_mu:
            r = self._svc(sid)
            old, new = self._move_check(r, storage_id)
            self.db.x("DELETE FROM catalog_installs WHERE name=? AND status NOT IN ('queued','running')", (r["name"],))
            iid = self.db.x("INSERT INTO catalog_installs(name,title,kind,status,step,payload,created_by,created_at) VALUES(?,?,'move','queued','copy',?,?,?)",
                            (r["name"], r["title"], json.dumps({"storage_id": new["id"]}), actor["username"], time.time()))
        self.db.audit(actor["username"], "servico.mudanca_de_local", r["name"], f"{old['path']} para {new['path']} (a cópia antiga fica)")
        self._install_spawn(iid, actor)
        return iid

    def _install_row(self, iid):
        r = self.db.one("SELECT * FROM catalog_installs WHERE id=?", (iid,))
        if not r:
            raise self.Error("instalação não encontrada", 404)
        return r

    def _install_logo(self, r):
        """Atualizar a loja refaz os números dos itens: o título confirma que ainda é o mesmo aplicativo."""
        i = self.db.one("SELECT id,logo FROM catalog_items WHERE id=? AND title=?", (r["item_id"], r["title"])) if r["item_id"] else None
        return logo_url(i["id"], i["logo"]) if i else ""

    def _install_view(self, r) -> dict[str, Any]:
        live = self._inst_live.get(r["id"], {}) if r["status"] in ACTIVE else {}
        steps, pct, reached = [], 0.0, False
        for key, weight in WEIGHT[r["kind"]]:
            if r["status"] == "done":
                state, part = "done", 1.0
            elif key == r["step"]:
                state, part, reached = {"queued": "pending", "running": "running"}.get(r["status"], "failed"), live.get("fraction", 0.0), True
            else:
                state, part = ("pending", 0.0) if reached else ("done", 1.0)
            pct += weight * part
            steps.append({"key": key, "label": STEPS[key], "state": state})
        return {"logo": self._install_logo(r), **{k: r[k] for k in ("id", "name", "title", "item_id", "kind", "status", "step", "error", "created_by", "created_at", "finished_at", "ref_kind", "ref_id")},
                "steps": steps, "percent": 100 if r["status"] == "done" else min(99, int(pct)), "progress": live, "stopping": r["id"] in self._inst_stop}

    def installs_list(self, actor) -> list[dict[str, Any]]:
        self.require(actor, "admin")
        return [self._install_view(r) for r in self.db.q("SELECT * FROM catalog_installs ORDER BY id DESC LIMIT 50")]

    def install_get(self, actor, iid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._install_row(iid)
        res = json.loads(r["result"] or "{}")
        if res.get("generated") and r["created_by"] != actor["username"]:
            res["generated"], res["hidden_passwords"] = {}, True          # os outros revelam pela tela do serviço, que fica na auditoria
        return dict(self._install_view(r), log=r["log"], result=res)

    def install_cancel(self, actor, iid) -> None:
        self.require(actor, "admin")
        with self._inst_mu:
            r = self._install_row(iid)
            if r["status"] not in ACTIVE:
                raise self.Error("esta instalação já terminou", 409)
            if r["kind"] == "move":
                raise self.Error("a cópia não pode ser interrompida no meio; espere terminar", 409)
            if r["kind"] == "update" and r["step"] != "image":
                raise self.Error("a troca já começou e não pode parar no meio; se a versão nova não ligar, a anterior volta sozinha", 409)
            if r["step"] != "image":
                raise self.Error("o download já acabou e o container está sendo criado; espere terminar e, se quiser, remova o serviço", 409)
            self._inst_stop.add(iid)
        self.db.audit(actor["username"], "catalogo.instalacao_cancelada", r["name"])

    def install_retry(self, actor, iid) -> None:
        self.require(actor, "admin")
        with self._inst_mu:
            r = self._install_row(iid)
            if r["status"] not in ("failed", "cancelled"):
                raise self.Error("só dá para repetir uma instalação que falhou ou foi cancelada", 409)
            if r["kind"] not in ("move", "update") and not self._install_target(r):
                p = json.loads(r["payload"])
                self.install_check(p["item"], p["d"])
            self.db.x("UPDATE catalog_installs SET status='queued', step=?, error='', result='', finished_at=NULL WHERE id=?", (WEIGHT[r["kind"]][0][0], iid))
        self._install_spawn(iid, actor)

    def install_dismiss(self, actor, iid) -> None:
        """Tira o aviso da lista; o que foi instalado continua onde está."""
        self.require(actor, "admin")
        if self._install_row(iid)["status"] in ACTIVE:
            raise self.Error("a instalação ainda está em andamento", 409)
        self.db.x("DELETE FROM catalog_installs WHERE id=?", (iid,))

    # ------------------------------------------------------------------ trabalho em segundo plano
    def _install_spawn(self, iid, actor) -> None:
        t = threading.Thread(target=self._install_run, args=(iid, {"username": actor["username"], "role": actor["role"]}), daemon=True, name=f"catalogo-{iid}")
        self.p.threads.append(t)
        t.start()

    def _install_log(self, iid, text) -> None:
        self.db.x("UPDATE catalog_installs SET log=substr(log || ?, -8000) WHERE id=?", (f"{time.strftime('%H:%M:%S')} {text}\n", iid))

    def _install_step(self, iid, step, text) -> None:
        with self._inst_mu:              # o cancelamento olha a etapa sob a mesma trava: ou ele chega antes, ou a etapa já mudou
            if step != "image" and iid in self._inst_stop:
                raise Cancelled
            self.db.x("UPDATE catalog_installs SET status='running', step=? WHERE id=?", (step, iid))
            self._inst_live[iid] = {"fraction": 0.0, "message": text}
        self._install_log(iid, text)

    def _install_run(self, iid, actor) -> None:
        r, status, error, result = self._install_row(iid), "failed", "", {}
        stopped = lambda: iid in self._inst_stop or self.p.stop_flag.is_set()      # noqa: E731
        got = False
        try:
            while not (got := self._inst_slots.acquire(timeout=0.5)):
                if stopped():
                    raise Cancelled
            result = self._install_work(r, actor, stopped)
            status = "done"
        except Cancelled:
            status, error = ("cancelled", "instalação cancelada") if iid in self._inst_stop else ("failed", "o painel foi desligado no meio da instalação")
        except self.Error as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001
            error = f"erro interno: {type(e).__name__}: {e}"
        finally:
            if got:
                self._inst_slots.release()
        self._install_log(iid, "Pronto." if status == "done" else f"Parou: {error}")
        target = self._install_target(r) or (None, None)
        self.db.x("UPDATE catalog_installs SET status=?, error=?, result=?, ref_kind=?, ref_id=?, finished_at=?, payload=CASE WHEN ?='done' THEN '' ELSE payload END WHERE id=?",
                  (status, error[:600], self.db.seal(json.dumps(result)), target[0], target[1], time.time(), status, iid))
        self._inst_live.pop(iid, None)
        self._inst_stop.discard(iid)
        if status != "cancelled":
            ok, about = status == "done", f"catalog:{r['name']}"
            done, failed = {"move": ("mudou de local", "não mudou de local"), "update": ("atualizado", "não foi atualizado")}.get(r["kind"], ("instalado", "não foi instalado"))
            inbox.settle(self.db, about)
            inbox.record(self.db, "catalog.installed" if ok else "catalog.failed", f"{r['title']} {done if ok else failed}", "" if ok else error, "#/catalog/installed", about=about)

    def _install_target(self, r) -> tuple[Any, Any] | None:
        """O que já foi criado com esse nome: (tipo, id) ou None. O nome é único, então é desta instalação."""
        for kind, sql in (("app", "SELECT id FROM apps WHERE slug=?"),) if r["kind"] == "app" else (("database", "SELECT id FROM databases WHERE name=?"), ("service", "SELECT id FROM services WHERE name=?")):
            hit = self.db.one(sql, (r["name"],))
            if hit:
                return kind, hit["id"]
        return None

    def _install_work(self, r, actor, stopped):
        iid, p = r["id"], json.loads(r["payload"])
        if r["kind"] == "move":
            return self._install_move(iid, r["name"], p["storage_id"])
        if r["kind"] == "update":
            return self._install_update(iid, r["name"], p["image"], actor["username"], stopped)
        item, target = p["item"], self._install_target(r)
        images = list(dict.fromkeys(s["image"] for s in item["stack"]["services"])) if item["stack"] else [item["image"]]
        self._install_step(iid, "image", "Conectando ao registry")
        for i, ref in enumerate(images):
            self._install_pull(iid, ref, i, len(images), stopped)
        if stopped():
            raise Cancelled
        if r["kind"] == "app":
            self._install_step(iid, "deploy", "Criando a aplicação")
            result = {"kind": "app", "id": target[1], "deployment": self.p.deploys.start_deploy(actor["username"], target[1], "manual"), "generated": {}, "ports": []} if target else self.install_item(actor, item, p["d"])
            self._install_follow_deploy(iid, result["deployment"])
            return result
        self._install_step(iid, "container", "Criando as pastas de dados e o container" if item["volumes"] else "Criando o container")
        if target:      # a tentativa anterior chegou a gravar o serviço: recria o container com as mesmas senhas e pastas
            kind, ref_id = target
            (self.p.data.database_action if kind == "database" else self.service_action)(actor, ref_id, "start")
            result = {"kind": kind, "id": ref_id, "generated": {}, "ports": self._install_ports(ref_id) if kind == "service" else [], "resumed": True}
        else:
            result = self.install_item(actor, item, p["d"])
        self._install_step(iid, "check", "Conferindo se o container continua ligado")
        self._install_watch(iid, result)
        return result

    def _install_move(self, iid, name, storage_id) -> dict[str, Any]:
        self._install_step(iid, "copy", "Parando o serviço")
        svc = self.db.one("SELECT * FROM services WHERE name=?", (name,))
        old, new = (self.db.one("SELECT * FROM storage_locations WHERE id=?", (x,)) for x in (svc["storage_id"], storage_id))
        if old["id"] != new["id"]:
            def say(text) -> None:
                self._inst_live[iid] = {"fraction": 0.0, "message": text, "unmeasured": True}
                self._install_log(iid, text)
            self.service_move(svc, old, new, say)
        result = {"kind": "service", "id": svc["id"], "generated": {}, "ports": [], "moved_from": svc["data_base"], "moved_to": self.db.one("SELECT data_base FROM services WHERE id=?", (svc["id"],))["data_base"]}
        self._install_step(iid, "check", "Conferindo se o container continua ligado")
        self._install_watch(iid, result)
        return result

    def _install_ports(self, sid) -> list[dict[str, Any]]:
        return [{"host": x["host_port"], "container": x["container_port"], "proto": x["proto"]} for x in self.db.q("SELECT * FROM service_ports WHERE service_id=? ORDER BY host_port", (sid,))]

    def _install_pull(self, iid, ref, index, count, stopped, fresh=False) -> None:
        self._install_log(iid, f"Baixando {ref}")
        rate = {"at": time.time(), "bytes": 0, "speed": 0.0}

        def update(snap) -> None:
            now, dt = time.time(), time.time() - rate["at"]
            if dt >= 1:
                now_speed = max(0.0, snap["bytes"] - rate["bytes"]) / dt
                rate.update(at=now, bytes=snap["bytes"], speed=now_speed if not rate["speed"] else 0.7 * rate["speed"] + 0.3 * now_speed)
            self._inst_live[iid] = {**snap, "fraction": (index + snap["fraction"]) / count, "speed": int(rate["speed"]), "image": ref, "index": index + 1, "count": count,
                                    "message": "Descompactando" if snap["phase"] == "extract" else "Baixando"}
        ok, out = self.engine.pull_progress(ref, update, stopped)
        if stopped():
            raise Cancelled
        if ok:
            return
        self._install_log(iid, out)
        if not fresh and self.engine.image_exists(ref):
            self._install_log(iid, "Não deu para atualizar a imagem; segue com a que já está neste servidor.")
            return
        raise self.Error(f"não consegui baixar {ref}: {friendly(out)}", 502)

    def _install_watch(self, iid, result) -> None:
        """Um container que inicia e cai em seguida não está instalado: olha por alguns segundos antes de dizer que deu certo."""
        table = "databases" if result["kind"] == "database" else "services"
        row = self.db.one(f"SELECT * FROM {table} WHERE id=?", (result["id"],))      # nosec B608 (duas tabelas fixas)
        name, state = row["container"], lambda: self.p.data.database_now(row)["status"] if table == "databases" else self.engine.status(row["container"])
        begin, bad = time.time(), 0
        while True:
            bad = bad + 1 if state() != "running" else 0
            gone = time.time() - begin
            if bad >= 3 or gone >= self.install_watch:
                break
            self._inst_live[iid] = {"fraction": gone / self.install_watch, "message": "Conferindo se o container continua ligado"}
            time.sleep(min(1, self.install_watch))
        if bad:
            tail = "\n".join(re.sub(r"^\S+Z ", "", x) for x in self.engine.logs(name, 15).strip().splitlines())
            self._install_log(iid, "Últimas linhas do container:\n" + tail)
            why = self.p.data.database_now(row)["trouble"] if table == "databases" else None
            if why:
                raise self.Error(f"o banco foi criado, mas não inicia. {why['cause']} {why['fix'][0]}")
            raise self.Error("o container foi criado, mas não fica ligado. Veja o registro abaixo: quase sempre é uma variável que faltou")

    def _install_follow_deploy(self, iid, did) -> None:
        while not self.p.stop_flag.is_set():
            d = self.db.one("SELECT status, note FROM deployments WHERE id=?", (did,))
            rows = self.db.q("SELECT name, status FROM stages WHERE deployment_id=? ORDER BY ord", (did,))
            if d["status"] == "success":
                return
            if d["status"] not in DEPLOY_ALIVE:
                raise self.Error("a publicação falhou. Abra a aplicação para ver a etapa e o motivo" + (f": {d['note'][:200]}" if d["note"] else ""))
            ended = sum(s["status"] not in ("pending", "running") for s in rows)
            self._inst_live[iid] = {"fraction": ended / max(1, len(rows)), "message": "Esperando aprovação na página da aplicação" if d["status"] == "waiting" else f"Etapa {min(ended + 1, len(rows))} de {len(rows)} da publicação"}
            time.sleep(0.5)
        raise self.Error("o painel foi desligado no meio da instalação")
