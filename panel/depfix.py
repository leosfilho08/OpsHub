"""Pull request com as dependências vulneráveis atualizadas.

Lê os mesmos arquivos de trava da análise de segurança, pergunta à base OSV e sobe só o necessário, sem trocar a versão principal (a que costuma
quebrar o código): o que pede isso vai listado no pull request. requirements.txt é editado aqui; npm, Go e Cargo refazem o arquivo de trava com a
própria ferramenta, num container isolado e sem rodar scripts dos pacotes. As outras tecnologias só entram na lista."""
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from . import devsecops as ds, gitops
from .area import Area
from .codechange import ChangeError, tree_of
from .errors import PanelError
from .secops import OsvCache
from .words import count

EVERY = 7 * 86400
LOCKS = {"package-lock.json": "npm", "go.mod": "go", "Cargo.lock": "cargo"}
IMAGES = {"npm": "node:22-alpine", "go": "golang:1.23-alpine", "cargo": "rust:1-slim-bookworm"}
OUTPUTS = {"npm": ("package.json", "package-lock.json"), "go": ("go.mod", "go.sum"), "cargo": ("Cargo.toml", "Cargo.lock")}
SAFE_NAME = re.compile(r"^[@A-Za-z0-9][A-Za-z0-9@._/~-]*$")
SAFE_VERSION = re.compile(r"^v?\d[0-9A-Za-z.+-]*$")
MAX_BYTES = 5_000_000


def version_key(v) -> tuple[Any, ...]:
    """1.10.2 > 1.9; uma prévia (1.2.0-rc1) fica antes da versão pronta."""
    core, _, pre = re.sub(r"^v", "", str(v)).partition("-")
    nums = [int(x) for x in re.findall(r"\d+", core)[:4]]
    return (*nums, *[0] * (4 - len(nums)), 0 if pre or re.search(r"\d(?:a|b|rc|\.dev)\d", core) else 1)


def next_safe(current, fixes_by_vuln) -> tuple[Any, bool]:
    """(versão que corrige tudo sem mudar a principal, resolve todas?). `fixes_by_vuln`: para cada falha, as versões que a corrigem."""
    cur, wanted, whole = version_key(current), None, True
    for fixes in fixes_by_vuln:
        ok = sorted((f for f in fixes if version_key(f)[-1] and version_key(f) > cur and version_key(f)[0] == cur[0]), key=version_key)
        if not ok:
            whole = False
        elif wanted is None or version_key(ok[0]) > version_key(wanted):
            wanted = ok[0]
    return wanted, whole


def plan(findings) -> list[Any]:
    """[{eco?, name, src, before, after, ids, whole}] a partir dos achados da base OSV, um por pacote e arquivo."""
    groups = {}
    for f in findings:
        name, _, version = f["subject"].rpartition("@")
        g = groups.setdefault((f["loc"], name, version), {"fixes": [], "ids": []})
        g["fixes"].append(f.get("fixed") or [])
        g["ids"].append(f["rule"])
    out = []
    for (src, name, version), g in sorted(groups.items()):
        after, whole = next_safe(version, g["fixes"])
        out.append({"src": src, "name": name, "before": version, "after": after, "whole": whole, "ids": sorted(set(g["ids"])), "major": not after and any(g["fixes"])})
    return out


def edit_requirements(text, items) -> str:
    """O requirements.txt com as versões novas. Marcadores, extras e comentários ficam como estavam."""
    want = {re.sub(r"[-_.]+", "-", i["name"]).lower(): i for i in items if i["after"]}

    def swap(m):
        i = want.get(re.sub(r"[-_.]+", "-", m[2]).lower())
        return f"{m[1]}{m[2]}{m[3]}{i['after']}" if i and m[4] == i["before"] else m[0]
    return re.sub(r"(?m)^([ \t]*)([A-Za-z0-9][A-Za-z0-9._-]*)((?:\[[^\]]*\])?[ \t]*==[ \t]*)([A-Za-z0-9._+!-]+)", swap, text)


def tool_command(tool, items) -> str:
    """Comando que refaz os arquivos de trava. Nome e versão vêm da base pública e do repositório: só passa o que tem forma de nome e de versão."""
    good = [i for i in items if i["after"] and SAFE_NAME.match(i["name"]) and SAFE_VERSION.match(i["after"]) and SAFE_VERSION.match(i["before"])]
    if tool == "npm":
        # sem --force o npm nunca passa da versão que o package.json aceita; ele termina com 1 quando sobra alguma falha
        run = "npm audit fix --package-lock-only --ignore-scripts --no-fund || true"
    elif tool == "go":
        run = "go get " + " ".join(f"{i['name']}@v{i['after'].lstrip('v')}" for i in good) + " && go mod tidy"
    else:
        run = " && ".join(f"cargo update -p {i['name']}@{i['before']} --precise {i['after']}" for i in good)
    if not good:
        return ""
    # a pasta de relatórios é a única saída de um container isolado, e só entrega arquivos .xml
    return run + "; " + "; ".join(f'[ ! -f {f} ] || cp {f} "$REPORT_DIR/{f}.xml"' for f in OUTPUTS[tool])


class DepFixMixin(Area):
    def deps_auto(self, actor, app_id, on) -> dict[str, Any]:
        """Liga a conferência semanal desta aplicação. Cada vez que houver o que corrigir, sai um pull request; ninguém junta sozinho."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        if on:
            self.p.git._change_client(a, actor["role"] == "admin")
        self.db.x("UPDATE apps SET deps_auto=? WHERE id=?", (int(bool(on)), app_id))
        self.db.audit(actor["username"], "dependencias.automatico", a["name"], "ligado" if on else "desligado")
        return {"auto": bool(on)}

    def deps_start(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a, admin = self.p.apps.get_app(app_id), actor["role"] == "admin"
        if a["preview_of"]:
            raise PanelError("peça na aplicação original: esta é uma cópia dela", 409)
        self.p.git._change_client(a, admin)
        return {"id": self.p.git._change_start(a, "deps", actor["username"], lambda cid: self._deps_work(a, cid, admin))}

    def deps_tick(self) -> None:
        """Uma aplicação por vez, no máximo uma vez por semana cada: o trabalho usa rede e processador."""
        for a in self.db.q("SELECT * FROM apps WHERE deps_auto=1 AND preview_of IS NULL ORDER BY id"):
            last = self.db.one("SELECT MAX(created_at) t FROM code_changes WHERE app_id=? AND kind='deps'", (a["id"],))["t"] or 0
            if time.time() - last < EVERY:
                continue
            try:
                self.p.git._change_start(a, "deps", "sistema", lambda cid, a=a: self._deps_work(a, cid, False))
            except PanelError:
                pass
            return

    def _deps_work(self, a, cid, admin) -> dict[str, Any]:
        client, owner, repo = self.p.git._change_client(a, admin)
        dest = self.cfg.repos_dir / a["slug"]
        sha = gitops.ensure_commit(self.p.git.repo_of(a), self.p.git.clone_token(a) or client.token, a["branch"], dest, gitops.remote_head(self.p.git.repo_of(a), self.p.git.clone_token(a) or client.token, a["branch"]))
        with tree_of(dest, sha) as root:
            folder = (root / a["context_dir"]).resolve()
            if not folder.is_relative_to(root) or not folder.is_dir():
                raise ChangeError(f"a pasta {a['context_dir']} não existe mais no repositório")
            found, warn = ds.osv_lookup(ds.scan_dependencies(folder)[0], self.p.security._osv_transport, OsvCache(self.db))
            if warn:
                raise ChangeError("a base pública de vulnerabilidades (OSV) não respondeu; tente de novo mais tarde")
            items = plan(found)
            if not items:
                return {"status": "nothing", "detail": {"note": "Nenhuma dependência com falha conhecida."}}
            files = self._deps_files(a, cid, root, folder, sha, dest, items)
            changed = [i for i in items if i.get("done")]
            left = [i for i in items if not i.get("done") or not i["whole"]]
        detail = {"changed": [self._dep_line(i) for i in changed], "left": [self._dep_line(i) for i in left]}
        if not files:
            return {"status": "nothing", "detail": {**detail, "note": "Há falhas conhecidas, mas nenhuma se resolve só com uma atualização pequena. Veja a lista."}}
        title = f"Atualizar {count(len(changed), 'dependência', 'dependências')} com falha de segurança"
        done = self.p.git._propose(a, client, owner, repo, f"opsteira/dependencias-{a['slug']}", files, title, self._deps_body(changed, left))
        self.p.notifier.send("check.attention", f"{a['name']}: pull request com dependências atualizadas", f"{title}. Confira e junte: {done['url']}", app_id=a["id"], link=f"#/apps/{a['id']}/tests")
        return {**done, "detail": detail}

    @staticmethod
    def _dep_line(i) -> dict[str, Any]:
        return {"name": i["name"], "before": i["before"], "after": i.get("done") or "", "file": i["src"], "ids": i["ids"][:6], "major": i["major"]}

    def _deps_files(self, a, cid, root, folder, sha, dest, items) -> dict[Any, Any]:
        """{caminho no repositório: texto novo}. Marca em cada item a versão que entrou (`done`)."""
        out, by_file = {}, {}
        for i in items:
            by_file.setdefault(i["src"], []).append(i)
        for src, mine in by_file.items():
            path = folder / src
            rel = path.relative_to(root).as_posix()
            if re.match(r"^requirements[A-Za-z0-9._-]*\.txt$", path.name):
                old = path.read_text(errors="strict")
                new = edit_requirements(old, mine)
                if new != old:
                    out[rel] = new
                    for i in mine:
                        i["done"] = i["after"]
            elif path.name in LOCKS:
                out.update(self._deps_tool(a, cid, sha, dest, path.parent.relative_to(root), LOCKS[path.name], mine, root))
        return out

    def _deps_tool(self, a, cid, sha, dest, where, tool, items, root) -> dict[Any, Any]:
        command = tool_command(tool, items)
        if not command:
            return {}
        tar = gitops.pack(dest, sha, "src")
        try:
            rc, log, files = self.engine.run_isolated(f"tb-deps-{cid}-{tool}-{abs(hash(where.as_posix())) % 9999}", IMAGES[tool], command, {}, (tar,), workdir="/src" if str(where) == "." else f"/src/{where.as_posix()}", timeout=600)
        finally:
            tar.close()
        lock = OUTPUTS[tool][1] if tool != "go" else "go.mod"
        fresh = files.get(f"{lock}.xml", b"")
        if rc != 0 and not fresh:
            raise ChangeError(f"a ferramenta de dependências não terminou: {(log.strip().splitlines() or ['sem resposta'])[-1][:200]}")
        out = {}
        for name in OUTPUTS[tool]:
            data, old = files.get(f"{name}.xml"), root / where / name
            if data and len(data) < MAX_BYTES and old.is_file() and data != old.read_bytes():
                out[(where / name).as_posix()] = data.decode("utf-8")
        if out:
            self._mark_done(tool, lock, out.get((where / lock).as_posix(), ""), items)
        return out if any(i.get("done") for i in items) else {}

    @staticmethod
    def _mark_done(tool, lock, text, items) -> None:
        """O que a ferramenta conseguiu de verdade, lido do arquivo novo: ela pode ter escolhido outra versão, ou deixado algum para trás."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / lock).write_text(text)
            now = {}
            for c in ds.scan_dependencies(Path(tmp))[0]:
                now.setdefault(c["name"], set()).add(c["version"])
        for i in items:
            have = now.get(i["name"], set())
            if i["before"] not in have:
                i["done"] = max(have, key=version_key) if have else "removida"

    @staticmethod
    def _deps_body(changed, left) -> str:
        rows = [f"| `{i['name']}` | {i['before']} | {i['done']} | {', '.join(i['ids'][:4])} |" for i in changed]
        out = ["A Opsteira encontrou dependências com falha de segurança conhecida (base OSV) e atualizou o que dá para subir sem trocar a versão principal.", "",
               "| Pacote | Antes | Depois | Falhas |", "| --- | --- | --- | --- |", *rows]
        if left:
            out += ["", "**Ficaram de fora** (pedem uma versão principal nova, ou ainda não têm correção):", "",
                    *[f"- `{i['name']}` {i['before']}: {', '.join(i['ids'][:4])}" for i in left[:40]]]
        return "\n".join([*out, "", "Confira os testes antes de juntar. Nada é publicado enquanto este pull request estiver aberto."])
