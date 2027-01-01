"""Desinstalar: a lista separa o que é da Opsteira do que não é. Só com --ver, que sai antes de apagar: o resto mexeria na instalação de quem roda os testes."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/uninstall.sh"
DOCKER = r"""#!/bin/bash
echo "$*" >> "$LOG"
case "$*" in
  "ps -aq --filter "*) echo m1 ;;
  "ps -aq") echo a1; echo a2; echo a3 ;;
  inspect*Labels*) printf 'tb-loja rede:opsteira opsteira.app \ntb-alheio rede:bridge \nblog rede:opsteira \n' ;;
  inspect*volume*) for c in "${@:4}"; do [ "$c" != tb-loja ] || { echo tb-vol-loja-dados; echo antigo; }; done ;;
  inspect*bind*) ;;
  inspect*) echo monitoring-grafana-1 ;;
  "volume ls -q") printf 'tb-trivy-cache\nmeu-volume\n' ;;
  "network ls --format"*) printf 'opsteira\nbridge\n' ;;
  "image ls"*) printf 'tb/loja:1-abc\npostgres:17\n' ;;
esac
"""


def look(tmp_path, *args, home=None):
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin/docker").write_text(DOCKER)
    (tmp_path / "bin/docker").chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "OPSTEIRA_HOME": str(home or tmp_path / ".opsteira"), "LOG": str(tmp_path / "log"), "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(SCRIPT), "--ver", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=30)
    asked = (tmp_path / "log").read_text() if (tmp_path / "log").exists() else ""
    assert " rm " not in f" {asked} ".replace("\n", " ")
    return r


def test_the_short_way_keeps_apps_and_data(tmp_path):
    r = look(tmp_path)
    goes, stays = r.stdout.split("Fica como está")
    assert r.returncode == 0 and "monitoring-grafana-1" in goes and "tb-loja" not in goes and "tb-loja" in stays


def test_the_full_list_has_only_what_is_ours(tmp_path):
    goes, stays = look(tmp_path, "--tudo").stdout.split("Dados em outro lugar")
    assert all(x in goes for x in ("tb-loja", "tb-vol-loja-dados", "tb-trivy-cache", "tb/loja:1-abc", "opsteira"))
    assert not any(x in goes for x in ("tb-alheio", "blog", "meu-volume", "postgres", "bridge", "antigo")) and "volume antigo" in stays


def test_a_folder_that_is_not_only_ours_is_refused(tmp_path):
    r = look(tmp_path, home=tmp_path)
    assert r.returncode == 1 and "não é só da Opsteira" in r.stderr
