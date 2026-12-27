"""Análise shift-left: segredos (código e histórico), SAST, SCA, SBOM, política e exceções. Tudo sobre repositórios sintéticos, sem rede."""
import json
import subprocess
import time

import pytest

from helpers import git
from panel import devsecops as ds
from panel import security


def mk(tmp_path, files):
    for n, c in files.items():
        p = tmp_path / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(c)
    return tmp_path


# ------------------------------------------------------------------ SAST
def test_sast_finds_common_flaws_and_skips_tests_and_vendor(tmp_path):
    mk(tmp_path, {"app.py": "import os, subprocess, yaml, hashlib\nx = eval(user)\nsubprocess.run(cmd, shell=True)\nyaml.load(s)\nrequests.get(u, verify=False)\nhashlib.md5(b)\ncur.execute(f\"SELECT * FROM t WHERE id={i}\")\n",
                  "web.js": "el.innerHTML = x;\nfoo = eval(y)\nconst t = Math.random() + 'token'\n",
                  "tests/test_a.py": "eval('1')\n", "node_modules/x/i.js": "eval(1)\n", "ok.py": "yaml.load(s, Loader=yaml.SafeLoader)\n# eval(x) em comentário\n"})
    fs, ign = ds.scan_sast(tmp_path)
    rules = {f["rule"] for f in fs}
    assert {"PY-EVAL", "PY-SHELL", "PY-YAML", "PY-TLS", "PY-HASH", "PY-SQL", "JS-XSS", "JS-EVAL", "JS-RANDOM"} <= rules
    assert not any(f["subject"].startswith(("tests/", "node_modules/", "ok.py")) for f in fs)
    assert all(f["fp"].startswith("sast:") and f["loc"].count(":") == 1 for f in fs)


def test_sast_inline_ignore_is_counted_and_can_be_forbidden(tmp_path):
    mk(tmp_path, {"a.py": "x = eval(y)  # nosec\n"})
    fs, ign = ds.scan_sast(tmp_path, allow_inline_ignore=True)
    assert fs == [] and ign == 1
    fs, ign = ds.scan_sast(tmp_path, allow_inline_ignore=False)
    assert len(fs) == 1 and ign == 0


# ------------------------------------------------------------------ segredos
def test_secrets_tree_new_patterns_and_placeholders(tmp_path):
    mk(tmp_path, {"a.js": "const g = 'AIzaSyA1234567890abcdefghijklmnopqrstuv';\n", "b.env": "DATABASE_URL=postgres://app:S3nh4Forte@db:5432/x\n",
                  ".env.example": "DATABASE_URL=postgres://app:changeme@db/x\nTOKEN=ghp_" + "a" * 36 + "\n", "README.md": "AKIAABCDEFGHIJKLMNOP",
                  "c.py": 'password = "changeme-example"\n'})
    found = security.scan_secrets(tmp_path)
    files = {f["file"]: f["type"] for f in found}
    assert "a.js" in files and "b.env" in files
    assert ".env.example" not in files and "README.md" not in files and "c.py" not in files


def test_secret_history_finds_deleted_secret_without_leaking_it(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "cfg.js").write_text("const k = 'AKIAABCDEFGHIJKLMNOP';\n")
    git(tmp_path, "add", "-A"); git(tmp_path, "commit", "-q", "-m", "oops")
    (tmp_path / "cfg.js").write_text("const k = process.env.K;\n")
    git(tmp_path, "add", "-A"); git(tmp_path, "commit", "-q", "-m", "fix")
    assert security.scan_secrets(tmp_path) == []                         # a árvore atual está limpa…
    hist, note = ds.scan_history(tmp_path, security.SECRET_PATTERNS)
    assert len(hist) == 1 and hist[0]["file"] == "cfg.js" and len(hist[0]["commit"]) == 10   # …mas o histórico não
    assert "AKIA" not in json.dumps(hist)


# ------------------------------------------------------------------ SCA
def test_dependency_parsers(tmp_path):
    mk(tmp_path, {"package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {"": {}, "node_modules/lodash": {"version": "4.17.20"}, "node_modules/@a/b": {"version": "1.0.0", "dev": True}}}),
                  "requirements.txt": "flask==2.0.1\nrequests>=2\n-e .\ngit+https://x/y.git\n", "go.mod": "module x\nrequire (\n\tgithub.com/a/b v1.2.3\n)\nrequire github.com/c/d v0.1.0\n",
                  "poetry.lock": '[[package]]\nname = "Django"\nversion = "3.2.0"\n', "Gemfile.lock": "GEM\n  specs:\n    rails (6.1.0)\n    rack (2.2.3)\n\nPLATFORMS\n  ruby\n",
                  "composer.lock": json.dumps({"packages": [{"name": "laravel/framework", "version": "v8.0.0"}], "packages-dev": []}), "Cargo.lock": '[[package]]\nname = "serde"\nversion = "1.0.100"\n'})
    comps, hyg, notes = ds.scan_dependencies(tmp_path)
    got = {(c["eco"], c["name"].lower(), c["version"]) for c in comps}
    assert {("npm", "lodash", "4.17.20"), ("npm", "@a/b", "1.0.0"), ("PyPI", "flask", "2.0.1"), ("Go", "github.com/a/b", "v1.2.3"), ("Go", "github.com/c/d", "v0.1.0"), ("PyPI", "django", "3.2.0"),
            ("RubyGems", "rails", "6.1.0"), ("Packagist", "laravel/framework", "8.0.0"), ("crates.io", "serde", "1.0.100")} <= got
    assert next(c for c in comps if c["name"] == "@a/b")["dev"] is True
    assert any(h["rule"] == "SCA-UNPINNED" for h in hyg) and any(h["rule"] == "SCA-URLDEP" for h in hyg)
    assert next(c for c in comps if c["name"] == "lodash")["purl"] == "pkg:npm/lodash@4.17.20"


def test_hygiene_no_lockfile(tmp_path):
    mk(tmp_path, {"package.json": json.dumps({"dependencies": {"left-pad": "*", "x": "github:a/b"}})})
    comps, hyg, _ = ds.scan_dependencies(tmp_path)
    assert comps == [] and {h["rule"] for h in hyg} >= {"SCA-NOLOCK", "SCA-URLDEP"}


def _osv_stub(calls):
    def transport(method, url, body=None):
        calls.append((method, url))
        if url.endswith("/querybatch"):
            return {"results": [{"vulns": [{"id": "GHSA-xxxx-1"}]} if q["package"]["name"] == "lodash" else {} for q in body["queries"]]}
        if url.endswith("/vulns/GHSA-xxxx-1"):
            return {"id": "GHSA-xxxx-1", "aliases": ["CVE-2021-23337"], "summary": "Command injection", "database_specific": {"severity": "HIGH"},
                    "affected": [{"package": {"name": "lodash"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "4.17.21"}]}]}]}
        raise AssertionError(url)
    return transport


def test_osv_lookup_maps_severity_fix_and_caches():
    comps = [ds.comp("npm", "lodash", "4.17.20", src="package-lock.json"), ds.comp("npm", "ok", "1.0.0", src="package-lock.json", dev=True)]
    calls, cache = [], {}
    fs, warn = ds.osv_lookup(comps, _osv_stub(calls), cache)
    assert warn == "" and len(fs) == 1
    f = fs[0]
    assert f["rule"] == "CVE-2021-23337" and f["sev"] == "high" and f["fixed"] == ["4.17.21"] and f["fp"] == "sca:CVE-2021-23337:lodash@4.17.20" and "4.17.21" in f["fix"]
    n = len(calls)
    ds.osv_lookup(comps, _osv_stub(calls), cache)
    assert len(calls) == n + 1                      # só o querybatch repete; os detalhes vêm do cache


def test_osv_offline_degrades_to_warning_note():
    def boom(*a, **k):
        raise OSError("sem rede")
    fs, warn = ds.osv_lookup([ds.comp("npm", "a", "1.0.0")], boom)
    assert fs == [] and "indisponível" in warn


def test_cvss_scores():
    assert ds.cvss3_score("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H") == 9.8
    assert ds.severity_of({"severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}]}) == "critical"
    assert ds.severity_of({}) == "unknown"


def test_sbom_is_cyclonedx():
    s = ds.build_sbom([ds.comp("PyPI", "Flask", "2.0.1"), ds.comp("npm", "x", "1", dev=True)], "app", "abc1234")
    assert s["bomFormat"] == "CycloneDX" and s["specVersion"] == "1.5"
    assert s["components"][0]["purl"] == "pkg:pypi/flask@2.0.1" and s["components"][1]["scope"] == "optional"


# ------------------------------------------------------------------ Dockerfile / imagens
@pytest.mark.parametrize("ref,mut,reg", [("python", True, "docker.io"), ("python:latest", True, "docker.io"), ("python:3.12-slim", False, "docker.io"), ("ghcr.io/o/a:main", True, "ghcr.io"),
                                          ("ghcr.io/o/a:1.2.3", False, "ghcr.io"), ("python@sha256:" + "a" * 64, False, "docker.io"), ("localhost:5000/x:1", False, "localhost:5000")])
def test_ref_classification(ref, mut, reg):
    p = ds.parse_ref(ref)
    assert ds.is_mutable(p) is mut and p["registry"] == reg


def test_dockerfile_analysis(tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text("ARG V=3.12\nFROM python:${V} AS build\nFROM node:latest AS web\nFROM scratch\nFROM build\nFROM evil.io/x/y:1.0\nRUN curl https://x | sh\nADD https://x/y.tgz /y\nENV API_TOKEN=abcdef123\nEXPOSE 22\nFROM ${UNSET}\n")
    refs, notes = ds.dockerfile_refs(df)
    assert [r["ref"] for r in refs] == ["python:3.12", "node:latest", "evil.io/x/y:1.0"] and len(notes) == 1
    _, fs = ds.analyze_dockerfile(df, {"registry_allow": ["docker.io/*"]})
    keys = {(f["cat"], f["rule"]) for f in fs}
    assert {("tags", "MUTABLE-TAG"), ("registry", "REGISTRY-DENIED"), ("dockerfile", "CURL-PIPE-SH"), ("dockerfile", "ADD-URL"), ("dockerfile", "SECRET-IN-IMAGE"), ("dockerfile", "EXPOSE-SSH"), ("pin", "NO-DIGEST"), ("dockerfile", "UNRESOLVED-FROM")} <= keys
    assert not any(f["subject"] == "python:3.12" and f["cat"] == "tags" for f in fs)


# ------------------------------------------------------------------ política
def test_presets_and_validation():
    assert ds.PRESETS["standard"]["secrets"] == "block" and ds.PRESETS["strict"]["history"] == "block" and ds.PRESETS["basic"]["sast"] == "off"
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"preset": "paranoico"})
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"overrides": {"sca": "talvez"}})
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"runtime": {"seccomp": "unconfined"}})
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"runtime": {"user": "root"}})
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"runtime": {"tmpfs": ["/../etc"]}})
    with pytest.raises(ds.PolicyError):
        ds.normalize_policy({"overrides": {"inexistente": 1}})


def test_repo_policy_can_only_tighten():
    g = ds.normalize_policy({"preset": "standard"})
    assert ds.resolve_policy(g, None, "strict")["history"] == "block"
    low = ds.resolve_policy(g, None, "basic")
    assert low["preset"] == "standard" and low["sast"] == "warn" and "ignorado" in low["_notes"][0]
    # runtime do repositório só soma
    rt = ds.merge_runtime(ds.normalize_runtime({"read_only": True}), ds.normalize_runtime({"read_only": False, "user": "10001"}))
    assert rt["read_only"] is True and rt["user"] == "10001"


def test_app_policy_inherits_and_overrides():
    g = ds.normalize_policy({"preset": "standard"})
    app = ds.normalize_policy({"preset": "inherit", "overrides": {"sca": "off"}}, for_app=True)
    eff = ds.resolve_policy(g, app)
    assert eff["preset"] == "standard" and eff["sca"] == "off" and eff["secrets"] == "block"


def test_evaluate_modes_thresholds_dev_and_waivers():
    pol = dict(ds.PRESETS["standard"])
    fs = [ds.finding("secrets", "aws", "high", "a.js", "a.js:1", "segredo"), ds.finding("sca", "CVE-1", "high", "x@1", "l", "m"), ds.finding("sca", "CVE-2", "critical", "y@1", "l", "m"),
          ds.finding("sca", "CVE-3", "critical", "z@1", "l", "m", extra={"dev": True}), ds.finding("sast", "PY-EVAL", "high", "a.py", "a.py:1", "m"), ds.finding("tags", "MUTABLE-TAG", "medium", "node:latest", "D:1", "m")]
    blocking, warns, waived = ds.evaluate(fs, pol)
    assert {f["rule"] for f in blocking} == {"aws", "CVE-2"}                 # SCA padrão só bloqueia crítico; dev não bloqueia
    assert {f["rule"] for f in warns} == {"CVE-1", "CVE-3", "PY-EVAL", "MUTABLE-TAG"}
    now = time.time()
    w = [{"id": 1, "app_id": None, "fingerprint": "sca:CVE-2:*", "expires_at": now + 100, "revoked_at": None}]
    blocking, _, waived = ds.evaluate(fs, pol, w)
    assert [f["rule"] for f in blocking] == ["aws"] and len(waived) == 1
    w[0]["expires_at"] = now - 1
    assert len(ds.evaluate(fs, pol, w)[0]) == 2                               # expirou: o bloqueio volta
    w[0].update(expires_at=now + 100, app_id=7)
    assert len(ds.evaluate(fs, pol, w, app_id=8)[0]) == 2 and len(ds.evaluate(fs, pol, w, app_id=7)[0]) == 1
    w[0].update(app_id=None, revoked_at=now)
    assert len(ds.evaluate(fs, pol, w)[0]) == 2
    strict = dict(ds.PRESETS["strict"])
    assert {f["rule"] for f in ds.evaluate(fs, strict)[0]} >= {"aws", "CVE-1", "CVE-2", "PY-EVAL", "MUTABLE-TAG"}


class Out:
    def __init__(self, stdout="", rc=0, stderr=""):
        self.stdout, self.returncode, self.stderr = stdout, rc, stderr


def only(program):
    return lambda c: "/bin/" + c if c == program else None


def gitleaks_runner(current, history=None):
    """Grava o relatório no arquivo pedido, como o programa real (a versão 8.30 não escreve em /dev/stdout)."""
    def run(cmd, **k):
        with open(cmd[cmd.index("--report-path") + 1], "w") as f:
            json.dump(current if "--no-git" in cmd else history or [], f)
        return Out()
    return run


def test_external_tools_optional_and_parsed(tmp_path):
    fs, log = ds.external_scans(tmp_path, which=lambda c: None)
    assert fs == [] and all("não instalado" in l for l in log)
    out = json.dumps({"Results": [{"Target": "package-lock.json", "Vulnerabilities": [{"VulnerabilityID": "CVE-9", "PkgName": "a", "InstalledVersion": "1", "Severity": "CRITICAL", "FixedVersion": "2", "Title": "t"}]}]})
    fs, log = ds.external_scans(tmp_path, which=only("trivy"), runner=lambda *a, **k: Out(out))
    assert fs and fs[0]["sev"] == "critical" and fs[0]["tool"] == "trivy" and "Trivy fs: ok, 1 achado(s)" in log


def test_gitleaks_separa_codigo_de_historico_sem_repetir(tmp_path):
    (tmp_path / ".git").mkdir()
    now = [{"File": str(tmp_path / "cfg.py"), "RuleID": "slack", "StartLine": 1}, {"File": str(tmp_path / ".git/x"), "RuleID": "slack", "StartLine": 1}]
    old = [{"File": "cfg.py", "RuleID": "slack", "StartLine": 1, "Commit": "a" * 40}, {"File": "old.py", "RuleID": "github", "StartLine": 3, "Commit": "b" * 40}]
    fs, log = ds.external_scans(tmp_path, which=only("gitleaks"), runner=gitleaks_runner(now, old))
    assert [(f["cat"], f["loc"]) for f in fs] == [("secrets", "cfg.py:1"), ("history", "old.py:3 (commit bbbbbbbbbb)")]


@pytest.mark.parametrize("program,result", [
    ("trivy", Out(rc=1, stderr="FATAL sem banco")), ("trivy", Out("não é json")),
    ("gitleaks", Out()),                                          # terminou bem, mas não gravou o relatório
    ("semgrep", Out("", 0)), ("semgrep", Out('{"results": [], "errors": [{"message": "regra inválida"}]}', 7))])
def test_ferramenta_que_falhou_nunca_aparece_como_ok(tmp_path, program, result):
    fs, log = ds.external_scans(tmp_path, which=only(program), runner=lambda *a, **k: result)
    line = next(l for l in log if "não instalado" not in l)
    assert fs == [] and line.startswith("⚠") and "NÃO verificou" in line


def test_semgrep_le_achados_e_aceita_regras_locais(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_SEMGREP_CONFIG", "/regras.yml")
    seen = []
    res = {"results": [{"check_id": "tmp.shell", "path": str(tmp_path / "app.py"), "start": {"line": 6}, "extra": {"severity": "ERROR", "message": "m"}}], "errors": []}
    fs, _ = ds.external_scans(tmp_path, which=only("semgrep"), runner=lambda cmd, **k: seen.append(cmd) or Out(json.dumps(res)))
    assert fs[0]["loc"] == "app.py:6" and fs[0]["sev"] == "high" and "/regras.yml" in seen[0]


def test_mesmo_segredo_apontado_por_duas_ferramentas_vira_um_achado():
    mk = lambda cat, rule, loc: ds.finding(cat, rule, "high", "cfg.py", loc, "m")
    known = [mk("secrets", "embutido", "cfg.py:1"), mk("history", "embutido", "cfg.py (commit 0872d87722)")]
    extra = [mk("secrets", "gitleaks", "cfg.py:1"), mk("secrets", "gitleaks", "cfg.py:9"), mk("secrets", "trivy", "cfg.py:9"), mk("history", "gitleaks", "cfg.py:1 (commit 0872d87722)"), mk("sast", "a", "x:1"), mk("sast", "b", "x:1")]
    assert [f["loc"] for f in ds.drop_repeated_secrets(known, extra)] == ["cfg.py:9", "x:1", "x:1"]


def test_example_values_are_not_a_leak_but_a_real_key_is(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    mk(tmp_path, {".env.example": 'DATABASE_URL=postgres://app:trocar-depois@db:5432/app\nAPI_KEY="coloque-aqui-a-sua"\n', "docker-compose.yml": "url: postgres://postgres:postgres@db/app\n",
                  "config/database.sample.yml": 'password: "minhasenhalocal"\n', "real.yml": 'password: "Kq82-xPz9-Lm"\n', "chaves.env.example": "K=ghp_" + "a1B2" * 9 + "\n"})
    git(tmp_path, "add", "-A"); git(tmp_path, "commit", "-q", "-m", "x")
    assert {f["file"] for f in security.scan_secrets(tmp_path)} == {"real.yml", "chaves.env.example"} == {f["file"] for f in ds.scan_history(tmp_path, security.SECRET_PATTERNS)[0]}
