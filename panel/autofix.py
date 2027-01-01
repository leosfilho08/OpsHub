"""“Corrigir e publicar de novo”: quando a causa da falha tem uma correção certa em um ajuste da aplicação, o painel a oferece pronta.

A sugestão nasce junto com o diagnóstico (uma vez por falha, lendo só o clone que já está no computador) e diz o ajuste, o valor de agora e o
novo. Aplicar é sempre um clique de uma pessoa, passa pelas mesmas regras de quem muda pela tela e só vale se o ajuste não mudou desde a falha.
Ficam de fora os ajustes que o opsteira.toml define: lá é o arquivo que vale, e a troca no painel não teria efeito."""
import json
import re
from typing import Any

from . import firststeps, gitops, repoconfig, stackdetect
from .area import Area
from .errors import PanelError

LABELS = {"container_port": "Porta do container", "health_path": "Caminho do health check", "memory": "Memória", "test_command": "Comando de teste", "branch": "Branch", "git_account": "Acesso ao repositório"}
MEMORY = ("128m", "256m", "512m", "1g", "2g", "4g")
UNITS = {"k": 1 / 1024, "m": 1, "g": 1024}
IN_TOML = {"container_port": "container_port", "health_path": "health_path", "memory": "memory", "test_command": "test_command"}
LOCKS = {"memory": "memory", "test_command": "tests"}         # ajuste obrigatório da Pipeline padrão: nem administrador muda na aplicação
FOR_ORGS = ("container_port", "health_path", "branch")


def _mb(text):
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmg])b?\s*", str(text or ""), re.I)
    return float(m[1]) * UNITS[m[2].lower()] if m else 0


def more_memory(now):
    """O próximo degrau, ou "" no fim da escada: dali em diante o problema não é falta de memória."""
    have = _mb(now)
    return next((s for s in MEMORY if have and _mb(s) >= have * 1.9), "")


def node_test_command(command) -> str:
    """`node --test test/` → `node --test`: o Node 21+ trata a pasta como arquivo."""
    new = re.sub(r"(node\s+--test)((?:\s+--[\w=-]+)*)\s+(?:\./)?(?:tests?|__tests__|spec)/?(?=\s|$)", r"\1\2", command or "")
    return new if new != command else ""


class AutoFixMixin(Area):
    def suggest_fix(self, d, r, stage) -> dict[str, Any] | None:
        """{field, label, before, after, why} para guardar no diagnóstico, ou None. Nunca derruba o diagnóstico."""
        try:
            a = self.p.apps.get_app(d["app_id"])
            if a["store_item"] or a["preview_of"] and not a["environment"]:
                return None
            field, after, why = self._fix_value(a, r, stage) or ("", "", "")
            if not field or str(a[field]) == str(after) or self._in_toml(a, field):
                return None
            return {"field": field, "label": LABELS[field], "before": "" if field == "git_account" else a[field], "after": after, "why": why}
        except (PanelError, OSError, ValueError, gitops.GitError):
            return None

    def _in_toml(self, a, field) -> bool:
        if field not in IN_TOML:
            return False
        try:
            return repoconfig.load(self.cfg.repos_dir / a["slug"]).get(IN_TOML[field]) is not None or IN_TOML[field] in repoconfig.parse_text(a["pipeline_toml"] or "")
        except repoconfig.ConfigError:
            return True

    def _read_code(self, a):
        """(porta, health check, achou a porta?) lidos do clone que a publicação acabou de usar."""
        root = (self.cfg.repos_dir / a["slug"]).resolve()
        folder = (root / a["context_dir"]).resolve()
        if not folder.is_dir() or not folder.is_relative_to(root):
            return None
        text = firststeps._text(root, folder / a["dockerfile"])
        return firststeps.guess_runtime(root, folder, "" if text.startswith(stackdetect.GENERATED) else text)      # o gerado só repete a porta configurada

    def _fix_value(self, a, r, stage):
        kind = r.get("matched")
        if kind == "wrong_port" and a["kind"] == "web":
            exposed = re.search(r"o Dockerfile dela expõe a porta (\d+)\b(?!,)", r["cause"])
            code = self._read_code(a)
            port = int(exposed[1]) if exposed else code[0] if code and code[2] else 0
            if port and port != a["container_port"]:
                return "container_port", port, "É a porta em que o projeto escuta."
            if code and code[1] != a["health_path"] and code[1] != "/":
                return "health_path", code[1], "É a rota de verificação que existe no código."
        elif kind == "health_404" and a["kind"] == "web":
            code = self._read_code(a)
            if code and code[1] != a["health_path"]:
                return "health_path", code[1], "É a rota de verificação que existe no código." if code[1] != "/" else "Não achei uma rota de verificação no código; a página inicial serve para a maioria dos sites."
            if a["health_path"] != "/":
                return "health_path", "/", "A página inicial serve para a maioria dos sites."
        elif kind == "oom" and stage in ("candidate", "deploy", "smoke", "canary", "bluegreen"):
            return "memory", more_memory(a["memory"]), "O programa passou do limite atual."
        elif kind == "test_cmd_path":
            return "test_command", node_test_command(a["test_command"]), "Assim o Node acha os testes sozinho."
        elif kind == "git_branch":
            default, names = gitops.remote_branches(self.p.git.repo_of(a), self.p.git.clone_token(a))
            if default and a["branch"] not in names:
                return "branch", default, "É a branch principal do repositório."
        elif kind == "git_auth" and not a["git_token"] and not a["git_account"] and self.p.git.account_token(a["repo_url"]):
            return "git_account", 1, "Usar a conta conectada em Integrações, sem pedir outro token."
        return None

    def _fix_owner(self, a, field):
        """No ambiente de teste, só branch e memória são dele; o resto mora na aplicação original."""
        return self.p.apps.get_app(a["preview_of"]) if a["environment"] and field not in ("branch", "memory") else a

    def fix_for(self, actor, d):
        """A sugestão de uma publicação que falhou, se ainda vale e se esta pessoa pode aplicá-la."""
        fix = (d.get("diagnosis") or {}).get("action")
        if not fix or not actor or actor["role"] not in ("dev", "admin"):
            return None
        a = self.p.apps.get_app(d["app_id"])
        field = fix["field"]
        if self.db.one("SELECT MAX(id) id FROM deployments WHERE app_id=?", (a["id"],))["id"] != d["id"] or a["id"] in self.p._running:
            return None
        if actor.get("client_id") is not None and not (actor.get("org_admin") and field in FOR_ORGS and not a["preview_of"]):
            return None
        if field == "git_account" and not self.p.git.may_use_account(actor):
            return None
        if LOCKS.get(field) in self.p.deploys.locks_for(a):
            return None
        now = self._fix_owner(a, field)[field]
        return fix if field == "git_account" and not now or str(now) == str(fix["before"]) else None

    def fix_apply(self, actor, dep_id) -> dict[str, Any]:
        """Aplica a correção sugerida e publica de novo, pelo mesmo caminho (e com as mesmas regras) de quem faz isso à mão."""
        self.require(actor, "dev")
        d = self.p.deploys.deployment_view(dep_id)
        fix = self.fix_for(actor, d)
        if not fix:
            raise PanelError("esta correção não vale mais: o ajuste mudou, há uma publicação mais nova ou o seu perfil não pode aplicá-la", 409)
        a = self.p.apps.get_app(d["app_id"])
        owner, body = self._fix_owner(a, fix["field"]), {fix["field"]: fix["after"]}
        if actor.get("client_id") is not None:
            self.p.orgs.org_app_update(actor, owner["id"], body)
        else:
            self.p.apps.update_app(actor, owner["id"], body)
        self.db.audit(actor["username"], "deploy.correcao_aplicada", a["name"], json.dumps({"deploy": dep_id, "ajuste": fix["label"], "de": fix["before"], "para": fix["after"]}, ensure_ascii=False))
        return {"fixed": fix, **self.p.deploys.request_deploy(actor, a["id"], queue=True)}
