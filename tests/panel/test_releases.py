"""Versões numeradas: a etiqueta no git, a lista de mudanças e a atualização que só instala o que tem número."""
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from panel import __version__, releases, updater
from panel.service import PanelError
from test_updater import clone, publish, pw, sh          # noqa: F401  (clone é um fixture)

CODE = Path(__file__).resolve().parents[2]
NOTES = "# O que mudou\n\n## Próxima versão\n\n- Ainda não saiu.\n"


@pytest.fixture
def numbered(clone):          # noqa: F811
    """O painel instalado está na 2.1.0 e segue as versões numeradas."""
    clone.db.set_setting("update_channel", "")
    release(clone, "2.1.0", "Primeira")
    sh(clone.work, "pull", "-q", "--tags", "origin", "main")
    return clone


def release(p, version, *items, tag=True):
    log = p.dev / "CHANGELOG.md"
    old = log.read_text().split("- Ainda não saiu.\n")[1] if log.exists() else ""
    log.write_text(NOTES + f"\n## {version} (26/12/2026)\n\n" + "".join(f"- {x}\n" for x in items) + old)
    sh(p.dev, "add", "."); sh(p.dev, "commit", "-m", "versão " + version); sh(p.dev, "push", "origin", "HEAD:main")
    if tag:
        sh(p.dev, "tag", "v" + version); sh(p.dev, "push", "origin", "v" + version)


# ------------------------------------------------------------------ o arquivo do projeto
def test_changelog_of_this_version_is_ready_to_ship():
    found = releases.installed(CODE)
    assert found[0]["version"] == __version__, "escreva a versão nova no CHANGELOG.md"
    numbers = [releases.order("v" + v["version"]) for v in found]
    assert numbers == sorted(set(numbers), reverse=True)
    for v in found:
        assert v["items"] and datetime.strptime(v["date"], "%d/%m/%Y")
        assert all(x.count("**") % 2 == 0 for x in v["items"]), "negrito sem fechar"
    heads = [x for x in (CODE / releases.CHANGELOG).read_text().splitlines() if x.startswith("## ")]
    assert all(releases.HEAD_RX.match(x) or x == "## Próxima versão" for x in heads)


def test_github_only_tags_what_passed_every_test():
    import yaml
    jobs = yaml.safe_load((CODE / ".github/workflows/panel-tests.yml").read_text())["jobs"]
    assert set(jobs["versao"]["needs"]) == set(jobs) - {"versao"}
    assert "refs/heads/develop" in jobs["versao"]["if"]
    out = subprocess.run([sys.executable, "-m", "panel.releases"], cwd=CODE, capture_output=True, text=True, check=True).stdout
    assert out.startswith("- ") and "Próxima" not in out


def test_order_and_items_over_two_lines():
    assert max(["v2.9.1", "v2.10.0", "v2.9.9"], key=releases.order) == "v2.10.0"
    assert releases.order("v2.1") is None and releases.order("v2.1.0-beta") is None
    one, = releases.parse("## 1.0.0 (01/02/2026)\n\n- uma linha\n  e a outra\n\n## Outra coisa\n- fora\n")
    assert one["items"] == ["uma linha e a outra"]


# ------------------------------------------------------------------ a atualização
def test_a_change_without_a_number_is_not_offered(numbered, admin):
    publish(numbered)
    st = numbered.update_check(admin)
    assert st["behind"] == 0 and st["latest"] == "2.1.0"
    assert numbered.update_apply(admin, pw())["updated"] is False and not numbered.restarts


def test_only_the_numbered_version_is_installed_with_its_notes(numbered, admin):
    release(numbered, "2.2.0", "**Novo:** isto", "e aquilo")
    release(numbered, "2.10.0", "maior que a 2.9")
    publish(numbered, "X = 'ainda sem numero'\n")
    st = numbered.update_check(admin)
    assert st["latest"] == "2.10.0" and [v["version"] for v in st["news"]] == ["2.10.0", "2.2.0"]
    assert st["news"][1]["items"] == ["**Novo:** isto", "e aquilo"] and st["changes"] == []
    assert numbered.update_status(admin)["news"] == st["news"], "a lista continua na tela ao voltar"
    r = numbered.update_apply(admin, pw())
    assert r["updated"] and r["to"] == "2.10.0" and r["from"] == "2.1.0"
    assert (numbered.work / "panel" / "ok.py").read_text() == "X = 1\n", "a mudança depois da versão ficou de fora"
    st = numbered.update_status(admin)
    assert st["behind"] == 0 and st["previous_name"] == "2.1.0"
    assert numbered.update_rollback(admin, pw())["to"] == "2.1.0"


def test_who_is_ahead_of_the_last_version_waits_for_the_next(numbered, admin):
    publish(numbered)
    sh(numbered.work, "pull", "-q", "origin", "main")
    head = sh(numbered.work, "rev-parse", "HEAD")
    assert numbered.update_check(admin)["behind"] == 0
    numbered.update_apply(admin, pw())
    assert sh(numbered.work, "rev-parse", "HEAD") == head, "atualizar nunca volta o código"
    release(numbered, "2.2.0", "a próxima")
    assert numbered.update_check(admin)["latest"] == "2.2.0" and numbered.update_apply(admin, pw())["updated"]


def test_choosing_every_change_and_back(numbered, admin):
    release(numbered, "2.2.0", "com número")
    publish(numbered, msg="sem número")
    numbered.update_check(admin)
    st = numbered.update_channel_set(admin, {"channel": "every"})
    assert st["behind"] == 2 and "sem número" in st["changes"][0] and st["news"][0]["version"] == "2.2.0"
    assert numbered.update_channel_set(admin, {"channel": "versions"})["behind"] == 1
    with pytest.raises(PanelError, match="escolha"):
        numbered.update_channel_set(admin, {"channel": "nightly"})


def test_changes_without_a_number_are_announced(numbered, admin):
    assert numbered.update_check(admin)["unnumbered"] == 0
    publish(numbered, msg="sem número")
    st = numbered.update_check(admin)
    assert st["behind"] == 0 and st["unnumbered"] == 1
    st = numbered.update_channel_set(admin, {"channel": "every"})
    assert st["behind"] == 1 and st["unnumbered"] == 0 and numbered.update_apply(admin, pw())["updated"]


def test_a_version_from_another_branch_is_ignored(numbered, admin):
    sh(numbered.dev, "checkout", "-q", "-b", "teste")
    (numbered.dev / "panel" / "ok.py").write_text("X = 'teste'\n")
    sh(numbered.dev, "commit", "-am", "outra branch"); sh(numbered.dev, "tag", "v9.0.0"); sh(numbered.dev, "push", "origin", "teste", "v9.0.0")
    assert numbered.update_check(admin)["behind"] == 0 and numbered.update_status(admin)["latest"] == "2.1.0"


def test_repository_without_versions(clone, admin):          # noqa: F811
    clone.db.set_setting("update_channel", "")
    publish(clone)
    st = clone.update_check(admin)
    assert st["behind"] == 0 and st["latest"] == "" and st["history"] == []


# ------------------------------------------------------------------ o mesmo pelo terminal
def test_terminal_follows_the_choice_made_in_the_panel(numbered, admin):
    def plan():
        return releases.next_version(numbered.cfg, lambda *a: updater.default_git(a, cwd=numbered.work), numbered.work)
    assert plan() == ["", "Nenhuma versão nova"]
    release(numbered, "2.2.0", "**Novo:** isto")
    publish(numbered, msg="sem número")
    numbered.update_check(admin)
    assert plan() == ["refs/tags/v2.2.0", "2.2.0 (26/12/2026)", "  - Novo: isto"]
    numbered.update_channel_set(admin, {"channel": "every"})
    lines = plan()
    assert lines[0] == "origin/main" and lines[1] == "2 mudanças em origin/main:" and re.search("sem número", lines[2])
