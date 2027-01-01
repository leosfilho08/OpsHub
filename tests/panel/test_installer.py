"""O instalador: quem instala vê o IP da máquina, mesmo por cima de uma instalação antiga, e, quando não dá, o motivo."""
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[2] / "scripts/opsteira.sh").read_text()


def run(name, before, tmp_path):
    body = re.search(rf"(?ms)^{name}\(\) \{{\n.*?^\}}", SCRIPT)[0]
    env = {"PATH": "/usr/bin:/bin", "STATE": str(tmp_path), "ENVF": str(tmp_path / "panel.env"), "PORT": "8090"}
    r = subprocess.run(["bash", "-euo", "pipefail", "-c", f"say() {{ :; }}; bridge_ip() {{ echo 172.17.0.1; }}; rand() {{ echo x; }}\n{before}\n{body}\n{name}"], capture_output=True, text=True, env=env, timeout=20)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("old, new", [(None, "1"), ("PANEL_PORT=8090\n", "1"), ("PANEL_PORT=8090\nPANEL_LAN=0\n", "0")])
def test_installing_opens_the_machine_ip_unless_someone_closed_it(tmp_path, old, new):
    f = tmp_path / "panel.env"
    if old:
        f.write_text(old)
    run("make_env", "", tmp_path)
    assert re.findall(r"(?m)^PANEL_LAN=(.*)$", f.read_text()) == [new] and f.read_text().startswith(old or "PANEL_DATA=")


@pytest.mark.parametrize("url, view, said", [
    ("", "O painel só abre nesta máquina. Para abrir na rede local: python3 -m panel lan on", "opsteira.sh lan on"),
    ("", "O painel só abre nesta máquina: o endereço desta máquina (203.0.113.9) é da internet.", "é da internet"),
    ("https://192.168.0.10:8090", "", "não respondeu"),
    ("ModuleNotFoundError: x", "", "ModuleNotFoundError"),
])
def test_when_it_stays_closed_the_reason_is_said(tmp_path, url, view, said):
    assert said in run("lan_closed", f'panel_cli() {{ if [ "${{2:-}}" = url ]; then echo "{url}"; else echo "{view}"; fi; }}', tmp_path)


# O que o apt do Ubuntu 26.04 em português mostrou na máquina do Léo, sem a chave do Caddy
BROKEN = """Erro:1 https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version InRelease
Atingido:2 http://br.archive.ubuntu.com/ubuntu resolute InRelease
Erro: O repositório 'https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version InRelease' não está assinado."""


@pytest.mark.parametrize("install, ends", [(0, 0), (100, 1)])
def test_a_broken_third_party_repository_is_named_and_does_not_stop_the_install(tmp_path, install, ends):
    (tmp_path / "apt.txt").write_text(BROKEN)
    sudo = tmp_path / "sudo"
    sudo.write_text(f'#!/bin/bash\necho "$*" >> {tmp_path}/calls\ncase "$2" in update) cat {tmp_path}/apt.txt; exit 100 ;; install) exit {install} ;; esac\n')
    sudo.chmod(0o755)
    body = re.search(r"(?ms)^install_deps\(\) \{\n.*?^\}", SCRIPT)[0]
    fakes = 'say() { :; }; die() { echo "$*" >&2; exit 1; }; docker() { :; }; id() { echo docker; }; USER=leo'
    r = subprocess.run(["bash", "-euo", "pipefail", "-c", f"{fakes}\n{body}\ninstall_deps; echo SEGUIU"], capture_output=True, text=True, timeout=20,
                       env={"PATH": f"{tmp_path}:/usr/bin:/bin", "ROOT": str(Path(__file__).resolve().parents[2])})
    assert r.returncode == ends, r.stderr
    assert ("SEGUIU" in r.stdout) == (install == 0)
    named = r.stdout.split("Com problema:")[1]
    assert named.count("https://dl.cloudsmith.io/public/caddy/stable/deb/debian") == 1 and "archive.ubuntu.com" not in named
    assert "apt-get install -y git" in (tmp_path / "calls").read_text()
