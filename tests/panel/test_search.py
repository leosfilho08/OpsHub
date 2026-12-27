"""Busca rápida: cada pessoa só recebe o que já pode abrir, nenhum valor de variável sai, e todo atalho aponta para um lugar que existe."""
import json
import re
from pathlib import Path

import pytest

from helpers import new_app
from test_clientaccess import http, req, token, two  # noqa: F401  (fixtures)

JS = Path(__file__).resolve().parents[2] / "ui" / "src"


def names(rows, key="name"):
    return [r[key] for r in rows]


def test_admin_gets_names_but_no_values(panel, admin, repo):
    value = "valor-" * 3
    aid = new_app(panel, admin, repo, git_token="ghp_" + value)
    panel.set_env(admin, aid, [{"key": "JWT_SECRET", "value": value, "secret": True}, {"key": "NIVEL", "value": value, "secret": False}])
    gid = panel.create_env_group(admin, "smtp", "e-mail")
    panel.set_group_vars(admin, gid, [{"key": "SMTP_PASS", "value": value, "secret": True}], [])
    r = panel.search_index(admin)
    assert names(r["apps"]) == ["demo-app"] and r["apps"][0]["env"] == ["JWT_SECRET", "NIVEL"] and r["apps"][0]["published"] is False
    assert r["groups"][0]["env"] == ["SMTP_PASS"] and "admin" in names(r["users"], "username")
    text = json.dumps(r, default=str)
    assert not any(x in text for x in ("valor-", "ghp_", "enc:", "pass_hash", "webhook_secret"))


@pytest.mark.parametrize("role,hidden", [("viewer", {"clients", "infra", "users", "vaults", "services"}), ("dev", {"users", "vaults", "services"})])
def test_each_role_gets_only_its_lists(panel, admin, role, hidden):
    panel.create_user(admin, "pessoa", "Pessoa-Teste-123", role)
    r = panel.search_index(panel.auth(panel.login("pessoa", "Pessoa-Teste-123")[0]))
    assert not hidden & set(r) and {"apps", "databases", "servers"} <= set(r)


def test_organization_only_sees_its_own_apps(panel, admin, two, http):  # noqa: F811
    panel.create_database(admin, "banco-da-casa", "postgres")
    panel.set_env(admin, two["beta"]["app"], [{"key": "CHAVE_BETA", "value": "x"}])
    tok = token(panel, "dev-alfa")
    st, r = req(http, "GET", "/api/search", tok=tok)
    assert st == 200 and set(r) == {"apps", "deployments"}
    assert names(r["apps"]) == ["site-alfa"] and set(names(r["deployments"], "app_id")) == {two["alfa"]["app"]} and "CHAVE_BETA" not in json.dumps(r)
    for path in ("containers", "catalog"):
        assert req(http, "GET", "/api/search/" + path, tok=tok)[0] == 403


def test_containers_and_catalog(panel, admin):
    did = panel.create_database(admin, "cache", "redis")
    box = next(d for d in panel.databases(admin) if d["id"] == did)
    assert any(c["owner"] == "cache" for c in panel.search_containers()), box
    assert {"id", "title", "category", "source"} <= set(panel.search_catalog()[0])


def test_every_shortcut_points_to_a_real_place():
    text = (JS / "views/search.ts").read_text(encoding="utf-8")
    block = text[text.index("const SPOTS"):text.index("const APP_TABS")]
    spots = re.findall(r"'(#/[^']+)',\s*'([^']+)',\s*'[^']*',\s*'[^']*',\s*(?:\(\) => .+?|\w+),?\s*(?:'([^']+)',?\s*)?\]", block)
    assert len(spots) == block.count("'#/") > 35
    menu = set(re.findall(r"\['(#/[a-z]*)'", (JS / "core/layout.ts").read_text(encoding="utf-8")))
    files = {"backups": "views/backups.ts", "settings": "views/settings.ts", "devsecops": "views/devsecops.ts", "catalog": "views/catalog.ts", "monitoring": "views/monitoring.ts", "pipeline": "views/pipeline.ts", "ansible": "views/ansible/common.ts", "network": "views/network.ts", "integrations": "views/integrations.ts", "access": "views/access.ts"}
    views = "\n".join(p.read_text(encoding="utf-8") for p in (JS / "views").rglob("*.ts") if p.name != "search.ts")
    for address, name, title in spots:
        root, _, tab = address[2:].partition("/")
        assert "#/" + root in menu, name
        if tab:
            source = (JS / files[root]).read_text(encoding="utf-8")
            assert f"['{tab}', '" in source or f"'{address}'" in source or f"  {tab}: ['" in source or re.search(rf"block\(\s*'{tab}'", views), name
        if title:
            assert f"'{title}'" in views, title
    detail = (JS / "views/app/sections.ts").read_text(encoding="utf-8")
    for tab in re.findall(r"^  \['([a-z]+)', '", text[text.index("const APP_TABS"):text.index("const CONTAINER")], re.M):
        assert f"['{tab}', '" in detail or f"'{tab}'" in detail, tab
