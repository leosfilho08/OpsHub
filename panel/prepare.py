"""Baixa antes o que toda publicação usa: a imagem do Git, o scanner e a lista de vulnerabilidades.

Sem isto, a primeira publicação depois de instalar ou atualizar o painel esperava esses downloads dentro das etapas Código e Segurança, e
parecia travada. Aqui eles começam logo que o painel abre, sem segurar ninguém. Quem publicar no meio espera o mesmo download, com o
andamento na etapa. A lista de vulnerabilidades vale um dia: enquanto houver publicações, ela é renovada."""
import json
import shutil
import time
from typing import Any

from . import progress
from .area import Area
from .imagescan import last_words
from .problems import reason
from .toolbox import GIT_IMAGE, ToolError

KEY = "prepare_state"
AGAIN, RETRY = 6 * 3600, 900        # depois de dar certo, e depois de falhar
SOON = 60                           # há uma publicação andando que ficou sem varredura
QUIET_DAYS = 7                      # sem publicação há tanto tempo, a lista não é renovada: ela ocupa a internet à toa
NEED_GB = 6                         # as imagens e a lista ocupam uns 2,5 GB; abaixo disto, o espaço que resta é das aplicações
WRITE_SECONDS = 2


class PrepareMixin(Area):
    _prepare_at = 0.0

    def prepare_tick(self) -> None:
        if time.time() < self._prepare_at or not hasattr(self.engine, "bring") or not self.engine.available()[0]:
            return
        self._prepare_at = time.time() + AGAIN          # antes do trabalho: uma publicação sem varredura, no meio dele, pede outra volta
        if not self.prepare():
            self._prepare_at = time.time() + RETRY
        elif self.p.monitoring.scan_owed():
            self._prepare_at = time.time() + SOON

    def _prepare_forget(self, name) -> None:
        """O que estava pronto não serve mais: a próxima volta confere de novo."""
        state = self.prepare_state()
        state.pop(name, None)
        self.db.set_setting(KEY, json.dumps(state, ensure_ascii=False))
        self._prepare_at = 0.0

    def _wants_scan(self) -> bool:
        if self.tools_pending("trivy"):
            return False
        apps = self.db.one("SELECT COUNT(*) n, COALESCE(SUM(trivy),0) scan FROM apps")
        if apps["n"] and not apps["scan"]:
            return False
        first = (self.prepare_state().get("scan") or {}).get("ok") is not True
        return first or bool(self.db.one("SELECT 1 FROM deployments WHERE started_at>? LIMIT 1", (time.time() - QUIET_DAYS * 86400,)))

    def prepare(self):
        """→ se tudo o que é preciso está aqui."""
        state, all_ok = self.prepare_state(), True
        for name, wanted, work in (("git", self.p.tools.on, self._prepare_git), ("scan", self._wants_scan(), self.engine.scan_ready)):
            if not wanted:
                continue
            last = [0.0]

            def tell(text, name=name, last=last) -> None:
                if time.time() - last[0] >= WRITE_SECONDS:
                    last[0] = time.time()
                    self._prepare_note(state, name, None, text)
            if shutil.disk_usage(self.cfg.data_dir).free < NEED_GB * 1e9 and not (state.get(name) or {}).get("ok"):
                ok, out = False, f"há menos de {NEED_GB} GB livres; a primeira publicação baixa só o que precisar"
            else:
                with progress.heard(tell):
                    ok, out = work()
            self._prepare_note(state, name, ok, "" if ok else reason(last_words(out))[-200:])
            all_ok = all_ok and ok
        return all_ok

    def _prepare_git(self) -> tuple[bool, str]:
        try:
            self.p.tools.ready(GIT_IMAGE)
        except ToolError as e:
            return False, str(e)
        return True, ""

    def _prepare_note(self, state, name, ok, text) -> None:
        state[name] = {"ok": ok, "text": text, "at": time.time()}
        self.db.set_setting(KEY, json.dumps(state, ensure_ascii=False))

    def prepare_state(self):
        return json.loads(self.db.setting(KEY) or "{}")

    def prepare_checks(self) -> list[Any]:
        """Para o Diagnóstico: [(nome, pronto, detalhe)]."""
        state, out = self.prepare_state(), []
        for name, title in (("git", "Git isolado, que baixa o código"), ("scan", "Scanner e lista de vulnerabilidades")):
            s = state.get(name)
            if s:
                out.append((title, s["ok"], "pronto" if s["ok"] else s["text"] or "baixando"))
        return out
