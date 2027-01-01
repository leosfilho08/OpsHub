"""Kubernetes como destino de publicação (kubectl simulado): manifestos, pipeline, rollback, escala, previews de segurança, terminal e saída do cluster."""
import json

import pytest

from helpers import ADMIN_PW, deploy, new_app
from panel.kube import KubeEngine, mem_k8s, cpu_request
from panel.service import PanelError


@pytest.fixture
def cluster(panel, admin):
    return panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-opsteira", "namespace": "opsteira", "load_mode": "none", "ingress_class": "nginx"})


def kube(panel):
    return panel.engine.shared["kubectl"]


def test_add_cluster_validation_and_listing(panel, admin):
    for bad in ({"name": "x"}, {"name": "ok-name", "context": "con texto"}, {"name": "ok-name", "context": "c", "namespace": "Bad_NS"},
                {"name": "ok-name", "context": "c", "registry": "https://x"}, {"name": "ok-name", "context": "c", "load_mode": "registry"}, {"name": "ok-name", "context": "c", "load_mode": "rm -rf"}):
        with pytest.raises(PanelError):
            panel.add_cluster(admin, bad)
    sid = panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-opsteira", "load_mode": "none"})
    row = next(s for s in panel.servers() if s["id"] == sid)
    assert row["kind"] == "kubernetes" and row["status"] == "online" and row["kube_namespace"] == "opsteira"
    with pytest.raises(PanelError):
        panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-opsteira"})
    panel.create_user(admin, "dev9", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev9", "Senha-Dev-12345")[0])
    with pytest.raises(PanelError) as e:
        panel.add_cluster(dev, {"name": "outro-k8s", "context": "c"})
    assert e.value.status == 403


def test_cluster_offline_when_no_permission(panel, admin):
    kube_ = panel.engine.shared.setdefault("kubectl", __import__("panel.simulated", fromlist=["FakeKubectl"]).FakeKubectl(panel.engine))
    kube_.can_i = False
    sid = panel.add_cluster(admin, {"name": "sem-acesso", "context": "ctx", "load_mode": "none"})
    assert next(s for s in panel.servers() if s["id"] == sid)["status"] == "offline"


def test_manifests_are_hardened_and_secrets_stay_in_secret():
    srv = {"name": "c", "kube_context": "ctx", "kube_namespace": "ns", "kube_registry": "reg.exemplo.com/time", "kube_ingress_class": "nginx", "kube_issuer": "letsencrypt"}
    e = KubeEngine(srv)
    m = e.manifests("tb-loja", "tb/loja:7-abc1234", {"DB_PASSWORD": "senha-super-secreta", "PORT": "3000"}, 3000, {"opsteira.app": "loja"}, "512m", "0.5", [("tb-vol-loja-data", "/data")], None,
                    {"replicas": 3, "health_path": "/health", "domain": "loja.exemplo.com.br"})
    by = {(i["kind"], i["metadata"]["name"]): i for i in m["items"]}
    dep = by[("Deployment", "tb-loja")]
    txt = json.dumps(dep)
    assert "senha-super-secreta" not in txt and dep["spec"]["template"]["spec"]["containers"][0]["envFrom"] == [{"secretRef": {"name": "tb-loja-env"}}]
    assert by[("Secret", "tb-loja-env")]["stringData"]["DB_PASSWORD"] == "senha-super-secreta"
    c = dep["spec"]["template"]["spec"]["containers"][0]
    assert c["image"] == "reg.exemplo.com/time/tb/loja:7-abc1234" and c["securityContext"]["allowPrivilegeEscalation"] is False and c["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert c["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"} and dep["spec"]["template"]["spec"]["automountServiceAccountToken"] is False
    assert c["resources"]["limits"] == {"cpu": "500m", "memory": "512Mi"} and c["resources"]["requests"]["memory"] == "512Mi"
    assert c["readinessProbe"]["httpGet"]["path"] == "/health" and c["livenessProbe"]["initialDelaySeconds"] == 30
    assert dep["spec"]["replicas"] == 3 and dep["spec"]["strategy"]["rollingUpdate"] == {"maxUnavailable": 0, "maxSurge": 1}
    assert ("PodDisruptionBudget", "tb-loja") in by and by[("Service", "tb-loja")]["spec"]["ports"][0]["port"] == 3000
    ing = by[("Ingress", "tb-loja")]
    assert ing["spec"]["rules"][0]["host"] == "loja.exemplo.com.br" and ing["spec"]["tls"][0]["secretName"] == "tb-loja-tls" and ing["metadata"]["annotations"]["cert-manager.io/cluster-issuer"] == "letsencrypt"
    assert any(i["kind"] == "PersistentVolumeClaim" for i in m["items"])
    # o hash do ambiente muda quando uma variável muda (isso dispara o rollout)
    h1 = dep["spec"]["template"]["metadata"]["annotations"]["opsteira/env-hash"]
    m2 = e.manifests("tb-loja", "tb/loja:7-abc1234", {"DB_PASSWORD": "outra", "PORT": "3000"}, 3000, {}, "512m", "0.5", [], None, {"replicas": 1})
    assert next(i for i in m2["items"] if i["kind"] == "Deployment")["spec"]["template"]["metadata"]["annotations"]["opsteira/env-hash"] != h1
    assert not any(i["kind"] in ("PodDisruptionBudget", "Ingress") for i in m2["items"])


def test_worker_manifest_has_no_service_or_probes():
    e = KubeEngine({"name": "c", "kube_context": "ctx", "kube_namespace": "ns"})
    m = e.manifests("tb-fila", "tb/fila:1-a", {"A": "1"}, 0, {}, "256m", "1", [], "node worker.js --fast", {"replicas": 2})
    kinds = [i["kind"] for i in m["items"]]
    assert "Service" not in kinds and "Ingress" not in kinds
    c = next(i for i in m["items"] if i["kind"] == "Deployment")["spec"]["template"]["spec"]["containers"][0]
    assert "readinessProbe" not in c and c["args"] == ["node", "worker.js", "--fast"]


def test_units():
    assert mem_k8s("512m") == "512Mi" and mem_k8s("2g") == "2Gi" and mem_k8s("lixo") == "512Mi"
    assert cpu_request("1") == ("250m", "1") and cpu_request("0.5") == ("125m", "500m")


def test_full_deploy_to_cluster_scale_env_and_secret_never_in_cmdline(panel, admin, repo, cluster):
    aid = new_app(panel, admin, repo, server_ids=[cluster], replicas=3, domain="loja.exemplo.com.br", strategy="canary")
    panel.set_env(admin, aid, [{"key": "API_KEY", "value": "valor-ultra-secreto", "secret": True}])
    d = deploy(panel, aid)
    assert d["status"] == "success", [(s["name"], s["status"]) for s in d["stages"]]
    assert "canary" not in [s["name"] for s in d["stages"]]                      # em cluster vale a atualização progressiva nativa
    k = kube(panel)
    assert k.deploys["tb-demo-app"]["replicas"] == 3 and k.secrets["tb-demo-app-env"]["API_KEY"] == "valor-ultra-secreto"
    assert "tb-demo-app" in k.ingresses and "tb-demo-app" in k.services and "tb-demo-app" in k.pdbs
    assert "valor-ultra-secreto" not in str(k.calls)                              # segredos só trafegam pela entrada padrão
    assert not any(c.get("name") == "tb-demo-app" for c in panel.engine.list_containers())   # nada rodou no Docker local
    assert not any("tb-demo-app" in u for e in panel.proxy_entries() for u in e["upstreams"]) and panel.proxy_entries() == []
    # mudar variável + reiniciar muda o hash do ambiente
    h0 = k.deploys["tb-demo-app"]["env_hash"]
    panel.set_env(admin, aid, [{"key": "API_KEY", "value": "novo-valor", "secret": True}])
    panel.restart_app(admin, aid)
    assert k.deploys["tb-demo-app"]["env_hash"] != h0 and k.secrets["tb-demo-app-env"]["API_KEY"] == "novo-valor"
    # escala
    did = panel.start_scale(admin, aid, replicas=5)
    assert panel.wait_idle(30)
    assert panel.deployment_view(did)["status"] == "success" and k.deploys["tb-demo-app"]["replicas"] == 5
    # monitoramento usa o proxy do API server
    panel.sample_once()
    s = panel.db.one("SELECT healthy, up, total FROM samples WHERE app_id=? ORDER BY ts DESC", (aid,))
    assert s["healthy"] == 1 and s["up"] == 1 and s["total"] == 1
    assert any(c[0][:2] == ["get", "--raw"] for c in k.calls)


def test_rollback_reapplies_previous_image_in_cluster(panel, admin, repo, cluster):
    aid = new_app(panel, admin, repo, server_ids=[cluster])
    d1 = deploy(panel, aid)
    k = kube(panel)
    img1 = k.deploys["tb-demo-app"]["image"]
    repo.commit("v2")
    d2 = deploy(panel, aid)
    assert d2["status"] == "success" and k.deploys["tb-demo-app"]["image"] != img1
    did = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    rb = panel.deployment_view(did)
    assert rb["status"] == "success" and rb["rollback_of"] == d1["id"] and k.deploys["tb-demo-app"]["image"] == img1


def test_candidate_gate_blocks_broken_image_before_touching_cluster(panel, admin, repo, cluster, engine):
    aid = new_app(panel, admin, repo, server_ids=[cluster])
    orig = engine.build
    def broken_build(image, *a, **kw):
        r = orig(image, *a, **kw)
        engine.images[image]["broken"] = True
        return r
    engine.build = broken_build
    d = deploy(panel, aid)
    assert d["status"] == "failed" and next(s for s in d["stages"] if s["name"] == "candidate")["status"] == "failed"
    assert "tb-demo-app" not in kube(panel).deploys                                # o cluster nem foi tocado


def test_unready_rollout_fails_the_deploy_and_previous_stays(panel, admin, repo, cluster):
    aid = new_app(panel, admin, repo, server_ids=[cluster])
    assert deploy(panel, aid)["status"] == "success"
    k = kube(panel)
    img1 = k.deploys["tb-demo-app"]["image"]
    k.fail_rollout = True                                                          # o cluster rejeita a nova versão (ex.: ImagePullBackOff)
    repo.commit("v2")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and next(s for s in d["stages"] if s["name"] == "deploy")["status"] == "failed"
    assert "mantém as réplicas da versão anterior" in json.dumps(d, default=str, ensure_ascii=False)
    assert panel.db.one("SELECT image FROM deployments WHERE id=(SELECT current_deployment_id FROM apps WHERE id=?)", (aid,))["image"] == img1


def test_cluster_cannot_be_mixed_with_other_servers(panel, admin, repo, cluster):
    other = panel.add_server(admin, "srv-docker", "10.0.0.5", "deploy")
    with pytest.raises(PanelError) as e:
        new_app(panel, admin, repo, server_ids=[cluster, other])
    assert "cluster" in str(e.value)


def test_moving_between_local_docker_and_cluster_cleans_up(panel, admin, repo, cluster, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    assert "tb-demo-app" in engine.containers
    panel.update_app(admin, aid, {"server_ids": [cluster]})
    d = deploy(panel, aid)
    assert d["status"] == "success" and "tb-demo-app" not in engine.containers and "tb-demo-app" in kube(panel).deploys
    panel.update_app(admin, aid, {"server_ids": []})
    d = deploy(panel, aid)
    assert d["status"] == "success" and "tb-demo-app" in engine.containers and "tb-demo-app" not in kube(panel).deploys


def test_delete_app_removes_workload_and_terminal_uses_kubectl_exec(panel, admin, repo, cluster):
    aid = new_app(panel, admin, repo, server_ids=[cluster])
    deploy(panel, aid)
    panel.terminal_policy_set(admin, {"enabled": True, "need_2fa": False, "confirm_weaker": True, "password": ADMIN_PW})
    panel.terminal_app_set(admin, aid, True)
    info = panel.terminal_info(admin, aid)
    assert info["containers"][0]["state"] == "running" and info["containers"][0]["where"] == "cluster lab-k8s"
    t = panel.terminal_ticket(admin, aid, {"password": ADMIN_PW}, "127.0.0.1")
    sess = panel.terminal_session(t["ticket"], "127.0.0.1")
    argv, _ = panel.engine.for_server(sess.server).terminal_command(sess.container)
    assert argv[:2] == ["kubectl", "--context"] and "exec" in argv and "deployment/tb-demo-app" in argv and "-it" in argv
    panel._tsessions.pop(sess.id)
    panel.delete_app(admin, aid)
    assert "tb-demo-app" not in kube(panel).deploys and "tb-demo-app-env" not in kube(panel).secrets


def test_release_command_runs_as_job_in_cluster(panel, admin, repo, cluster):
    aid = new_app(panel, admin, repo, server_ids=[cluster], release_command="node migrate.js")
    panel.set_env(admin, aid, [{"key": "TOKEN", "value": "tok-123456", "secret": True}])
    d = deploy(panel, aid)
    assert d["status"] == "success"
    assert any(s["name"] == "release" and s["status"] == "success" for s in d["stages"])
    assert "tok-123456" not in str(kube(panel).calls)


def test_private_registry_login_reaches_the_cluster_only_inside_a_secret(panel, admin, repo):
    """Sem o login, o cluster não consegue baixar a imagem que o próprio painel enviou."""
    panel.registry_add(admin, {"name": "time", "host": "reg.exemplo.com", "username": "robo", "password": "token-do-registry"})
    sid = panel.add_cluster(admin, {"name": "lab-k8s", "context": "kind-opsteira", "namespace": "opsteira", "load_mode": "registry", "registry": "reg.exemplo.com/time"})
    aid = new_app(panel, admin, repo, server_ids=[sid])
    assert deploy(panel, aid)["status"] == "success"
    k = kube(panel)
    assert json.loads(k.secrets["opsteira-registry"][".dockerconfigjson"])["auths"]["reg.exemplo.com"] == {"username": "robo", "password": "token-do-registry"}
    assert not any("token-do-registry" in " ".join(args) for args, _ in k.calls)
    assert k.deploys["tb-demo-app"]["manifest"]["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "opsteira-registry"}]
