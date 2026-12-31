"""Testes que o código tem e ninguém ligou. Sem este aviso, a etapa Testes aparecia como «não rodou» e parecia defeito."""
from typing import Any

from . import testdetect
from .area import Area
from .apptests import MAX_TESTS


class IdleTestsMixin(Area):
    def idle_tests(self, a):
        """Os testes do código que a publicação deixa de rodar, ou None quando a aplicação já tem algum teste (ligado ou desligado de propósito).
        Só entram os que precisam apenas do código: um que abre a aplicação pode criar dados, e isso a pessoa decide na aba Testes."""
        if a["preview_of"] or a["store_item"] or self.db.one("SELECT 1 FROM app_tests WHERE app_id=?", (a["id"],)):
            return None
        if any({**a, **self.p.deploys.default_steps(a)}[k] for k in ("test_image", "test_command")):
            return None
        last = self.db.one("SELECT MAX(id) AS id FROM deployments WHERE app_id=?", (a["id"],))["id"]
        known = self._idle_seen.get(a["id"])
        if known and known[0] == last:
            return known[1]
        found = [t for t in testdetect.detect(self.p.deploys._repo_dir(a)) if not t["opens_app"]][:MAX_TESTS]
        if a["id"] not in self.p._running:              # no meio de uma publicação a pasta do código ainda está mudando
            self._idle_seen[a["id"]] = (last, found)
        return found

    def idle_view(self, a, stages, trigger="") -> dict[str, Any] | None:
        """O que a tela diz quando a etapa Testes foi pulada: {"names": [...]} ou None quando pular era o esperado."""
        if trigger in ("rollback", "scale", "promote") or not any(s["name"] == "test" and s["status"] == "skipped" for s in stages):
            return None
        found = self.idle_tests(a)
        return None if found is None else {"names": [t["name"] for t in found]}

    def adopt_tests(self, actor, app_id) -> dict[str, Any]:
        """Liga os testes do código e já roda cada um na versão no ar. Eles só avisam: barrar a publicação é escolha de quem cuida da aplicação."""
        self.require(actor, "dev")
        with self.p._edit_mu:                           # dois cliques não cadastram duas vezes
            found = self.idle_tests(self.p.apps.get_app(app_id))
            if not found:
                raise self.Error("não há testes para ligar: a aplicação já tem testes cadastrados ou o código não tem nenhum que o painel reconheça", 409)
            for t in found:
                self.test_save(actor, app_id, {**{k: t[k] for k in ("name", "image", "command", "dir")}, "source": "app", "moment": "before", "blocking": False})
        return {"added": len(found), **self.start_tests(actor, app_id)}
