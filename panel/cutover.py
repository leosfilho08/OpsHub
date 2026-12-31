"""Ensaio da virada para a AWS: percorre, no simulador, o que aconteceria no dia da troca, na ordem certa e com o tempo estimado de cada passo.
Confere de verdade o que está no simulador (backups, bancos, serviços e DNS) e nunca toca nas aplicações do painel."""
import json
import time
from typing import Any

from .area import Area
from .aws import AwsError
from .words import count

RESTORE_MBPS = 20           # velocidade prudente para restaurar um dump comprimido num RDS pequeno
DNS_TTL = 300               # o mesmo TTL dos registros criados na migração
DONE = ("concluido", "concluido_com_ressalvas")


class CutoverMixin(Area):
    def migration_cutover(self, actor, rid, fail=False) -> dict[str, Any]:
        """fail=True ensaia o dia ruim: o teste final falha e a virada volta atrás."""
        self.require(actor, "admin")
        run = self.db.one("SELECT * FROM migration_runs WHERE id=?", (rid,))
        if not run:
            raise self.Error("migração não encontrada", 404)
        if run["status"] not in DONE:
            raise self.Error("execute a migração até o fim antes de ensaiar a virada", 409)
        a = self._aws()
        steps = [{**s, "params": json.loads(s["params"] or "{}"), "undo": json.loads(s["undo"] or "{}")} for s in self.db.q("SELECT * FROM migration_steps WHERE run_id=? ORDER BY ord", (rid,))]
        out = []

        def add(title, status, detail, seconds) -> None:
            out.append({"title": title, "status": status, "detail": detail, "seconds": int(seconds)})

        apps = [s for s in steps if s["params"].get("kind") == "ecs_app" and s["status"] == "ok"]
        add("Congelar as gravações", "ok", "As aplicações entram em manutenção para nenhum dado novo se perder.", 60)
        self._cut_data(a, steps, add)
        self._cut_services(a, apps, add)
        blocked = any(s["status"] == "falhou" for s in out)
        if not blocked:
            doms = self._cut_dns(a, steps, add)
            blocked = any(s["status"] == "falhou" for s in out)
        if blocked:
            add("Virada interrompida", "voltou", "Algo acima não está pronto. O DNS não foi trocado e os usuários continuam no ambiente atual.", 60)
        elif fail:
            add("Teste final", "falhou", "Falha provocada para treinar: as páginas responderam com erro no ambiente novo.", 120)
            add("Voltar atrás", "voltou", f"O DNS volta para o ambiente atual ({count(doms, 'endereço', 'endereços')}) e as gravações são liberadas. Nenhum dado foi perdido, porque estavam congeladas.", DNS_TTL + 60)
        else:
            add("Teste final", "ok", f"Conferir login, páginas e gravação de dados em {count(len(apps), 'serviço', 'serviços')} do ambiente novo.", 300)
            add("Liberar as gravações", "ok", "As aplicações voltam ao normal, agora na AWS. O ambiente antigo fica ligado por 7 dias, caso precise voltar.", 60)
        st = "interrompida" if blocked else "voltou" if fail else "ok"
        warn = any(s["status"] == "atencao" for s in out)
        res = {"at": time.time(), "status": st, "warn": warn, "steps": out, "downtime": sum(s["seconds"] for s in out)}
        self.db.x("UPDATE migration_runs SET cutover=? WHERE id=?", (json.dumps(res), rid))
        self.db.audit(actor["username"], "migracao.virada", run["name"], f"ensaio: {st}")
        return self.migration_view(rid)

    def _cut_data(self, a, steps, add) -> None:
        dbs = [s for s in steps if s["params"].get("kind") == "rds"]
        for s in dbs:
            d = self.db.one("SELECT name FROM databases WHERE id=?", (s["params"]["db_id"],))
            if not d:
                add(f"Dados de {s['params']['ident']}", "atencao", "Este banco não existe mais no painel. Gere um plano novo.", 0)
                continue
            title = f"Levar os dados de {d['name']}"
            if s["status"] != "ok":
                add(title, "falhou", "A instância RDS não foi criada na execução.", 0)
                continue
            sent = [b for b in steps if b["params"].get("kind") == "backup" and b["status"] == "ok" and self._backup_of(b["params"]["backup_id"], s["params"]["db_id"])]
            if not sent:
                add(title, "atencao", "Não há backup deste banco no S3. No dia da virada, faça o backup final antes de restaurar.", 600)
                continue
            try:
                a.rds_describe(s["params"]["ident"])
                data, _ = a.s3_get(sent[0]["undo"]["bucket"], sent[0]["undo"]["key"])
            except AwsError as e:
                add(title, "falhou", f"Não encontrado no simulador: {e}"[:200], 0)
                continue
            mb = len(data) / 1024 / 1024
            add(title, "ok", f"Backup final, envio ao S3 e restauração no RDS ({'menos de 1' if mb < 1 else round(mb)} MB no último backup).", 120 + mb / RESTORE_MBPS)
        manual = [s for s in steps if s["ref"].startswith("manual:redis:")]
        if manual:
            add("Redis", "atencao", f"{len(manual)} Redis para recriar no ElastiCache. Se for só cache, pode começar vazio.", 120)

    def _backup_of(self, backup_id, db_id) -> bool:
        return bool(self.db.one("SELECT 1 FROM backups WHERE id=? AND kind='database' AND ref_id=?", (backup_id, db_id)))

    @staticmethod
    def _cut_services(a, apps, add) -> None:
        bad = []
        for s in apps:
            try:
                sv = a.ecs("DescribeServices", {"cluster": s["params"]["cluster"], "services": [s["undo"]["service"]]}).get("services", [])
            except AwsError:
                sv = []
            if not sv:
                bad.append(s["undo"].get("service", s["title"]))
        if bad:
            add("Ligar as aplicações na AWS", "falhou", "Não encontrados no simulador: " + ", ".join(bad), 0)
        elif apps:
            add("Ligar as aplicações na AWS", "ok", f"{count(len(apps), 'serviço', 'serviços')} no ECS Fargate. As imagens precisam ser enviadas ao ECR antes deste dia.", 180)
        else:
            add("Ligar as aplicações na AWS", "atencao", "Esta migração não levou nenhuma aplicação.", 0)

    @staticmethod
    def _cut_dns(a, steps, add) -> int:
        recs, bad = [s for s in steps if s["params"].get("kind") == "record" and s["status"] == "ok"], []
        for s in recs:
            try:
                ok = any(n.rstrip(".") == s["params"]["domain"] and v == s["params"]["target"] for n, _, v in a.r53_records(s["undo"]["zone"]))
            except AwsError:
                ok = False
            if not ok:
                bad.append(s["params"]["domain"])
        if bad:
            add("Trocar o DNS", "falhou", "Registro ausente no simulador: " + ", ".join(bad), 0)
        elif recs:
            add("Trocar o DNS", "ok", f"Passa a apontar para o balanceador da AWS: {', '.join(s['params']['domain'] for s in recs)}. Espera de até {DNS_TTL // 60} minutos (TTL).", DNS_TTL)
        else:
            add("Trocar o DNS", "atencao", "Nenhuma aplicação migrada tem domínio, então não há endereço para trocar.", 0)
        return len(recs)

    @staticmethod
    def _cutover_report(c) -> list[Any]:
        if not c:
            return []
        L = ["## Ensaio da virada", "", f"Tempo estimado fora do ar: **{max(1, round(c['downtime'] / 60))} min** (estimativa, não uma medição).", "", "| Passo | Resultado | Tempo | O que acontece |", "|---|---|---|---|"]
        return L + [f"| {s['title']} | {s['status']} | {s['seconds']} s | {s['detail'].replace('|', '/')} |" for s in c["steps"]] + [""]
