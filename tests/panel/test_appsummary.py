"""Aba Resumo da aplicação: tudo o que ela mostra vem de uma chamada só."""
import time

from helpers import deploy, new_app

CLIENT = {"username": "ana", "role": "dev", "id": 9, "client_id": 3}


def test_summary_of_a_healthy_application(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    s = panel.app_summary(admin, aid)
    assert s["deployments"] == [] and s["health"]["state"] == "off" and s["uptime_24h"] is None and s["problem"] is None
    d = deploy(panel, aid)
    now = time.time()
    for i in range(4):
        panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,?,?,?,?,?)", (now - 60 * (4 - i), aid, 5, 80, i > 0, 9, 1, 1))
    db = panel.create_database(admin, "loja-db", "postgres")
    panel.link_database(admin, aid, db)
    s = panel.app_summary(admin, aid)
    assert s["deployments"][0]["id"] == d["id"] and s["deployments"][0]["current"] and s["health"] == {"state": "ok", "why": ""}
    assert s["uptime_24h"] == 75.0 and len(s["series"]) == 4 and s["last_ok_ts"] is None
    assert [(x["name"], x["last_backup"]) for x in s["databases"]] == [("loja-db", None)]
    assert panel.app_summary(CLIENT, aid)["databases"] == [], "bancos são da equipe"


def test_summary_says_why_it_failed_and_since_when_it_is_down(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    now = time.time()
    panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,1,1,1,1,1,1)", (now - 90, aid))
    panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,0,0,0,0,0,1)", (now - 10, aid))
    s = panel.app_summary(admin, aid)
    assert abs(s["last_ok_ts"] - (now - 90)) < 1 and s["health"]["state"] == "bad" and "logs" in s["health"]["why"]
    build = engine.build

    def broken(image, *a, **kw):
        out = build(image, *a, **kw)
        engine.images[image]["broken"] = True
        return out
    engine.build = broken
    repo.commit("versão que não responde")
    deploy(panel, aid)
    s = panel.app_summary(admin, aid)
    assert s["deployments"][0]["status"] == "failed" and s["problem"]["cause"]


def test_commits_say_what_happened_to_them_here(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    first = deploy(panel, aid)
    never = repo.commit("ainda não publicado")
    panel.history_sync(admin, aid)
    items = {c["sha"]: c for c in panel.history_list(aid, admin)["items"]}
    assert (items[first["commit_sha"]]["state"], items[first["commit_sha"]]["deployment"]) == ("current", first["id"])
    assert items[never]["state"] == "never" and items[never]["deployment"] is None
    # olhar de novo sem novidade não enche a auditoria
    count = panel.db.one("SELECT COUNT(*) n FROM audit WHERE action='historico.sincronizado'")["n"]
    assert panel.history_sync(admin, aid)["added"] == 0
    assert panel.db.one("SELECT COUNT(*) n FROM audit WHERE action='historico.sincronizado'")["n"] == count
