"""Estágio que traz para a produção a imagem já testada no ambiente de teste, sem construir de novo."""
import json

from . import gitops
from .part import Part
from .pipelinebase import StageFailed


class PromoteStages(Part):
    def _promote(self) -> str:
        """→ nome da imagem na produção. O nome é próprio dela: limpar as versões antigas do teste não apaga o que a produção usa."""
        image = f"tb/{self.slug}:{self.id}-{self.sha7}"

        def promote(log) -> None:
            tested = self.db.one("SELECT * FROM deployments WHERE id=?", (self.dep["promoted_from"],))
            test = self.db.one("SELECT * FROM apps WHERE id=?", (tested["app_id"],)) if tested else None
            if not test:
                raise StageFailed("o ambiente de teste desta versão foi removido")
            log(f"versão {self.sha7} de {test['name']} (pipeline #{tested['id']}): a mesma imagem segue para a produção, sem novo build")
            self._bring_history(test, log)
            self._apply_repo_config(json.loads(tested["snapshot"] or "{}").get("repo") or {}, log)
            self._bring_image(tested, test, image, log)
        self._stage("promote", promote)
        return image

    def _bring_history(self, test, log) -> None:
        """O clone da produção acompanha o commit, para o histórico e a comparação entre versões. Sem o provedor de Git no ar, a promoção segue."""
        try:
            gitops.sync(self.p.git.repo_of(self.app), self.p.git.clone_token(self.app), test["branch"], self.repo, ref=self.dep["commit_sha"])
        except gitops.GitError as e:
            log(f"⚠ histórico de commits não atualizado agora: {str(e)[:160]}")
            return
        self.p.deploys.history_capture(self.app, self.id, self.dep["commit_sha"], log)

    def _bring_image(self, tested, test, image, log) -> None:
        try:
            self.p.security.gate_artifact(test, tested["image"], self.engine, self.policy, log, "imagem testada")
        except self.p.Error as e:
            raise StageFailed(str(e)) from None
        if not self.engine.tag(tested["image"], image):
            raise StageFailed("a imagem testada não está mais neste computador; publique de novo no ambiente de teste")
        self.image_id = self.engine.image_id(image)
        if self.image_id != self.engine.image_id(tested["image"]):
            raise StageFailed("a imagem copiada não é igual à testada; promova de novo")
        self.db.x("UPDATE deployments SET image=? WHERE id=?", (image, self.id))
        log(f"✔ imagem {(self.image_id or 'sem identificação')[7:19]}, igual à do teste")
        info = self.p.security.artifact_promote(tested, self.dep, self.app, image, self.image_id)
        if info:
            log(f"✔ SBOM do teste com {info['components']} componente(s), atestado para a produção")
