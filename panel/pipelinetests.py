"""Os testes cadastrados na aba Testes dentro da pipeline: antes de publicar (com o código ou com a candidata) e depois de publicar."""
import contextlib
from collections.abc import Iterator

from .apptests import Place
from .part import Part
from .pipelinebase import StageFailed


class TestStages(Part):
    def _test_stage(self) -> None:
        """Estágio Testes: o comando da configuração da pipeline e, depois dele, os testes da aplicação que só precisam do código."""
        def test(log) -> str | None:
            mine = self.p.testing.tests_for(self.app, "before", opens=False)
            result = self._pipeline_test(log, mine)
            with self._here(bool(mine)):
                warned = self._run_cases(mine, Place(self.app, self.dep_sha(), self.id), log)
            return "warning" if "warning" in (result, warned) else None if mine else result
        self._stage("test", test)

    @contextlib.contextmanager
    def _here(self, busy) -> Iterator[None]:
        """Os testes da aba Testes sempre rodam neste servidor: com o build em outra máquina, eles esperam a vez como um build daqui."""
        if not busy or self.maker is self.engine:
            yield
            return
        with self.p.work.turn((self.id, "testes"), self._in_line) as waited:
            if waited:
                self._started()
            yield

    def _pipeline_test(self, log, mine) -> str | None:
        a = self.app
        if a["test_command"] and a["test_image"]:
            self._test_image(a["test_image"], log)
            ok, out = self.maker.run_tests(a["test_image"], a["test_command"], self.repo, a["context_dir"], name=f"tb-{self.slug}-teste", cache=self.slug)
            log(out)
            if not ok:
                raise StageFailed("testes falharam")
            return None
        if "tests" in self.p.deploys.locks_for(a) and not self.p.testing.has_gate_test(self.p.testing._tests_owner(a)):
            raise StageFailed("os testes são obrigatórios na Pipeline padrão e esta aplicação não tem nenhum que barre a publicação: cadastre um na aba Testes")
        if a["test_command"] or a["test_image"]:
            log("⚠ os testes NÃO rodaram: falta " + ("a imagem de teste (ex.: node:22-alpine)" if a["test_command"] else "o comando de teste (ex.: npm test)"))
            return "warning"
        if not mine:
            log("nenhum teste ligado para esta aplicação")
            found = self.p.testing.idle_tests(self.app)
            if found:
                log(f"⚠ o código tem testes que esta publicação não rodou: {', '.join(t['name'] for t in found)}. Para rodar em toda publicação, ligue na aba Testes")
        return "skipped"

    def dep_sha(self):
        return self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (self.id,))["commit_sha"] or ""

    def _run_cases(self, tests, place, log) -> str | None:
        """Roda os testes e barra a publicação se um dos que barram falhar. «warning» quando só falhou o que avisa."""
        if not tests:
            return None
        log(f"{len(tests)} teste(s) da aba Testes:" if len(tests) > 1 else "1 teste da aba Testes:")
        stops, warns = self.p.testing.run_tests_in(tests, place, log)
        if stops:
            raise StageFailed("teste que barra a publicação falhou: " + ", ".join(stops))
        return "warning" if warns else None

    def _test_candidate(self, name, port, log) -> str | None:
        """Testes de «Antes de publicar» que abrem a aplicação: rodam contra a candidata, que ninguém acessa ainda."""
        return self._run_cases(self.p.testing.tests_for(self.app, "before", opens=True), Place(self.app, self.dep_sha(), self.id, url=f"http://127.0.0.1:{port}", container=name), log)

    def _after_tests(self, pl) -> None:
        """Estágio «Testes depois de publicar», com a versão nova já no ar. Se um que barra falhar, a versão anterior volta sozinha."""
        if not self.db.one("SELECT 1 FROM stages WHERE deployment_id=? AND name='verify'", (self.id,)):
            return
        self._stage("verify", lambda log: self._run_cases(self.p.testing.tests_for(self.app, "after"), self.p.testing._place_at(self.app, pl, self.dep_sha(), self.id), log))
