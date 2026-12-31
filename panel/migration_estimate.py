"""Estimativa de custo mensal na AWS para o que a plataforma tem hoje (tela de migração).

É uma ESTIMATIVA: usa preços públicos sob demanda de us-east-1 (referência dez/2026), 730 horas por mês e suposições
explícitas (listadas na resposta). Não consulta a AWS. Para orçamento, confira na Calculadora de Preços da AWS."""
import re
from typing import Any

from .area import Area
from .migration import _fargate
from .words import count

HOURS = 730
PRICES = {   # USD, us-east-1, sob demanda
    "fargate_vcpu_h": 0.04048, "fargate_gb_h": 0.004445,
    "alb_h": 0.0225, "alb_lcu_h": 0.008,
    "rds_t4g_micro_h": 0.016, "rds_gp3_gb": 0.115,
    "cache_t4g_micro_h": 0.016,
    "secret_month": 0.40, "ecr_gb": 0.10, "s3_gb": 0.023,
    "logs_ingest_gb": 0.50, "logs_store_gb": 0.03,
    "r53_zone": 0.50, "nat_h": 0.045,
}
# us-east-1 é a região mais barata; as outras custam mais. Fator aproximado sobre o total (não é tabela oficial).
REGION_FACTOR = {"us-east-1": 1.0, "us-east-2": 1.0, "us-west-2": 1.0, "sa-east-1": 1.5, "eu-west-1": 1.1, "eu-central-1": 1.15}
ASSUMPTIONS = [
    "Preços públicos sob demanda de us-east-1 (dez/2026), 730 horas por mês, sem plano de economia nem nível gratuito.",
    "Cada réplica vira uma tarefa Fargate Linux/x86 com a CPU e a memória configuradas na aplicação (arredondadas para o tamanho Fargate válido).",
    "Bancos PostgreSQL/MySQL em RDS db.t4g.micro, uma zona, 20 GB gp3; Redis em ElastiCache cache.t4g.micro.",
    "1 balanceador (ALB) compartilhado com 1 LCU médio, se houver aplicação web.",
    "Logs: 1 GB por aplicação por mês; imagens: 0,5 GB por aplicação no ECR; backups no S3 com o tamanho que existe hoje.",
    "Cron: 30 execuções por mês de 5 minutos cada.",
    "Transferência de dados para a internet não está incluída (depende do tráfego).",
]


def _mem_mb(v) -> int:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([mg]?)b?\s*", str(v or "512m").lower())
    if not m:
        return 512
    n = float(m.group(1))
    return int(n * 1024) if m.group(2) == "g" else int(n)


class MigrationEstimateMixin(Area):
    def migration_estimate(self, actor=None) -> dict[str, Any]:
        if actor:
            self.require(actor, "admin")
        region = self.migration_settings()["region"]
        factor = REGION_FACTOR.get(region, 1.3)
        P = PRICES
        items = []

        def add(area, item, detail, usd) -> None:
            items.append({"area": area, "item": item, "detail": detail, "usd": round(usd * factor, 2)})
        apps = self.db.q("SELECT * FROM apps WHERE preview_of IS NULL ORDER BY name")
        web = False
        for a in apps:
            units, mem = _fargate(float(a["cpus"] or 1), _mem_mb(a["memory"]))
            vcpu, gb = units / 1024, mem / 1024
            hourly = vcpu * P["fargate_vcpu_h"] + gb * P["fargate_gb_h"]
            if a["kind"] == "cron":
                add("computacao", f"{a['name']} (cron)", f"{vcpu:g} vCPU · {gb:g} GB · 30 × 5 min", hourly * 30 * 5 / 60)
            else:
                n = max(1, int(a["replicas"] or 1))
                web = web or a["kind"] in ("web", "compose")
                add("computacao", a["name"], f"{n} × Fargate {vcpu:g} vCPU · {gb:g} GB", hourly * HOURS * n)
            add("logs", f"Logs de {a['name']}", "1 GB/mês", P["logs_ingest_gb"] + P["logs_store_gb"])
            add("imagens", f"Imagens de {a['name']}", "0,5 GB no ECR", 0.5 * P["ecr_gb"])
            sec, _ = self._app_env_split(a["id"])
            if sec:
                add("segredos", f"Segredos de {a['name']}", "1 segredo (todas as variáveis secretas juntas)", P["secret_month"])
        if web:
            add("rede", "Balanceador (ALB)", "1 ALB, 1 LCU médio", (P["alb_h"] + P["alb_lcu_h"]) * HOURS)
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            if d["engine"] == "mongo":      # DocumentDB não tem preço confiável na tabela do simulador
                continue
            if d["engine"] in ("postgres", "mysql", "mariadb"):
                add("bancos", f"{d['name']} ({d['engine']})", "RDS db.t4g.micro + 20 GB gp3", P["rds_t4g_micro_h"] * HOURS + 20 * P["rds_gp3_gb"])
                add("segredos", f"Credenciais de {d['name']}", "1 segredo", P["secret_month"])
            else:
                add("bancos", f"{d['name']} ({d['engine']})", "ElastiCache cache.t4g.micro", P["cache_t4g_micro_h"] * HOURS)
        size = sum(int(b["size"] or 0) for b in self.db.q("SELECT size FROM backups WHERE status='ok'"))
        gb = max(size / 2 ** 30, 0.01)
        add("backups", "Backups no S3", f"{gb:.2f} GB", gb * P["s3_gb"])
        zones = {".".join(a["domain"].split(".")[-2:]) for a in apps if a["domain"]}
        if zones:
            add("dns", "Route 53", count(len(zones), "zona", "zonas"), len(zones) * P["r53_zone"])
        total = round(sum(i["usd"] for i in items), 2)
        nat = round(P["nat_h"] * HOURS * factor, 2)
        by_area = {}
        for i in items:
            by_area[i["area"]] = round(by_area.get(i["area"], 0) + i["usd"], 2)
        return {"simulated": True, "currency": "USD", "region": region, "region_factor": factor, "items": items, "by_area": by_area,
                "total_month": total, "nat_month": nat, "total_with_nat": round(total + nat, 2), "assumptions": ASSUMPTIONS,
                "calculator_url": "https://calculator.aws/",
                "note": "Estimativa aproximada, não é cotação. " + ("" if factor == 1.0 else f"Região {region}: total multiplicado por {factor:g} sobre os preços de us-east-1 (aproximação).")}
