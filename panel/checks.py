"""Verificações contínuas: portas, aplicações e postura de segurança. Gera "achados" (findings) com severidade e recomendação.

Achados críticos/altos viram alertas (tela, webhook, e-mail). Cada achado some sozinho quando o problema é corrigido.
Leituras do sistema são injetáveis (port_probe, listen_reader) para os testes.
"""
import re
import socket
import threading
import time
from typing import Any

from .area import Area
from . import inbox, problems

SCAN_TRIES = 5           # quantas vezes uma publicação sem varredura é conferida de novo; depois, só na varredura diária
SEVERITIES = ("critical", "high", "medium", "low", "info")
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}
SECRET_KEY = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|CREDENTIAL)", re.I)


def probe_tcp(host, port, timeout=1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def read_listening() -> list[Any]:
    """Portas TCP em escuta e o endereço: [(ip, porta)] lendo /proc/net/tcp e tcp6 (Linux)."""
    out = []
    for fn, v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        try:
            with open(fn) as f:
                next(f)
                for line in f:
                    cols = line.split()
                    if cols[3] != "0A":
                        continue
                    addr, hexport = cols[1].split(":")
                    port = int(hexport, 16)
                    if v6 and addr.startswith("0000000000000000FFFF0000"):      # IPv4 dentro de um soquete IPv6 (Java, Node)
                        ip = ".".join(str(b) for b in bytes.fromhex(addr[24:])[::-1])
                    elif v6:
                        ip = "::" if set(addr) == {"0"} else ("::1" if addr == "0" * 31 + "1" else "other")
                    else:
                        raw = bytes.fromhex(addr)[::-1]
                        ip = ".".join(str(b) for b in raw)
                    out.append((ip, port))
        except OSError:
            continue
    return out


def _is_public(ip) -> bool:
    return ip in ("0.0.0.0", "::", "other") or not (ip.startswith("127.") or ip == "::1")


class ChecksMixin(Area):
    port_probe = staticmethod(probe_tcp)
    listen_reader = staticmethod(read_listening)
    _port_state = {}
    _checks_last = 0.0

    # ------------------------------------------------------------------ portas
    def _check_ports(self, F) -> None:
        known = {self.cfg.port, 22}
        if self.metrics_address():
            known.add(self.metrics_address()[1])
        px = self.p.machines.proxy_status()
        if px["enabled"]:
            known |= {px["http_port"], px["https_port"]}
        allowed = {int(x) for x in re.findall(r"\d+", self.db.setting("allowed_ports"))}
        known |= allowed | {9090, 9093, 3001}
        reps = self.db.q("SELECT r.*, a.name AS app FROM replicas r JOIN apps a ON a.id=r.app_id")
        dbs = self.db.q("SELECT name, port FROM databases WHERE port IS NOT NULL")
        owners = {}
        for r in reps:
            owners.setdefault((r["server_id"], r["host_port"]), []).append(f"{r['app']} (réplica {r['idx']})")
        for d in dbs:
            owners.setdefault((None, d["port"]), []).append(f"banco {d['name']}")
        for (sid, port), who in owners.items():
            if len(who) > 1:
                F(f"port.conflict:{sid}:{port}", "ports", "critical", f"Porta {port} usada por mais de um serviço", ", ".join(who), "mude a porta de um deles; dois serviços na mesma porta impedem o segundo de iniciar")
        # réplicas esperadas respondendo
        state = {}
        for a in self.db.q("SELECT * FROM apps WHERE current_deployment_id IS NOT NULL AND stopped_at IS NULL AND kind NOT IN ('worker','cron')"):       # esses dois não abrem porta
            act, _ = self.p.machines.placements(a, persist=False)
            for pl in act:
                if pl.get("k8s") or pl["server"] and pl["server"]["status"] == "offline":        # no cluster a porta é do Service, não de uma máquina
                    continue
                up = bool(self.port_probe(pl["host"], pl["port"]))
                state[(a["name"], pl["idx"], pl["port"])] = up
                if not up:
                    F(f"port.down:{a['id']}:{pl['idx']}", "ports", "high", f"Porta {pl['port']} de {a['name']} (réplica {pl['idx']}) não aceita conexões",
                      f"{pl['name']} em {pl['where']} deveria estar escutando em {pl['host']}:{pl['port']}", "veja os logs do container e reinicie a aplicação; se a porta foi ocupada por outro processo, publique de novo")
        self._port_state = state
        for d in dbs:
            known.add(d["port"])
        # exposição de portas publicadas pelo Docker
        managed_local = {pl["name"] for a in self.db.q("SELECT * FROM apps") for pl in self.p.machines.placements(a, persist=False)[0] if not pl["server"]}
        try:
            published = self.engine.published_ports()
        except Exception:  # noqa: BLE001
            published = []
        databases = {d["container"]: d["name"] for d in self.db.q("SELECT name, container FROM databases")}
        for p in published:
            if not _is_public(p["ip"]):
                continue
            known.add(p["host_port"])
            if p["name"] in databases or p["name"].startswith("tb-db-"):
                F(f"port.exposed:{p['name']}", "ports", "critical", f"Banco {databases.get(p['name'], p['name'][6:])} exposto à rede (porta {p['host_port']})", f"o container publica {p['ip']}:{p['host_port']}",
                  "bancos devem escutar só em 127.0.0.1; recrie o banco pelo painel (ele usa 127.0.0.1) e confira o firewall")
            elif p["name"] in managed_local:
                F(f"port.exposed:{p['name']}", "ports", "high", f"{p['name']} exposto à rede na porta {p['host_port']}", f"publicado em {p['ip']}; réplicas locais devem usar 127.0.0.1 (o acesso externo passa pelo proxy)",
                  "publique de novo; se persistir, outro processo recriou o container manualmente")
        # portas inesperadas abertas para a rede (só Linux)
        try:
            listening = self.listen_reader()
        except Exception:  # noqa: BLE001
            listening = []
        for ip, port in sorted({(i, p) for i, p in listening if _is_public(i)}):
            if port in known or port >= 32768 and port not in {r["host_port"] for r in reps}:
                continue
            F(f"port.unknown:{port}", "ports", "medium", f"Porta {port} aberta para a rede sem ser do painel", f"processo escutando em {ip}:{port}",
              "se for esperada, adicione em Verificações automáticas, Portas permitidas; senão feche-a ou bloqueie no firewall (ufw)")

    # ------------------------------------------------------------------ aplicações
    def _check_apps(self, F) -> None:
        now = time.time()
        for a in self.db.q("SELECT * FROM apps"):
            n = a["name"]
            if not a["trivy"]:
                F(f"app.trivy:{a['id']}", "apps", "low", f"{n}: varredura de vulnerabilidades desligada", "o pipeline não procura CVEs na imagem", "ative o Trivy nas configurações da aplicação")
            if a["domain"] and a["replicas"] < 2:
                F(f"app.single:{a['id']}", "apps", "low", f"{n}: publicada em {a['domain']} com uma única réplica", "uma publicação ou falha deixa o site fora do ar", "use 2 ou mais réplicas (rolling update sem interrupção)")
            if a["domain"] and not self.p.machines.proxy_status()["enabled"]:
                F(f"app.https:{a['id']}", "apps", "medium", f"{n}: domínio configurado, mas o proxy HTTPS está desligado", f"{a['domain']} não será servido com HTTPS", "ative o proxy em Rede, Domínios")
            cur = self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
            if cur and cur["finished_at"] and now - cur["finished_at"] > 90 * 86400:
                F(f"app.old:{a['id']}", "apps", "low", f"{n}: imagem em produção sem atualização há {int((now - cur['finished_at']) / 86400)} dias", "pacotes da imagem base acumulam correções de segurança", "publique de novo para reconstruir a imagem")
            last = self.db.one("SELECT id, status, note FROM deployments WHERE app_id=? AND status IN ('success','failed') AND trigger NOT IN ('rollback','scale') ORDER BY id DESC LIMIT 1", (a["id"],))
            if last:
                sec = self.db.one("SELECT status, log FROM stages WHERE deployment_id=? AND name='security'", (last["id"],))
                if sec and sec["status"] == "failed" and "vulnerabilidades" in (last["note"] or "") + sec["log"]:
                    F(f"app.vuln:{a['id']}", "security", "high", f"{n}: publicação #{last['id']} bloqueada por vulnerabilidade crítica", "o Trivy encontrou CVEs CRITICAL com correção disponível", "atualize a imagem base/dependências e publique de novo")
                scn = self.db.one("SELECT status, log FROM stages WHERE deployment_id=? AND name='scan'", (last["id"],))
                if scn and scn["status"] == "failed" and "segredo" in scn["log"]:
                    F(f"app.secret:{a['id']}", "security", "critical", f"{n}: possível segredo no código (publicação #{last['id']} bloqueada)", "uma chave/senha parece estar versionada no repositório", "remova do histórico, troque a credencial e use variáveis de ambiente")
                if scn and scn["status"] == "failed" and re.search(r"SCA|SAST|CVE-|GHSA-", scn["log"]):
                    F(f"app.scan:{a['id']}", "supply", "high", f"{n}: publicação #{last['id']} bloqueada pela análise do código/dependências", "veja o estágio 'Análise do código' do pipeline", "corrija o achado ou peça uma exceção com validade a um administrador")
                if sec and sec["status"] == "failed" and "segredo" in sec["log"]:
                    F(f"app.secret:{a['id']}", "security", "critical", f"{n}: possível segredo no código (publicação #{last['id']} bloqueada)", "uma chave/senha parece estar versionada no repositório", "remova do histórico, troque a credencial e use variáveis de ambiente")
                if sec and sec["log"]:
                    if "roda como root" in sec["log"]:
                        F(f"app.root:{a['id']}", "security", "medium", f"{n}: container roda como root", "o Dockerfile não define USER não-root", "adicione USER com um usuário sem privilégios")
                    if "sem versão fixa" in sec["log"]:
                        F(f"app.latest:{a['id']}", "security", "low", f"{n}: imagem base sem versão fixa", "builds deixam de ser reproduzíveis e podem trazer mudanças inesperadas", "fixe a tag (ex.: node:22-alpine)")
            sc = self.db.one("SELECT * FROM scans WHERE app_id=? ORDER BY id DESC LIMIT 1", (a["id"],))
            if sc and sc["ran"] and not sc["ok"]:
                F(f"app.vuln.live:{a['id']}", "security", "high", f"{n}: nova vulnerabilidade crítica na imagem em produção", (sc["summary"] or "")[:200], "novas CVEs surgem com o tempo: reconstrua a imagem com a base atualizada (nova publicação)")
            if a["auto_deploy"]:
                try:
                    wh = self.p.git.github_check_webhook(a)
                except Exception:  # noqa: BLE001
                    wh = None
                if wh is False:
                    F(f"app.webhook:{a['id']}", "apps", "low", f"{n}: webhook do {self.p.git.git_label(a)} não cadastrado", "o painel só descobre commits pela consulta a cada 60 s", "cadastre o webhook (URL e segredo em Configuração da aplicação) para deploy imediato")

    # ------------------------------------------------------------------ postura do painel
    def _check_posture(self, F) -> None:
        now = time.time()
        if self.cfg.bind not in ("127.0.0.1", "localhost", "::1"):
            F("sec.panel-exposed", "security", "high", "Painel escutando em todas as interfaces", f"PANEL_BIND={self.cfg.bind}: login e tokens trafegam sem HTTPS se acessados direto",
              "use PANEL_BIND=127.0.0.1 e publique atrás de um proxy HTTPS ou VPN")
        fails = len(self.db.q("SELECT id FROM audit WHERE action='login.falhou' AND ts>?", (now - 3600,)))
        if fails >= 10:
            F("sec.bruteforce", "security", "high", f"{fails} tentativas de login falhas na última hora", "possível ataque de força bruta ao painel",
              "confira a Auditoria, restrinja o acesso por firewall/VPN e troque senhas fracas")
        rej = len(self.db.q("SELECT id FROM audit WHERE action='webhook.rejeitado' AND ts>?", (now - 3600,)))
        if rej >= 5:
            F("sec.webhook", "security", "medium", f"{rej} webhooks com assinatura inválida na última hora", "alguém está chamando a URL do webhook sem o segredo", "confira a Auditoria e, se necessário, gere um novo segredo")
        for e in self.db.q("SELECT e.app_id, e.key, a.name FROM envs e JOIN apps a ON a.id=e.app_id WHERE e.secret=0"):
            if SECRET_KEY.search(e["key"]):
                F(f"sec.env-open:{e['app_id']}:{e['key']}", "security", "medium", f"{e['name']}: variável {e['key']} parece segredo, mas não está mascarada", "o valor aparece na tela para qualquer perfil", "marque como secreta na aba Variáveis")
        for v in self.db.q("SELECT g.name, v.key FROM env_group_vars v JOIN env_groups g ON g.id=v.group_id WHERE v.secret=0"):
            if SECRET_KEY.search(v["key"]):
                F(f"sec.group-open:{v['name']}:{v['key']}", "security", "medium", f"Grupo {v['name']}: {v['key']} parece segredo, mas não está mascarada", "o valor aparece na tela para qualquer perfil", "edite o grupo e marque como secreto")
        if not self.db.setting("notify_webhook") and not self.db.setting("smtp_host"):
            F("sec.no-notify", "security", "low", "Nenhuma notificação configurada", "alertas só aparecem dentro do painel", "configure webhook (Slack/Teams) ou e-mail em Integrações, Canais de aviso")

    # ------------------------------------------------------------------ execução
    def run_checks(self) -> dict[str, Any]:
        found = {}

        def F(key, category, severity, title, detail="", hint="", ref="") -> None:
            found[key] = {"key": key, "category": category, "severity": severity, "title": title, "detail": detail, "hint": hint, "ref": ref}
        for fn in (self._check_ports, self._check_apps, self._check_posture, self.p.security._check_devsecops):
            try:
                fn(F)
            except Exception as e:  # noqa: BLE001
                F(f"check.error:{fn.__name__}", "system", "info", f"A verificação {fn.__name__} falhou", f"{type(e).__name__}: {e}")
        now = time.time()
        open_rows = {r["key"]: r for r in self.db.q("SELECT * FROM findings WHERE resolved_at IS NULL")}
        for key, f in found.items():
            if key in open_rows:
                self.db.x("UPDATE findings SET severity=?,title=?,detail=?,hint=?,updated_at=? WHERE key=?", (f["severity"], f["title"], f["detail"], f["hint"], now, key))
            else:
                self.db.x("INSERT OR REPLACE INTO findings(key,category,severity,title,detail,hint,ref,since,updated_at,resolved_at) VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                          (key, f["category"], f["severity"], f["title"], f["detail"], f["hint"], f["ref"], now, now))
            if f["severity"] in ("critical", "high"):
                self.set_alert(f"sec:{key}", True, "critical" if f["severity"] == "critical" else "warning", f["title"], f["detail"])
        for key in open_rows:
            if key not in found:
                self.db.x("UPDATE findings SET resolved_at=? WHERE key=?", (now, key))
                self.set_alert(f"sec:{key}", False)
        self.db.x("DELETE FROM findings WHERE resolved_at IS NOT NULL AND resolved_at<?", (now - 7 * 86400,))
        self._checks_last = now
        self.db.set_setting("checks_last_run", str(now))
        return self.checks_overview()

    def checks_overview(self) -> dict[str, Any]:
        rows = self.db.q("SELECT * FROM findings WHERE resolved_at IS NULL")
        rows.sort(key=lambda r: (SEV_RANK.get(r["severity"], 9), r["category"], r["title"]))
        counts = {s: 0 for s in SEVERITIES}
        for r in rows:
            counts[r["severity"]] = counts.get(r["severity"], 0) + 1
        ports = [{"app": k[0], "replica": k[1], "port": k[2], "up": v} for k, v in sorted(self._port_state.items())]
        scans = {r["app_id"]: r for r in self.db.q("SELECT * FROM scans WHERE id IN (SELECT MAX(id) FROM scans GROUP BY app_id)")}
        return {"last_run": float(self.db.setting("checks_last_run") or 0), "counts": counts, "findings": rows, "ports": ports,
                "allowed_ports": self.db.setting("allowed_ports"), "scans": [{"app_id": k, "ts": v["ts"], "ok": bool(v["ok"]), "ran": bool(v["ran"]), "image": v["image"]} for k, v in scans.items()],
                "recent": self.db.q("SELECT key,title,severity,resolved_at FROM findings WHERE resolved_at IS NOT NULL ORDER BY resolved_at DESC LIMIT 10")}

    def set_allowed_ports(self, actor, text) -> None:
        self.require(actor, "admin")
        nums = re.findall(r"\d+", str(text))
        if any(not 1 <= int(n) <= 65535 for n in nums) or len(nums) > 100:
            raise self.Error("informe números de porta entre 1 e 65535")
        self.db.set_setting("allowed_ports", ",".join(sorted(set(nums), key=int)))
        self.db.audit(actor["username"], "verificacoes.portas", "", ",".join(nums))

    # ------------------------------------------------------------------ nova varredura das imagens em produção
    def _scan_note(self, app_id, dep_id, image, ok, out, ran) -> None:
        self.db.x("INSERT INTO scans(app_id,deployment_id,image,ts,ok,ran,summary) VALUES(?,?,?,?,?,?,?)", (app_id, dep_id, image, time.time(), int(ok), int(ran), out[-500:]))

    def scan_later(self, app_id, dep_id, image, why) -> None:
        """A publicação passou sem varredura: fica anotado, e a imagem é conferida assim que a lista chegar."""
        self._scan_note(app_id, dep_id, image, True, why, False)
        self.p.system._prepare_at = 0.0

    def _scan_owed(self) -> list[Any]:
        """Publicações cuja última varredura não rodou: as que estão no ar e as que ainda estão andando."""
        return self.db.q("""SELECT s.app_id, s.deployment_id, d.image, (a.current_deployment_id=d.id AND d.status<>'running') live FROM scans s JOIN apps a ON a.id=s.app_id JOIN deployments d ON d.id=s.deployment_id
            WHERE s.id IN (SELECT MAX(id) FROM scans GROUP BY app_id) AND s.ran=0 AND a.trivy=1
              AND (SELECT COUNT(*) FROM scans t WHERE t.deployment_id=s.deployment_id AND t.ran=0)<? AND (a.current_deployment_id=d.id OR d.status='running')""", (SCAN_TRIES,))

    def _scan_arrived(self, s, ok, out) -> None:
        """A imagem que passou sem varredura foi conferida: o aviso se encerra e, se há falha, sai outro com ela."""
        inbox.settle_problem(self.db, s["app_id"], problems.NOSCAN)
        if ok:
            return
        name = self.db.one("SELECT name FROM apps WHERE id=?", (s["app_id"],))["name"]
        code = problems.BASE if getattr(out, "origins", None) == {"base"} else problems.PACKAGE
        self.p.notifier.send("deploy.attention", f"Publicação #{s['deployment_id']} de {name}: a imagem no ar tem falha crítica", str(out), link=f"#/apps/{s['app_id']}/pipelines/{s['deployment_id']}",
                           app_id=s["app_id"], problems={code: (problems.title(code, ""), str(out)[:900])})

    def scan_owed(self) -> bool:
        """Confere o que ficou sem varredura. → se há publicação andando que ainda vai precisar disto."""
        owed = self._scan_owed()
        for s in owed:
            if s["live"] and s["image"]:
                ok, out, ran = self.engine.scan_image(s["image"])
                self._scan_note(s["app_id"], s["deployment_id"], s["image"], ok, out, ran)
                if ran:
                    self._scan_arrived(s, ok, out)
        if any(s["live"] for s in owed):
            self.run_checks()
        return any(not s["live"] for s in owed)

    def rescan_images(self) -> int:
        n = 0
        for a in self.db.q("SELECT * FROM apps WHERE trivy=1 AND current_deployment_id IS NOT NULL"):
            d = self.db.one("SELECT id, image FROM deployments WHERE id=?", (a["current_deployment_id"],))
            if not d or not d["image"]:
                continue
            ok, out, ran = self.engine.scan_image(d["image"])
            self._scan_note(a["id"], d["id"], d["image"], ok, out, ran)
            if ran:
                inbox.settle_problem(self.db, a["id"], problems.NOSCAN)
            n += 1
        self.db.set_setting("last_rescan", str(time.time()))
        return n

    def rescan_start(self, actor) -> dict[str, Any]:
        self.require(actor, "dev")
        t = threading.Thread(target=lambda: (self.rescan_images(), self.run_checks()), daemon=True)
        t.start()
        self.p.threads.append(t)
        self.db.audit(actor["username"], "verificacoes.rescan", "", "")
        return {"started": True}

    def checks_tick(self) -> None:
        if time.time() - float(self.db.setting("last_rescan") or 0) > 86400:
            try:
                self.rescan_images()
            except Exception:  # noqa: BLE001
                pass
        self.run_checks()

    def checks_prometheus(self) -> tuple[dict[Any, Any], Any, float]:
        counts, cat = {}, {}
        for r in self.db.q("SELECT severity, category, COUNT(*) n FROM findings WHERE resolved_at IS NULL GROUP BY severity, category"):
            cat[(r["severity"], r["category"])] = r["n"]
        for s in SEVERITIES:
            for c in ("ports", "apps", "security", "runtime", "host", "supply"):
                counts[(s, c)] = cat.get((s, c), 0)
        return counts, self._port_state, float(self.db.setting("checks_last_run") or 0)
