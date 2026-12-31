"""O que as telas mostram de cada aplicação e está em outras tabelas, lido de uma vez para a lista inteira.

Uma consulta por assunto, em vez de uma dezena por aplicação: a lista, a Visão geral, a busca e o diagrama leem os mesmos fatos."""
from typing import Any

from . import gitlab
from .clientaccess import OWNER

WARNINGS = "(SELECT COUNT(*) FROM stages s WHERE s.deployment_id=d.id AND s.status='warning' AND s.known=0) warnings"      # etapas com um aviso que a versão anterior não tinha
DEPLOY = f"d.id,d.app_id,d.status,d.trigger,d.started_at,d.finished_at,d.commit_sha,{WARNINGS}"
SAMPLE = "cpu,mem_mb,healthy,latency_ms,ts,up,total"


def without_owner(row) -> dict[Any, Any]:
    return {k: v for k, v in row.items() if k != "app_id"}


class AppFacts:
    def __init__(self, db, apps) -> None:
        ids = [a["id"] for a in apps]
        marks = ",".join("?" * len(ids)) or "NULL"

        def rows(sql):
            return db.q(sql.replace("(ids)", f"({marks})"), ids)

        def grouped(sql) -> dict[Any, Any]:
            out = {}
            for r in rows(sql):
                out.setdefault(r["app_id"], []).append(r)
            return out

        def single(sql) -> dict[Any, Any]:
            return {r["app_id"]: r for r in rows(sql)}
        self._hosts = db.setting("gitlab_hosts")
        self._volumes = grouped("SELECT app_id,name,path FROM app_volumes WHERE app_id IN (ids) ORDER BY name")
        self._groups = grouped("SELECT app_id,group_id FROM app_env_groups WHERE app_id IN (ids)")
        self._replicas = grouped("SELECT r.app_id,r.idx,r.server_id,r.host_port,s.name,s.host,s.kind FROM replicas r LEFT JOIN servers s ON s.id=r.server_id WHERE r.app_id IN (ids) ORDER BY r.idx")
        self._waiting = grouped("SELECT app_id,id FROM deployments WHERE app_id IN (ids) AND approval='pending'")
        self._current = single("SELECT a.id app_id,d.id,d.commit_sha,d.commit_msg,d.status,d.finished_at,d.image FROM apps a JOIN deployments d ON d.id=a.current_deployment_id WHERE a.id IN (ids)")
        self._last = single(f"SELECT {DEPLOY} FROM deployments d WHERE d.id IN (SELECT MAX(id) FROM deployments WHERE app_id IN (ids) GROUP BY app_id)")  # nosec B608: nomes fixos
        self._sample = single(f"SELECT app_id,{SAMPLE} FROM samples WHERE rowid IN (SELECT (SELECT rowid FROM samples WHERE app_id=a.id ORDER BY ts DESC LIMIT 1) FROM apps a WHERE a.id IN (ids))")  # nosec B608: nomes fixos
        self._queue = single("SELECT app_id,trigger,sha,msg,actor,created_at FROM deploy_queue WHERE app_id IN (ids)")
        self._test_envs = {r["preview_of"]: r for r in rows("SELECT * FROM apps WHERE environment='test' AND preview_of IN (ids)")}
        self._parent_tags = {r["app_id"]: r["tags"] for r in rows("SELECT a.id app_id,p.tags FROM apps a JOIN apps p ON p.id=a.preview_of WHERE a.id IN (ids)")}
        self._orgs = single(f"SELECT a.id app_id,c.id,c.name FROM apps a JOIN clients c ON c.id={OWNER} WHERE a.id IN (ids)")  # nosec B608: OWNER é constante

    def gitlab_hosts(self):
        return gitlab.parse_hosts(self._hosts)

    def org(self, a) -> dict[Any, Any] | None:
        """A organização dona da aplicação, ou None quando é da equipe da plataforma. Ambiente de teste e prévia são da mesma da produção."""
        return without_owner(self._orgs[a["id"]]) if a["id"] in self._orgs else None

    def volumes(self, a) -> list[dict[str, Any]]:
        return [{"name": v["name"], "path": v["path"], "volume": f"tb-vol-{a['slug']}-{v['name']}"} for v in self._volumes.get(a["id"], [])]

    def groups(self, a) -> list[Any]:
        return [r["group_id"] for r in self._groups.get(a["id"], [])]

    def replicas(self, a):
        return self._replicas.get(a["id"], [])

    def waiting(self, a) -> list[Any]:
        return [r["id"] for r in self._waiting.get(a["id"], [])]

    def current(self, a) -> dict[Any, Any] | None:
        return without_owner(self._current[a["id"]]) if a["id"] in self._current else None

    def last(self, a) -> dict[Any, Any] | None:
        return without_owner(self._last[a["id"]]) if a["id"] in self._last else None

    def sample(self, a) -> dict[Any, Any] | None:
        return without_owner(self._sample[a["id"]]) if a["id"] in self._sample else None

    def queued(self, a) -> dict[Any, Any] | None:
        return without_owner(self._queue[a["id"]]) if a["id"] in self._queue else None

    def test_env(self, a):
        return self._test_envs.get(a["id"])

    def tags(self, a):
        """O ambiente de teste e as prévias aparecem junto da aplicação de origem."""
        return self._parent_tags.get(a["id"], a["tags"])
