"""Parar e ligar, variáveis à espera e imagem base nova, com Docker de verdade: uma aplicação comum e uma em Compose."""
import pytest

from conftest import docker, in_box, page
from helpers import new_app
from test_publish import COMPOSE, box_of, get, log_of, port_of, publish, wait_for

SITE = ('FROM {base}\nCOPY www /www\nHEALTHCHECK --interval=1s CMD true\nUSER nobody\n'
        'CMD ["sh", "-c", "trap \'exit 0\' TERM; httpd -f -p 3000 -h /www & wait"]\n')
KINDS = pytest.mark.parametrize("kind", ["dockerfile", "compose"])


def live(panel, admin, repo, tag, kind):
    if kind == "compose":
        repo.commit("compose", **{"docker-compose.yml": COMPOSE})
    aid = new_app(panel, admin, repo, name=f"viva-{tag}", trivy=False, **({"kind": kind} if kind == "compose" else {}))
    dep = publish(panel, aid)
    assert dep["status"] == "success", log_of(dep)
    return aid


def running(tag):
    return docker("ps", "--format", "{{.Names}}", "--filter", f"name=viva-{tag}").split()


@KINDS
def test_stop_and_start_with_the_variables_saved_meanwhile(panel, admin, repo, tag, kind):
    aid = live(panel, admin, repo, tag, kind)
    panel.set_env(admin, aid, [{"key": "SAUDACAO", "value": "oi"}])
    assert panel.env_waiting(panel.get_app(aid)) == ["SAUDACAO"]
    panel.restart_app(admin, aid)
    assert panel.wait_idle(60) and panel.env_waiting(panel.get_app(aid)) == []
    assert wait_for(lambda: get(port_of(panel, aid))) == "v1" and in_box(box_of(panel, aid), 'printf %s "$SAUDACAO"') == "oi"

    up = running(tag)
    panel.stop_app(admin, aid)
    assert up and not running(tag)
    with pytest.raises(OSError):
        get(port_of(panel, aid))
    panel.set_env(admin, aid, [{"key": "SAUDACAO", "value": "de volta"}])
    panel.start_app(admin, aid)
    assert panel.wait_idle(60) and not panel.get_app(aid)["stopped_at"]
    assert wait_for(lambda: get(port_of(panel, aid))) == "v1" and in_box(box_of(panel, aid), 'printf %s "$SAUDACAO"') == "de volta"
    assert len(running(tag)) == len(up) and panel.env_waiting(panel.get_app(aid)) == []


@KINDS
def test_base_update_rebuilds_on_the_new_base(panel, admin, repo, tag, kind, shelf):
    ref = shelf("FROM busybox:1.36\nRUN echo antiga > /base\n")
    repo.commit("base", Dockerfile=SITE.format(base=ref))
    aid = live(panel, admin, repo, tag, kind)
    docker("tag", ref, f"{ref}-local")
    shelf("FROM busybox:1.36\nRUN echo nova > /base\n")
    docker("tag", f"{ref}-local", ref)                  # quem publica a base usa este mesmo Docker: a cópia que o painel já tinha volta para o lugar
    page(repo, "v2")
    assert publish(panel, aid)["status"] == "success" and in_box(box_of(panel, aid), "cat /base") == "antiga"      # publicar não troca a base por conta própria

    panel.base_update(admin, aid)
    assert panel.wait_idle(120) and in_box(box_of(panel, aid), "cat /base") == "nova", log_of(panel.deployment_view(panel.get_app(aid)["current_deployment_id"]))
    assert wait_for(lambda: get(port_of(panel, aid))) == "v2" and not panel.get_app(aid)["fresh_base"]
