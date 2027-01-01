"""Pipeline padrão: ajustes que valem para todas as aplicações que seguem o padrão.

As colunas de `apps` continuam dizendo o que cada aplicação usa, e o resto do painel lê só elas. `apps.pipeline_follow` guarda quais ajustes
acompanham o padrão: mudar o padrão reescreve essas colunas, e mudar um ajuste na aplicação faz ele deixar de acompanhar.
Testes e comando de release são diferentes: o padrão só entra na hora da publicação, em quem não tem os próprios, e nunca é gravado na aplicação.
Prioridade (menor → maior): padrão < ajuste da aplicação < código da pipeline cadastrado no painel < opsteira.toml do repositório < regra obrigatória.
Regra obrigatória (`locked`): o ajuste é o do padrão em toda aplicação que pode segui-lo, e só muda aqui. Nos testes, cada uma pode ter os próprios; o que não pode é ficar sem.
"""
import json
from typing import Any

from . import pipecode, repoconfig, rollout
from .area import Area
from .db import ident
from .editrev import changed_meanwhile

# ajuste: colunas que ele ocupa em `apps`
GROUPS = {"auto_deploy": ("auto_deploy",), "deploy_window": ("deploy_window",), "tests": (), "custom_stages": ("custom_stages",), "trivy": ("trivy",), "trivy_block": ("trivy_block",), "require_ci": ("require_ci",),
          "require_approval": ("require_approval",), "backup_before_deploy": ("backup_before_deploy",), "release": (), "strategy": ("strategy", "rollout"), "memory": ("memory",), "cpus": ("cpus",)}
STEPS = {"tests": ("test_image", "test_command"), "release": ("release_command",)}
BOOLS = ("auto_deploy", "trivy", "trivy_block", "require_ci", "require_approval", "backup_before_deploy")
BUILTIN = {"auto_deploy": True, "deploy_window": "", "custom_stages": [], "trivy": True, "trivy_block": False, "require_ci": False, "require_approval": False, "backup_before_deploy": False,
           "test_image": "", "test_command": "", "release_command": "", "strategy": "rolling", "rollout": rollout.DEFAULT, "memory": "512m", "cpus": "1", "locked": []}
LABELS = {"auto_deploy": "Publicar a cada commit", "deploy_window": "Horário para publicar", "tests": "Testes", "custom_stages": "Etapas extras", "trivy": "Procurar vulnerabilidades", "trivy_block": "Vulnerabilidade crítica bloqueia",
          "require_ci": "Exigir CI verde", "require_approval": "Aprovação de um administrador", "backup_before_deploy": "Backup antes de publicar", "strategy": "Estratégia de publicação", "memory": "Memória", "cpus": "CPUs"}      # o que pode virar regra obrigatória
SETTING, CODE = "pipeline_defaults", "pipeline_defaults_code"


def _load(raw, blank):
    try:
        return json.loads(raw or "") or blank
    except ValueError:
        return blank


def _rollout(raw):
    """Troca gradual sem o caminho testado, que é de cada aplicação e nunca vem do padrão."""
    out = rollout.normalize(raw if isinstance(raw, dict) else _load(raw, {}))
    out.pop("probe_path", None)
    return out


class PipelineDefaultsMixin(Area):
    def pipeline_defaults(self) -> dict[str, Any]:
        saved = _load(self.db.setting(SETTING), {})
        return {**BUILTIN, **{k: v for k, v in saved.items() if k in BUILTIN}}

    @staticmethod
    def can_follow(app) -> bool:
        """A prévia de um Pull Request copia a aplicação de origem, e um aplicativo do catálogo não tem código para testar."""
        return not app.get("preview_of") and not app.get("store_item")

    def follows(self, app, locked=None) -> list[Any]:
        """O que esta aplicação acompanha: o que ela escolheu e o que é obrigatório."""
        chosen = _load(app.get("pipeline_follow"), [])
        must = (self.pipeline_defaults()["locked"] if locked is None else locked) if self.can_follow(app) else []
        return [k for k in GROUPS if k in chosen or k in must]

    def locks_for(self, app):
        """Regras obrigatórias que valem nesta publicação. O ambiente de teste segue as da produção, porque é nele que a versão é construída e testada."""
        if app.get("environment") == "test":
            app = self.p.apps.get_app(app["preview_of"])
        return self.pipeline_defaults()["locked"] if self.can_follow(app) else []

    def split_locked(self, app, cfg) -> tuple[dict[Any, Any], list[Any]]:
        """O opsteira.toml sem o que é obrigatório, e o nome do que ficou de fora."""
        out = {c: k for k in self.locks_for(app) if k not in STEPS for c in GROUPS[k]}
        names = {"stages": "custom_stages"}
        gone = {k: out[names.get(k, k)] for k in cfg if names.get(k, k) in out}
        return {k: v for k, v in cfg.items() if k not in gone}, sorted({LABELS[v] for v in gone.values()})

    def _default_columns(self, app, key, values) -> dict[Any, Any]:
        """O que o padrão grava nesta aplicação. O que não se aplica a ela fica no comportamento simples."""
        if key in STEPS:
            return {}
        if key == "strategy":
            probe = _load(app.get("rollout"), {}).get("probe_path")
            return {"strategy": values["strategy"] if app.get("kind", "web") == "web" else "rolling", "rollout": json.dumps({**_rollout(values["rollout"]), **({"probe_path": probe} if probe else {})})}
        if key == "require_ci":
            return {key: int(bool(values[key] and self.p.git.git_info(app)))}
        if key in BOOLS:
            return {key: int(bool(values[key]))}
        return {key: json.dumps(values[key]) if key == "custom_stages" else values[key]}

    @staticmethod
    def _value(app, key):
        """Valor atual em formato comparável e pronto para a tela."""
        if key in STEPS:
            return ""
        if key == "strategy":
            strategy = app.get("strategy") or "rolling"
            return {"strategy": strategy, "rollout": _rollout(app.get("rollout")) if strategy != "rolling" else {}}
        if key == "custom_stages":
            return _load(app.get(key), [])
        return bool(app.get(key)) if key in BOOLS else str(app.get(key) or "")

    def _default_value(self, app, key, values):
        return self._value(self._default_columns(app, key, values), key)

    def _from_code(self, app, values) -> list[Any]:
        """Ajustes que acompanham o padrão, mas que o opsteira.toml (ou o código da pipeline) trocou na última publicação."""
        return [k for k in self.follows(app) if self._value(app, k) != self._default_value(app, k, values)]

    @staticmethod
    def _step(app, key, values):
        """O comando que o padrão empresta a esta aplicação, ou vazio se ela tem o próprio."""
        own = app.get(STEPS[key][-1]) or key == "release" and app.get("kind") == "compose"
        return "" if own else values[STEPS[key][-1]]

    def default_steps(self, app) -> dict[Any, Any]:
        """Testes e comando de release que valem nesta publicação."""
        values = self.pipeline_defaults()
        return {c: values[c] for key in STEPS if key in self.follows(app) and self._step(app, key, values) for c in STEPS[key]}

    # ------------------------------------------------------------------ usado no cadastro, na edição e na publicação
    def follow_on_create(self, v) -> None:
        """Aplicação nova acompanha tudo, menos o que já veio diferente. Recebe e completa as colunas validadas."""
        values, follow = self.pipeline_defaults(), []
        for key, cols in GROUPS.items():
            given, default = any(c in v for c in cols), self._default_columns(v, key, values)
            if not given or key in values["locked"] or self._value({**default, **v}, key) == self._value(default, key):
                follow.append(key)
                v.update(default)
        v["pipeline_follow"] = json.dumps(follow)

    def follow_on_update(self, cur, v, asked) -> None:
        """`asked` = {ajuste: segue ou não}, das telas que mostram o padrão. Sem ele, mudar um ajuste já faz a aplicação deixar de acompanhar."""
        asked = asked or {}
        if not isinstance(asked, dict) or set(asked) - set(GROUPS):
            raise self.Error("ajuste desconhecido em pipeline_follow (use " + ", ".join(GROUPS) + ")")
        if any(asked.values()) and not self.can_follow(cur):
            raise self.Error("prévias e aplicativos do catálogo não acompanham a pipeline padrão", 409)
        before, values, new = self.follows(cur), self.pipeline_defaults(), {**cur, **v}
        locked = values["locked"] if self.can_follow(cur) else []
        follow = []
        for key, cols in GROUPS.items():
            changed = any(c in v for c in cols) and self._value(new, key) != self._value(cur, key)
            if key in locked and (changed or asked.get(key) is False):
                raise self.Error(f"{LABELS[key]} é regra obrigatória: vale igual em todas as aplicações e só muda em Pipeline padrão", 403)
            if not (asked[key] if key in asked else key in before and not changed):
                continue
            follow.append(key)
            if key not in before or key == "strategy" or any(new[c] != cur[c] for c in ("kind", "repo_url")):
                v.update(self._default_columns(new, key, values))
            else:
                for c in cols:
                    v.pop(c, None)
        if follow != before:
            v["pipeline_follow"] = json.dumps(follow)

    def _follow_columns(self, app) -> dict[Any, Any]:
        """O que precisa mudar nas colunas para a aplicação voltar ao padrão no que ela acompanha."""
        cols, values = {}, self.pipeline_defaults()
        for key in self.follows(app):
            if self._value(app, key) != self._default_value(app, key, values):
                cols.update(self._default_columns(app, key, values))
        return cols

    def follow_refresh(self, app, log) -> None:
        """No começo do deploy: volta ao padrão o que o opsteira.toml trocava antes e pode não trocar mais. O arquivo é aplicado logo depois."""
        self._write_app(app["id"], self._follow_columns(app))
        if self.follows(app):
            log("pipeline padrão: " + ("todos os ajustes seguem o padrão do painel" if len(self.follows(app)) == len(GROUPS) else "seguem o padrão do painel: " + ", ".join(self.follows(app))))

    def _write_app(self, app_id, cols) -> None:
        if cols:
            self.db.x(f"UPDATE apps SET {','.join(ident(c) + '=?' for c in cols)} WHERE id=?", (*cols.values(), app_id))

    # ------------------------------------------------------------------ tela da aplicação
    def pipeline_link(self, app) -> dict[str, Any]:
        """Como esta aplicação se liga ao padrão: o que ela acompanha e quanto vale cada ajuste no padrão."""
        values = self.pipeline_defaults()
        return {"can_follow": self.can_follow(app), "follow": self.follows(app), "locked": values["locked"] if self.can_follow(app) else [], "from_code": self._from_code(app, values),
                "defaults": {**{k: self._default_value(app, k, values) for k in GROUPS if k != "strategy" and k not in STEPS}, "tests": values["test_command"], "release": values["release_command"], "strategy": values["strategy"], "rollout": _rollout(values["rollout"])}}

    # ------------------------------------------------------------------ tela Pipeline padrão
    def _followable(self) -> list[Any]:
        return [a for a in self.db.q("SELECT * FROM apps ORDER BY name") if self.can_follow(a)]

    def pipeline_defaults_view(self) -> dict[str, Any]:
        values, apps = self.pipeline_defaults(), []
        for a in self._followable():
            follow = self.follows(a)
            apps.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "follow": follow, "own": [k for k in GROUPS if k not in follow],
                         "different": [k for k in GROUPS if k not in follow and self._value(a, k) != self._default_value(a, k, values)], "from_code": self._from_code(a, values)})
        return {"values": values, "code": self._defaults_code(values), "updated_at": self.db.setting_at(SETTING), "apps": apps}

    # ------------------------------------------------------------------ o padrão escrito como código
    def _defaults_code(self, values, text=None):
        """O código destes ajustes. O texto da pessoa (com os comentários dela) continua enquanto disser a mesma coisa."""
        text = self.db.setting(CODE) if text is None else str(text)
        try:
            if text and self._parse_defaults(text) == self._clean_defaults(values):
                return text
        except (self.Error, repoconfig.ConfigError):
            pass
        return pipecode.write_defaults(values)

    def _parse_defaults(self, text) -> dict[str, Any]:
        return self._clean_defaults(pipecode.parse_defaults(text, BUILTIN))

    def pipeline_defaults_code(self, d) -> dict[str, Any]:
        """Confere o código (com a linha de cada erro) ou escreve o código dos ajustes da tela."""
        if "values" in d:
            values = self._clean_defaults(d["values"])
            return {"ok": True, "problems": [], "values": values, "code": self._defaults_code(values, d.get("code") or "")}
        text = str(d.get("code", ""))
        try:
            return {"ok": True, "problems": [], "values": self._parse_defaults(text)}
        except repoconfig.ConfigError as e:
            return {"ok": False, "problems": pipecode.problems(text, e)}
        except self.Error as e:
            return {"ok": False, "problems": [{"line": None, "text": str(e)}]}

    def _from_request(self, d):
        """Os ajustes pedidos: do formulário ou, quando vem `code`, do código. Devolve também o texto a guardar."""
        if not isinstance(d, dict) or "code" not in d:
            return self._clean_defaults(d), ""
        r = self.pipeline_defaults_code({"code": d["code"]})
        if not r["ok"]:
            raise self.Error("; ".join((f"linha {p['line']}: " if p["line"] else "") + p["text"] for p in r["problems"]))
        return r["values"], str(d["code"])

    def _clean_defaults(self, d) -> dict[str, Any]:
        if not isinstance(d, dict):
            raise self.Error("configuração inválida")
        extra = sorted(set(d) - set(BUILTIN))
        if extra:
            raise self.Error("estes ajustes são de cada aplicação e não têm padrão: " + ", ".join(extra))
        d = dict(d)
        locked = d.pop("locked", None)
        v = self.p.apps._validate_app(d, partial=True)
        out = self.pipeline_defaults()
        for k in v:
            out[k] = bool(v[k]) if k in BOOLS else json.loads(v[k]) if k == "custom_stages" else _rollout(v[k]) if k == "rollout" else v[k]
        if locked is not None:
            if not isinstance(locked, list) or set(map(str, locked)) - set(LABELS):
                raise self.Error("regra obrigatória desconhecida (use " + ", ".join(LABELS) + ")")
            out["locked"] = [k for k in LABELS if k in locked]
        if bool(out["test_image"]) != bool(out["test_command"]):
            raise self.Error("testes: preencha a imagem e o comando, ou deixe os dois vazios")
        return out

    def _changes(self, app, keys, new, old=None) -> list[Any]:
        """`old` é o padrão que a aplicação já seguia; sem ele, ela ainda não seguia nada."""
        steps = [{"key": k, "from": self._step(app, k, old) if old else "", "to": self._step(app, k, new)} for k in keys if k in STEPS]
        return [c for c in steps if c["from"] != c["to"]] + [{"key": k, "from": self._value(app, k), "to": self._default_value(app, k, new)} for k in keys if self._value(app, k) != self._default_value(app, k, new)]

    def _impact(self, app, changes, values) -> dict[str, Any]:
        lacks = any(c["key"] == "require_ci" and c["to"] for c in changes) and not self.p.git.github_for(app)
        return {"id": app["id"], "name": app["name"], "changes": changes, "needs_token": bool(lacks), "needs_tests": self._lacks_tests(app, values)}

    def _lacks_tests(self, app, values) -> bool:
        """Testes obrigatórios, e nem a aplicação nem o padrão têm um que barre: a próxima publicação dela para."""
        return "tests" in values["locked"] and not (app["test_command"] or values["test_command"] or self.p.testing.has_gate_test(app["id"]))

    def _defaults_plan(self, d) -> tuple[Any, Any, Any, Any]:
        (new, text), old, plan = self._from_request(d), self.pipeline_defaults(), []
        for a in self._followable():
            before, code = self.follows(a), self._from_code(a, old)
            joins = [k for k in new["locked"] if k not in before or k in code]        # passa a valer para ela por ser obrigatório
            changes = self._changes(a, [k for k in before if k not in code], new, old) + self._changes(a, joins, new)
            if changes or self._lacks_tests(a, new) and not self._lacks_tests(a, old):
                plan.append((a, changes))
        return old, new, plan, text

    def pipeline_defaults_preview(self, actor, d) -> dict[str, Any]:
        """O que mudaria em cada aplicação, sem gravar nada."""
        self.require(actor, "admin")
        old, new, plan, text = self._defaults_plan(d)
        return {"changed": [k for k in BUILTIN if old[k] != new[k]], "text_changed": bool(text) and text != self.db.setting(CODE), "apps": [self._impact(a, c, new) for a, c in plan]}

    def pipeline_defaults_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        d = dict(d) if isinstance(d, dict) else d
        seen = d.pop("seen", False) if isinstance(d, dict) else False       # False: não veio (None é "nunca foi salvo")
        with self.p._defaults_lock:
            if seen is not False and seen != self.db.setting_at(SETTING):
                raise changed_meanwhile("a Pipeline padrão mudou")
            old, new, plan, text = self._defaults_plan(d)
            self.db.set_setting(SETTING, json.dumps(new))
            self.db.set_setting(CODE, text or self._defaults_code(new))
            for a, changes in plan:
                for c in changes:
                    self._write_app(a["id"], self._default_columns(a, c["key"], new))
            for a in self._followable():        # quem passou a acompanhar por obrigação continua acompanhando se a regra deixar de existir
                if set(new["locked"]) - set(_load(a["pipeline_follow"], [])):
                    self._write_app(a["id"], {"pipeline_follow": json.dumps(self.follows(a, new["locked"]))})
        changed = [k for k in BUILTIN if old[k] != new[k]]
        self.db.audit(actor["username"], "pipeline.padrao_alterado", ", ".join(changed) or "sem mudança", "aplicações: " + (", ".join(a["name"] for a, _ in plan) or "nenhuma"))
        return {"changed": changed, "apps": len(plan)}

    def pipeline_follow_all(self, actor, app_ids, dry_run=False) -> dict[str, Any]:
        """Faz as aplicações escolhidas acompanharem o padrão em tudo. Com `dry_run`, só diz o que mudaria."""
        self.require(actor, "admin")
        if not isinstance(app_ids, list) or not app_ids:
            raise self.Error("escolha ao menos uma aplicação")
        with self.p._defaults_lock:
            values, plan = self.pipeline_defaults(), []
            for i in app_ids:
                a = self.p.apps.get_app(i)
                if not self.can_follow(a):
                    raise self.Error(f"{a['name']} não acompanha a pipeline padrão", 409)
                plan.append((a, self._changes(a, [k for k in GROUPS if k not in self.follows(a)], values)))
            if not dry_run:
                for a, changes in plan:
                    cols = {"pipeline_follow": json.dumps(list(GROUPS))}
                    for c in changes:
                        cols.update(self._default_columns(a, c["key"], values))
                    self._write_app(a["id"], cols)
                    self.db.audit(actor["username"], "pipeline.padrao_seguido", a["name"], ",".join(c["key"] for c in changes) or "sem mudança de valores")
        return {"apps": [self._impact(a, c, values) for a, c in plan]}
