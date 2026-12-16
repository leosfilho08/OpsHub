"""Plugin de callback do Ansible: envia o resultado de cada execução ao Terabits Panel (monitoramento do Ansible).

Ative com PANEL_URL e PANEL_TOKEN no ambiente (token de API de um usuário dev/admin do painel):
    export PANEL_URL=http://127.0.0.1:8090 PANEL_TOKEN=...
    ansible-playbook playbooks/site.yml            # o ansible.cfg deste projeto já habilita o plugin
Sem as variáveis o plugin não faz nada; falha de rede nunca derruba o playbook.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request

from ansible import context
from ansible.plugins.callback import CallbackBase

DOCUMENTATION = """
    name: terabits_report
    type: notification
    short_description: envia o resumo da execução ao Terabits Panel
    description:
      - No fim do playbook envia hosts, contagens e falhas para POST /api/ansible/runs.
"""


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "terabits_report"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.playbook, self.start, self.failures, self.check = "", time.time(), [], False

    def v2_playbook_on_start(self, playbook):
        self.playbook = os.path.basename(getattr(playbook, "_file_name", "") or "playbook")
        self.start = time.time()
        self.check = bool(context.CLIARGS.get("check"))

    def _fail(self, result, kind):
        res = result._result if hasattr(result, "_result") else {}
        msg = str(res.get("msg") or res.get("stderr") or kind)[:300]
        if len(self.failures) < 30:
            self.failures.append({"host": result._host.get_name(), "task": result._task.get_name(), "msg": msg})

    def v2_runner_on_failed(self, result, ignore_errors=False):
        if not ignore_errors:
            self._fail(result, "falhou")

    def v2_runner_on_unreachable(self, result):
        self._fail(result, "host inalcançável")

    def v2_playbook_on_stats(self, stats):
        url, token = os.environ.get("PANEL_URL", "").rstrip("/"), os.environ.get("PANEL_TOKEN", "")
        report_file = os.environ.get("TB_REPORT_FILE", "")      # execução iniciada pelo próprio painel: grava o resumo num arquivo local
        if not report_file and (not url or not token):
            return
        hosts, tot = [], {"ok": 0, "changed": 0, "failed": 0, "unreachable": 0, "skipped": 0}
        for h in sorted(stats.processed.keys()):
            s = stats.summarize(h)
            hosts.append({"name": h, **{k: s.get(k, 0) for k in tot}})
            for k in tot:
                tot[k] += s.get(k, 0)
        check = self.check
        body = json.dumps({"playbook": self.playbook, "started_at": self.start, "duration": round(time.time() - self.start, 1), "check_mode": check,
                           "hosts": hosts, "failures": self.failures, **tot}).encode()
        if report_file:
            try:
                with open(report_file, "w") as f:
                    json.dump(json.loads(body), f)
            except OSError as e:
                self._display.warning(f"OpsHub: não foi possível gravar o resumo ({e})")
            return
        req = urllib.request.Request(url + "/api/ansible/runs", data=body, method="POST", headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        try:
            urllib.request.urlopen(req, timeout=10).read()
            self._display.display("Terabits: resultado enviado ao painel", color="green")
        except Exception as e:  # noqa: BLE001
            self._display.warning(f"Terabits: não foi possível enviar o resultado ao painel ({e})")
