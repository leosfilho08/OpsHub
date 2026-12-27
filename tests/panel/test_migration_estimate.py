"""Estimativa de custo da migração para a AWS: soma por área, suposições explícitas e marcada como simulação."""
from helpers import new_app
from panel import migration_estimate as me


def test_estimate_covers_apps_databases_and_is_labeled(panel, admin, repo):
    aid = new_app(panel, admin, repo, replicas=2, cpus="0.5", memory="1g")
    panel.set_env(admin, aid, [{"key": "API_TOKEN", "value": "x", "secret": True}])
    panel.create_database(admin, "pedidos", "postgres")
    panel.migration_settings_set(admin, {"region": "us-east-1"})
    e = panel.migration_estimate(admin)
    assert e["simulated"] and e["currency"] == "USD" and e["region_factor"] == 1.0 and e["assumptions"]
    fargate = next(i for i in e["items"] if i["area"] == "computacao")
    # 2 réplicas × (0,5 vCPU × 0,04048 + 1 GB × 0,004445) × 730 h
    assert abs(fargate["usd"] - round(2 * (0.5 * 0.04048 + 1 * 0.004445) * 730, 2)) < 0.02
    assert {"computacao", "bancos", "segredos", "rede", "logs"} <= set(e["by_area"])
    assert abs(e["total_month"] - sum(i["usd"] for i in e["items"])) < 0.05 and e["total_with_nat"] > e["total_month"]


def test_estimate_region_factor_and_memory_parsing(panel, admin, repo):
    new_app(panel, admin, repo)
    base = panel.migration_estimate(admin)                       # padrão sa-east-1
    assert base["region"] == "sa-east-1" and base["region_factor"] > 1 and "aproximação" in base["note"]
    assert me._mem_mb("1g") == 1024 and me._mem_mb("512m") == 512 and me._mem_mb("lixo") == 512
