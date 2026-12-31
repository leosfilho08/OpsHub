"""Aplicações Docker Compose dentro do painel: versões guardadas, aplicar, reiniciar, logs e limpeza.

Cada deploy guarda uma cópia do repositório em data/compose/<app>/<número>/. Voltar de versão é aplicar a cópia antiga
com as variáveis de hoje, igual às outras aplicações. Nenhum segredo fica gravado nessas pastas."""
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .area import Area
from . import compose, halt

KEEP = 5            # versões guardadas por aplicação
UP_TIMEOUT = 900    # inclui o tempo de uma migração de banco feita por um serviço do compose


def release_id(image) -> int:
    """A imagem tb/<app>:<deploy>-<commit> diz qual cópia do repositório pertence à versão, inclusive depois de um rollback."""
    m = re.search(r":(\d+)-[0-9a-f]*$", image or "")
    return int(m.group(1)) if m else 0


class ComposeAppMixin(Area):
    def check_compose_app(self, a) -> None:
        """Combinações que não fazem sentido para Compose, avisadas ao salvar e não no meio da publicação."""
        if a.get("server_ids"):
            raise self.Error("aplicação Docker Compose roda neste computador; remova os servidores escolhidos")
        if int(a.get("replicas") or 1) > 1:
            raise self.Error("aplicação Docker Compose roda com uma cópia só")
        if a.get("release_command"):
            raise self.Error("com Docker Compose, o comando de release vira um serviço do arquivo (ex.: «migrar», com restart: \"no\")")

    def compose_dir(self, a, rid=None):
        d = self.cfg.data_dir / "compose" / a["slug"]
        return d if rid is None else d / str(rid)

    def compose_env(self, a) -> dict[Any, Any]:
        return self.effective_env(a["id"])

    # ------------------------------------------------------------------ versões guardadas
    def compose_snapshot(self, a, rid, repo):
        """Cópia do repositório (sem .git) que fica parada enquanto esta versão existir."""
        d = self.compose_dir(a, rid)
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        for p in (self.cfg.data_dir / "compose", d.parent):
            os.chmod(p, 0o700)
        shutil.copytree(repo, d / "src", symlinks=True, ignore=shutil.ignore_patterns(".git"))
        return d / "src"

    def compose_meta(self, a, image):
        f = self.compose_dir(a, release_id(image)) / "meta.json"
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            return None

    def compose_save_meta(self, a, rid, meta) -> None:
        (self.compose_dir(a, rid) / "meta.json").write_text(json.dumps(meta))

    def compose_missing(self, a, image, published=False) -> str:
        """Motivo para não conseguir voltar a esta versão, ou "" se está tudo guardado."""
        meta = self.compose_meta(a, image)
        if not meta:
            return "Os arquivos desta versão já foram removidos"
        gone = [i for i in meta["images"] if not self.engine.image_exists(i) and not (published and i.startswith("tb/"))]
        return "Imagens removidas: " + ", ".join(gone) if gone else ""

    # ------------------------------------------------------------------ resolver e aplicar
    def compose_resolve(self, a, rid, image, env, *, file, main="", port=None, adopt=False) -> dict[str, Any]:
        """Resolve o compose da versão `rid` e devolve o plano de build_document (mais port, main e warnings). Levanta ComposeError."""
        src = self.compose_dir(a, rid) / "src"
        path = src / file
        if not compose.inside(src, path):
            raise compose.ComposeError("o arquivo do Compose é um atalho para fora do repositório")
        compose.check_source(path.read_text(errors="replace"))
        name = compose.project(a["slug"])
        dotenv = path.parent / ".env"
        env_files = [dotenv] if dotenv.is_file() and compose.inside(src, dotenv) else []
        raw, msg = self.engine.compose_config(name, path.parent, path, env, env_files, resolve=False)
        if raw is None:
            raise compose.ComposeError(f"o Docker não entendeu o arquivo: {msg}")
        missing = compose.missing_env_files(raw, src)
        for files in missing.values():
            for f in files:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.touch()
        doc, msg = self.engine.compose_config(name, path.parent, path, env, env_files)
        if doc is None:
            raise compose.ComposeError(f"o Docker não entendeu o arquivo: {msg}")
        services = doc.get("services") or {}
        port = port or a["container_port"]
        main = main if main in services else compose.pick_main(services, a["compose_service"], port)
        ports = compose.tcp_ports(services[main])
        if adopt and ports and port not in ports:
            port = ports[0]
        env = {**env, "PORT": str(port)} if adopt and "PORT" not in self.compose_env(a) else env
        plan = compose.build_document(doc, slug=a["slug"], main=main, image=image, port=port, host_port=self.compose_port(a), env=env, root=src, files_dir=self.compose_dir(a) / "files",
                                      memory=a["memory"], cpus=a["cpus"], env_missing=missing, doors=self.app_doors(a))
        return {**plan, "main": main, "port": port, "warnings": [w for w in msg.splitlines() if w]}

    @staticmethod
    def app_doors(a):
        """Portas de outros serviços que o navegador precisa alcançar: [{service, port, host_port}] (catalogstack.py)."""
        return json.loads(a.get("doors") or "[]")

    def compose_port(self, a):
        return self.p.machines.placements(a, persist=False)[0][0]["port"]

    def compose_apply(self, a, image, env, log=lambda m: None) -> dict[str, Any]:
        """Sobe a versão da imagem `image`. Só recria os serviços que mudaram. Devolve o plano aplicado."""
        meta = self.compose_meta(a, image)
        if not meta:
            raise self.Error("os arquivos desta versão já foram removidos; publique de novo", 410)
        try:
            plan = self.compose_resolve(a, release_id(image), image, env, file=meta["file"], main=meta["main"], port=meta["port"])
        except compose.ComposeError as e:
            raise self.Error(str(e)) from None
        net, main = self.p.network.app_network(a) or self.cfg.network, compose.container(a["slug"], plan["main"], plan["main"])
        if net == self.cfg.network:
            self.engine.ensure_network()
        else:
            ok, out = self.engine.ensure_net(net)
            if not ok:
                raise self.Error(f"não foi possível criar a rede separada da organização ({net}): {out}", 502)
            self.p.network.settle_app_databases(a["id"])
        ok, out = self.engine.compose_up(compose.project(a["slug"]), self.compose_dir(a, release_id(image)) / "src", plan["doc"], network=net,
                                         main=main, env=plan["secret_env"], timeout=UP_TIMEOUT)
        log(out)
        if not ok:
            raise self.Error("o Docker Compose não conseguiu subir os serviços: " + (out.splitlines() or ["sem detalhes"])[-1][-300:], 502)
        self.p.network._apply_networks([(self.engine, main, {net})])        # um container que não mudou continuaria também na rede antiga
        self.p.network.join_extra_networks("app", a["id"], main)
        self.db.x("UPDATE apps SET compose_services=? WHERE id=?", (json.dumps(plan["services"]), a["id"]))
        return {**plan, "output": out}

    def compose_wait(self, a, services, seconds, log=lambda m: None) -> tuple[bool, str]:
        """Espera cada serviço ficar como deveria. → (ok, resumo)"""
        end, last = time.time() + seconds, None
        while True:
            ok, wait, bad = compose.progress(services, self.engine.compose_ps(compose.project(a["slug"])))
            if (ok, wait, bad) != last:
                last = (ok, wait, bad)
                log(f"serviços prontos: {len(ok)}/{len(services)}" + (" · esperando " + ", ".join(wait) if wait else "") + (" · com problema: " + ", ".join(bad) if bad else ""))
            if bad:
                return False, "serviço com problema: " + ", ".join(bad)
            if not wait:
                return True, ", ".join(ok)
            if time.time() >= end:
                return False, f"depois de {seconds:g}s ainda faltava: " + ", ".join(wait)
            halt.sleep(0.5)

    def compose_restart(self, a, cur, env) -> None:
        """Aplica as variáveis de agora. Se nada mudou, reinicia o serviço principal, que é o que quem clica espera."""
        main = compose.container(a["slug"], "", "")
        before = self.engine.container_started(main)
        self.compose_apply(a, cur["image"], env)
        if before and before == self.engine.container_started(main):
            ok, out = self.engine.restart(main)
            if not ok:
                raise self.Error(out, 502)

    # ------------------------------------------------------------------ logs e limpeza
    def compose_logs(self, a, tail=300, only="") -> str:
        services = json.loads(a["compose_services"] or "[]")
        if not services:
            return "(a aplicação ainda não foi publicada)"
        services = [s for s in services if not only or s["name"] == only]
        services.sort(key=lambda s: not s["main"])
        each = max(40, tail // max(1, len(services)))
        return "\n\n".join(f"===== {s['name']}{' (principal)' if s['main'] else ''} =====\n{self.engine.logs(s['container'], each)}" for s in services)

    def compose_sync_volumes(self, a, volumes) -> None:
        """Os volumes do compose entram na lista de volumes da aplicação: backup, restauração e telas funcionam sem caso especial."""
        self.db.x("DELETE FROM app_volumes WHERE app_id=?", (a["id"],))
        for v in volumes:
            self.db.x("INSERT INTO app_volumes(app_id,name,path) VALUES(?,?,?)", (a["id"], v["name"], v["path"]))

    def compose_prune(self, a) -> None:
        """Guarda as últimas versões publicadas; apaga cópias, imagens e arquivos montados que ninguém mais usa."""
        base = self.compose_dir(a)
        if not base.is_dir():
            return
        rows = self.db.q("SELECT image FROM deployments WHERE app_id=? AND status='success' AND image!='' ORDER BY id DESC", (a["id"],))
        cur = self.db.one("SELECT d.image FROM apps a JOIN deployments d ON d.id=a.current_deployment_id WHERE a.id=?", (a["id"],))
        keep = []
        for r in ([cur] if cur else []) + rows:
            rid = release_id(r["image"])
            if rid and rid not in keep and len(keep) < KEEP:
                keep.append(rid)
        used = set()
        for d in [x for x in base.iterdir() if x.name.isdigit()]:
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                meta = {"images": [], "copies": []}
            if int(d.name) in keep:
                used |= set(meta["copies"])
                continue
            for img in meta["images"]:
                if img.startswith(f"tb/{a['slug']}"):
                    self.engine.remove_image(img)
            shutil.rmtree(d, ignore_errors=True)
        for f in (base / "files").iterdir() if (base / "files").is_dir() else ():
            if f.name not in used:
                shutil.rmtree(f, ignore_errors=True)

    def compose_remove(self, a) -> None:
        """Aplicação excluída: containers e redes saem; os volumes com dados ficam, como nas outras aplicações."""
        self.engine.compose_down(compose.project(a["slug"]))
        shutil.rmtree(self.compose_dir(a), ignore_errors=True)

    def compose_status(self, app_id) -> dict[str, Any]:
        """Serviços do compose e a situação de cada um, para a tela da aplicação."""
        a = self.get_app(app_id)
        services = json.loads(a["compose_services"] or "[]")
        live = {r["service"]: r for r in self.engine.compose_ps(compose.project(a["slug"]))} if services else {}
        out = []
        for s in services:
            ok, wait, _ = compose.progress([s], [live[s["name"]]] if s["name"] in live else [])
            out.append({**s, "status": "ok" if ok else "wait" if wait and s["name"] in live else "bad", "state": (live.get(s["name"]) or {}).get("state", "")})
        return {"services": out, "project": compose.project(a["slug"])}


def rel(path, root) -> str:
    return str(Path(path).resolve().relative_to(Path(root).resolve()))
