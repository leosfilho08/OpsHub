"""Cópia dos backups fora deste servidor. Tudo sai daqui já cifrado com a senha da cópia.

A regra é uma só: o backup mais recente de cada item (banco, volume, serviço e painel) precisa estar lá fora. Se a rede cair por um dia,
na volta sobe só o último de cada um, sem fila acumulada. Com o backup do painel vai a pasta dele: chave mestra e repositórios próprios."""
import contextlib
import io
import json
import os
import re
import secrets
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

from ..area import Area
from ..words import count
from . import kit
from .crypt import CryptError, Sealed, unseal
from .stores import SUFFIX, Folder, S3, Server, StoreError

SETTING = "offsite"
SENT = ("manual", "schedule")          # os feitos sozinhos antes de uma publicação ficam só aqui
FOLDER_PARTS = ("managed-repos", "infra", "infra-workspaces", "brand", "sboms", "cosign.pub")      # o que o banco do painel não guarda
HEAVY = (".terraform", "__pycache__")
MAX_KEEP, MIN_PASSPHRASE = 365, 12
RETRY = (600, 1800, 7200, 21600)       # espera entre tentativas quando o lugar não responde
FILE = re.compile(r"(database|volume|service|panel|pasta)-(.+)-(\d{8}-\d{6}-\d{3})(?:-\d+)?\.[a-z0-9.]+")
SERVER_PATH = re.compile(r"/?[A-Za-z0-9_][A-Za-z0-9._/-]{0,200}")
BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")


def item_of(name) -> Any:
    """("database-loja", "20261226-021300-123") a partir do nome do arquivo; None se não é de um backup do painel."""
    m = FILE.fullmatch(name.removesuffix(SUFFIX))
    return (f"{m[1]}-{m[2]}", m[3]) if m else None


def newest_of_each(files) -> dict[Any, Any]:
    out = {}
    for f in files:
        if key := item_of(f["name"]):
            if key[0] not in out or item_of(out[key[0]]["name"])[1] < key[1]:
                out[key[0]] = f
    return out


def make_store(c, secret, server=None):
    if c["kind"] == "s3":
        return S3(c["endpoint"], c["region"], c["bucket"], c["prefix"], c["access_key"], secret)
    return Server(server, c["path"]) if c["kind"] == "server" else Folder(c["path"])


def probe(store, passphrase, salt) -> None:
    """Grava, lista, lê, confere e apaga um arquivo pequeno: descobre agora o que só apareceria no dia de restaurar."""
    name, text = f"teste-{secrets.token_hex(4)}{SUFFIX}", b"teste da Opsteira"
    store.put(name, Sealed(io.BytesIO(text), len(text), passphrase, salt))
    back = io.BytesIO()
    try:
        store.get(name, back)
        if name not in [f["name"] for f in store.files()]:
            raise StoreError("gravei um arquivo de teste, mas ele não apareceu na lista")
    finally:
        store.delete(name)
    back.seek(0)
    plain = io.BytesIO()
    unseal(back, plain, passphrase)
    if plain.getvalue() != text:
        raise StoreError("o arquivo de teste voltou diferente")


class OffsiteMixin(Area):
    _offsite: Any = None              # o que está em andamento agora: {"task", "name", "error"}
    _offsite_retry: tuple[int, float] = (0, 0)      # (quantas falhas seguidas, quando tentar de novo)

    # ------------------------------------------------------------------ configuração
    def offsite_config(self):
        return json.loads(self.db.setting(SETTING) or "null")

    def offsite_store(self, c=None, secret=None):
        c = c or self.offsite_config()
        server = None
        if c["kind"] == "server":
            server = self.db.one("SELECT * FROM servers WHERE id=?", (c["server_id"],))
            if not server:
                raise StoreError("o servidor escolhido foi removido do painel")
        return make_store(c, self.db.setting("offsite_secret") if secret is None else secret, server)

    def offsite_view(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        c, now = self.offsite_config(), self._offsite or {}
        base = {"servers": self.db.q("SELECT id, name, host FROM servers WHERE COALESCE(kind,'docker')<>'kubernetes' ORDER BY name"), "old_folder": self.db.setting("panel_backup_copy_to"),
                "running": now.get("task", ""), "doing": now.get("name", ""), "error": self.db.setting("offsite_error")}
        if not c:
            return {**base, "on": False}
        last = self.db.one("SELECT MAX(offsite_at) at, COUNT(*) n FROM backups WHERE offsite_at IS NOT NULL")
        return {**base, "on": True, "kind": c["kind"], "where": self._offsite_where(c), "keep": c["keep"], "last_at": last["at"], "pending": len(self._offsite_pending()),
                "config": {k: v for k, v in c.items() if k != "salt"}, "has_secret": bool(self.db.setting("offsite_secret")),
                "same_disk": c["kind"] == "folder" and self._same_disk(c["path"])}

    def _offsite_where(self, c):
        if c["kind"] == "s3":
            return f"{c['bucket']} em {re.sub(r'^https?://', '', c['endpoint'])}"
        if c["kind"] == "server":
            s = self.db.one("SELECT name FROM servers WHERE id=?", (c["server_id"],))
            return f"{s['name'] if s else 'servidor removido'}, pasta {c['path']}"
        return c["path"]

    def _same_disk(self, path) -> bool:
        try:
            return os.stat(path).st_dev == os.stat(self.cfg.data_dir).st_dev
        except OSError:
            return False

    def _offsite_clean(self, d) -> dict[str, Any]:
        text = lambda k: str(d.get(k) or "").strip()  # noqa: E731
        kind = text("kind")
        try:
            keep = int(d.get("keep") or 14)
        except (TypeError, ValueError):
            raise self.Error("quantas cópias guardar: informe um número") from None
        if not 1 <= keep <= MAX_KEEP:
            raise self.Error(f"quantas cópias guardar: de 1 a {MAX_KEEP}")
        c: dict[str, Any] = {"kind": kind, "keep": keep}
        if kind == "folder":
            path = os.path.normpath(text("path") or "x")
            if not os.path.isabs(path):
                raise self.Error("informe o caminho completo da pasta (ex.: /mnt/backup-externo/opsteira)")
            if (Path(path) / "x").is_relative_to(self.cfg.data_dir):
                raise self.Error("esta pasta fica dentro da pasta de dados do próprio painel; escolha uma de outro disco")
            return {**c, "path": path}
        if kind == "server":
            path, sid = text("path") or "opsteira-backup", d.get("server_id")
            if not SERVER_PATH.fullmatch(path) or ".." in path:
                raise self.Error("pasta inválida: use letras, números, ponto, hífen e barra (ex.: opsteira-backup)")
            if not self.db.one("SELECT 1 FROM servers WHERE id=? AND COALESCE(kind,'docker')<>'kubernetes'", (sid,)):
                raise self.Error("escolha um servidor da lista")
            return {**c, "server_id": int(sid), "path": path.rstrip("/")}
        if kind != "s3":
            raise self.Error("escolha onde guardar as cópias")
        c.update(endpoint=text("endpoint").rstrip("/"), region=text("region"), bucket=text("bucket"), prefix=text("prefix").strip("/"), access_key=text("access_key"))
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d+)?", c["endpoint"]):
            raise self.Error("endereço do serviço inválido (ex.: https://s3.sa-east-1.amazonaws.com)")
        if not BUCKET.fullmatch(c["bucket"]):
            raise self.Error("nome do bucket inválido: minúsculas, números, ponto e hífen")
        if not re.fullmatch(r"[A-Za-z0-9._/-]{0,100}", c["prefix"]) or not re.fullmatch(r"[a-z0-9-]{0,40}", c["region"]):
            raise self.Error("a pasta e a região aceitam só letras, números, ponto, hífen e barra")
        if not c["access_key"]:
            raise self.Error("informe a chave de acesso")
        return c

    def offsite_save(self, actor, d) -> dict[str, Any]:
        """Só salva depois de gravar, ler e apagar um arquivo de teste no lugar escolhido."""
        self.require(actor, "admin")
        old, c = self.offsite_config(), self._offsite_clean(d)
        secret = str(d.get("secret_key") or "").strip() or (self.db.setting("offsite_secret") if old and old["kind"] == "s3" else "")
        if c["kind"] == "s3" and not secret:
            raise self.Error("informe a chave secreta")
        passphrase = str(d.get("passphrase") or "").strip() or self.db.setting("offsite_passphrase")
        if len(passphrase) < MIN_PASSPHRASE:
            raise self.Error(f"a senha da cópia precisa de pelo menos {MIN_PASSPHRASE} letras ou números")
        same_pass = bool(old) and passphrase == self.db.setting("offsite_passphrase")
        c["salt"] = old["salt"] if same_pass else secrets.token_hex(16)
        try:
            probe(self.offsite_store(c, secret), passphrase, bytes.fromhex(c["salt"]))
        except (StoreError, CryptError) as e:
            raise self.Error(f"o teste de gravação falhou: {e}", 502) from None
        moved = not same_pass or any(old.get(k) != c.get(k) for k in ("kind", "path", "server_id", "endpoint", "bucket", "prefix"))
        self.db.set_setting(SETTING, json.dumps(c, ensure_ascii=False))
        self.db.set_setting("offsite_secret", secret if c["kind"] == "s3" else "")
        self.db.set_setting("offsite_passphrase", passphrase)
        if moved:                                  # lugar novo ou senha nova: o último de cada item sobe outra vez
            self.db.x("UPDATE backups SET offsite_at=NULL")
            self.backup_panel(actor["username"], "manual")       # já com esta configuração: a máquina restaurada continua copiando para cá
        self.db.audit(actor["username"], "backup.copia_externa", c["kind"], self._offsite_where(c))
        self._offsite_problem("")
        self._offsite_start("send", self._offsite_send)
        return self.offsite_view(actor)

    def offsite_off(self, actor) -> None:
        """Para de enviar. O que já está lá fora não é apagado."""
        self.require(actor, "admin")
        for key in (SETTING, "offsite_secret", "offsite_passphrase"):
            self.db.set_setting(key, "")
        self.db.x("UPDATE backups SET offsite_at=NULL")
        self._offsite_problem("")
        self.db.audit(actor["username"], "backup.copia_externa", "desligada")

    def offsite_kit(self, actor) -> dict[str, Any]:
        """Folha de recuperação: tudo o que é preciso para restaurar em uma máquina nova. Tem senhas, então fica registrado quem baixou."""
        self.require(actor, "admin")
        c = self._offsite_on()
        server = self.db.one("SELECT host, ssh_user, ssh_port FROM servers WHERE id=?", (c["server_id"],)) if c["kind"] == "server" else None
        self.db.audit(actor["username"], "backup.folha_de_recuperacao")
        return {"text": kit.write(c, self.db.setting("offsite_secret"), self.db.setting("offsite_passphrase"), server)}

    def _offsite_on(self):
        c = self.offsite_config()
        if not c:
            raise self.Error("a cópia fora do servidor está desligada", 409)
        return c

    # ------------------------------------------------------------------ enviar
    def _offsite_pending(self) -> list[Any]:
        """O backup mais recente de cada item que ainda não está lá fora. O do painel vai primeiro: sem ele, os outros não têm dono."""
        marks = ",".join("?" * len(SENT))
        rows = self.db.q(f"SELECT * FROM backups WHERE offsite_at IS NULL AND id IN (SELECT MAX(id) FROM backups WHERE status='ok' AND trigger IN ({marks}) GROUP BY kind, ref_id, ref_name) ORDER BY kind<>'panel', size",  # nosec B608 - só marcadores "?"
                         SENT)
        return [r for r in rows if (self.cfg.backups_dir / r["file"]).is_file()]

    def _offsite_start(self, task, fn, *args) -> bool:
        """Uma tarefa por vez, em segundo plano. Devolve False se já havia uma."""
        with self.p._mu:
            if self._offsite:
                return False
            self._offsite = {"task": task, "name": ""}

        def run() -> None:
            try:
                fn(*args)
            finally:
                self._offsite = None
        t = threading.Thread(target=run, daemon=True, name=f"offsite-{task}")
        t.start()
        self.p.threads.append(t)
        return True

    def offsite_send_now(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        self._offsite_on()
        if not self._offsite_start("send", self._offsite_send):
            raise self.Error("já há uma cópia em andamento", 409)
        self.db.audit(actor["username"], "backup.copia_externa", "enviar agora")
        return {"ok": True}

    def offsite_tick(self) -> None:
        if self.offsite_config() and time.time() >= self._offsite_retry[1] and self._offsite_pending():
            self._offsite_start("send", self._offsite_send)

    def _offsite_send(self) -> None:
        try:
            store, sent = self.offsite_store(), 0
            for row in self._offsite_pending():
                self._offsite["name"] = row["ref_name"]
                path = self.cfg.backups_dir / row["file"]
                if row["kind"] == "panel":
                    self._offsite_send_folder(store, row["file"])
                with open(path, "rb") as f:
                    store.put(row["file"] + SUFFIX, self._offsite_sealed(f, path.stat().st_size))
                self.db.x("UPDATE backups SET offsite_at=? WHERE id=?", (time.time(), row["id"]))
                sent += 1
            if sent:
                self._offsite_prune(store)
                self.db.audit("sistema", "backup.enviado_para_fora", "", count(sent, "arquivo", "arquivos"))
            self._offsite_problem("")
        except (StoreError, CryptError, OSError) as e:
            self._offsite_problem(str(e))

    def _offsite_sealed(self, f, size):
        return Sealed(f, size, self.db.setting("offsite_passphrase"), bytes.fromhex(self.offsite_config()["salt"]))

    def _offsite_send_folder(self, store, panel_file) -> None:
        """A pasta do painel que combina com este backup do banco: cada chave mestra só abre os bancos do tempo dela."""
        path = self.cfg.backups_dir / (panel_file.replace("panel-", "pasta-", 1).replace(".sqlite.gz", ".tar.gz") + ".tmp")
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f, tarfile.open(fileobj=f, mode="w:gz") as tar:
                for part in FOLDER_PARTS:
                    if (self.cfg.data_dir / part).exists():
                        tar.add(self.cfg.data_dir / part, part, filter=lambda t: None if Path(t.name).name in HEAVY else t)
                if self.db.vault:
                    key = self.db.vault.text().encode() + b"\n"
                    info = tarfile.TarInfo("master.key")
                    info.size, info.mode = len(key), 0o600
                    tar.addfile(info, io.BytesIO(key))
            with open(path, "rb") as whole:
                store.put(path.name.removesuffix(".tmp") + SUFFIX, self._offsite_sealed(whole, path.stat().st_size))
        finally:
            path.unlink(missing_ok=True)

    def _offsite_prune(self, store) -> None:
        """Guarda as `keep` cópias mais novas de cada item. Só mexe em arquivos com nome de backup do painel."""
        groups = {}
        for f in store.files():
            if key := item_of(f["name"]):
                groups.setdefault(key[0], []).append((key[1], f["name"]))
        for names in groups.values():
            for _, name in sorted(names, reverse=True)[self.offsite_config()["keep"]:]:
                store.delete(name)

    def _offsite_problem(self, text) -> None:
        """Guarda o resultado, avisa quando começa a falhar e espaça as tentativas."""
        fails = self._offsite_retry[0] + 1 if text else 0
        self._offsite_retry = (fails, time.time() + RETRY[min(fails, len(RETRY)) - 1] if fails else 0)
        self.db.set_setting("offsite_error", text)
        self.p.monitoring.set_alert("backup.offsite_failed", bool(text), "warning", "A cópia dos backups para fora do servidor falhou", text)

    # ------------------------------------------------------------------ ver e trazer de volta
    def offsite_files(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        self._offsite_on()
        try:
            files = self.offsite_store().files()
        except StoreError as e:
            raise self.Error(str(e), 502) from None
        out = []
        for f in files:
            key = item_of(f["name"])
            if key and not key[0].startswith("pasta-"):
                kind, name = key[0].split("-", 1)
                file = f["name"].removesuffix(SUFFIX)
                out.append({"file": file, "kind": kind, "name": name, "size": f["size"], "created_at": stamp(key[1]), "here": (self.cfg.backups_dir / file).is_file()})
        return {"files": sorted(out, key=lambda f: f["created_at"], reverse=True), "total": sum(f["size"] for f in files)}

    def offsite_fetch(self, actor, file) -> dict[str, Any]:
        """Traz um arquivo de volta para a lista de backups, de onde ele pode ser restaurado como qualquer outro."""
        self.require(actor, "admin")
        self._offsite_on()
        if not item_of(file) or "/" in file:
            raise self.Error("cópia não encontrada", 404)
        if (self.cfg.backups_dir / file).exists():
            raise self.Error("este backup já está neste servidor", 409)
        if not self._offsite_start("fetch", self._offsite_bring, file):
            raise self.Error("já há uma cópia em andamento; espere terminar", 409)
        self.db.audit(actor["username"], "backup.trazido_de_fora", file)
        return {"ok": True}

    def _offsite_bring(self, file) -> None:
        self._offsite["name"] = file
        try:
            download(self.offsite_store(), file, self.cfg.backups_dir / file, self.db.setting("offsite_passphrase"))
            self.adopt_backup(self.cfg.backups_dir / file, "offsite", "trazido da cópia fora do servidor")
            self.db.x("UPDATE backups SET offsite_at=? WHERE file=?", (time.time(), file))
            self.p.notifier.send("backup.restored", "Backup trazido de volta", f"{file} já está na lista de Backups.", link="#/backups")
        except (StoreError, CryptError, OSError) as e:
            self.p.notifier.send("backup.failed", "Não consegui trazer o backup de volta", f"{file}: {e}", link="#/backups", about=f"offsite:{file}")


def stamp(text):
    """"20261226-021300-123" em segundos."""
    return time.mktime(time.strptime(text[:15], "%Y%m%d-%H%M%S")) + int(text[16:]) / 1000


def download(store, file, path, passphrase) -> None:
    """Baixa e decifra. O arquivo só aparece com o nome certo depois de conferido por inteiro."""
    path = Path(path)
    raw, plain = path.with_name(path.name + ".baixando"), path.with_name(path.name + ".abrindo")
    opener = lambda p, flags: os.open(p, flags, 0o600)  # noqa: E731
    try:
        with open(raw, "wb", opener=opener) as f:
            store.get(file + SUFFIX, f)
        with open(raw, "rb") as f, open(plain, "wb", opener=opener) as g:
            unseal(f, g, passphrase)
        os.replace(plain, path)
    finally:
        for p in (raw, plain):
            with contextlib.suppress(OSError):
                p.unlink()
