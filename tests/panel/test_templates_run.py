"""Os projetos-modelo precisam passar nos PRÓPRIOS testes: roda de verdade o comando de teste de cada modelo (sem rede) numa cópia limpa.
Pegou o caso do `node --test test/`, que o Node 21+ interpreta como arquivo e quebra com 'Cannot find module'."""
import shutil
import subprocess
from pathlib import Path

import pytest

from panel import diagnose, templates as T

OFFLINE = {"nextjs-postgres": "node", "node-worker": "node", "node-compose": "node", "python-cron": "python3", "static-nginx": "test"}


@pytest.mark.parametrize("tid", sorted(OFFLINE))
def test_template_passes_its_own_test_command(tid, tmp_path):
    if shutil.which(OFFLINE[tid]) is None:
        pytest.skip(f"{OFFLINE[tid]} não instalado")
    t = T.TEMPLATES[tid]
    T.write_repo(tid, Path(tmp_path))
    cmd = t["test_command"].replace("python -m", "python3 -m")
    r = subprocess.run(cmd, shell=True, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, (r.stdout + r.stderr)[-600:]


def test_every_template_declares_a_test_command_in_toml():
    for tid, t in T.TEMPLATES.items():
        toml = T.toml_for(t)
        assert ("[test]" in toml) == bool(t.get("test_command")), tid


def test_node_test_never_gets_a_directory_argument():
    for tid, t in T.TEMPLATES.items():
        assert "--test test" not in (t.get("test_command") or ""), tid


def test_diagnosis_explains_directory_argument_not_missing_dependency():
    r = diagnose.analyze("test", "Error: Cannot find module '/src/test'\n  code: 'MODULE_NOT_FOUND'")
    assert r["matched"] == "test_cmd_path" and "node --test" in " ".join(r["fix"])
    assert diagnose.analyze("test", "Error: Cannot find module 'express'")["matched"] == "npm_install"


def test_version_route_answers_with_the_published_commit():
    """O smoke test compara /version com o commit: um valor fixo no modelo derruba toda publicação dele."""
    for tid, t in T.TEMPLATES.items():
        files = T.files_of(tid)
        if any("/version" in text or name.startswith("app/version") for name, text in files.items() if name != "README.md"):
            assert "APP_VERSION" in "".join(files.values()), tid
