"""Cópia dos backups fora do servidor: cifra, lugares (S3, outro servidor, pasta), envio, retenção, volta e restauração em máquina nova."""
import datetime as dt
import io
import json
import os
import re
import stat
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from panel import aws
from panel.config import Config
from panel.db import DB
from panel.errors import PanelError
from panel.offsite import item_of, kit, make_store, newest_of_each, probe, stores
from panel.offsite.crypt import CHUNK, CryptError, Sealed, sealed_size, unseal
from panel.offsite.stores import SUFFIX, Folder, S3, Server, StoreError
from panel.rebuild import restore_panel_file

PASS, SALT = "senha-da-copia-da-turma", b"0123456789abcdef"
ACCESS, SECRET = "chave-de-teste", "segredo-de-teste"


# ------------------------------------------------------------------ cifra
def seal(data, passphrase=PASS):
    return Sealed(io.BytesIO(data), len(data), passphrase, SALT).read()


def opened(raw, passphrase=PASS):
    out = io.BytesIO()
    unseal(io.BytesIO(raw), out, passphrase)
    return out.getvalue()


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 3 * CHUNK])
def test_sealed_file_opens_only_with_the_passphrase(size):
    data = os.urandom(size)
    raw = seal(data)
    assert len(raw) == sealed_size(size) and opened(raw) == data and (size < 16 or data[:16] not in raw)
    with pytest.raises(CryptError, match="senha da cópia não é esta"):
        opened(raw, "outra-senha-qualquer")


def test_cut_swapped_or_changed_file_is_refused():
    raw = seal(os.urandom(3 * CHUNK))
    head, block = 31, CHUNK + 16
    a, b = raw[head:head + block], raw[head + block:head + 2 * block]
    for bad in (raw[:head + 2 * block], raw[:head] + b + a + raw[head + 2 * block:], raw[:-1] + bytes([raw[-1] ^ 1]), raw[:20], b"qualquer coisa que nao e nossa......"):
        with pytest.raises(CryptError):
            opened(bad)


# ------------------------------------------------------------------ lugares
class FakeS3(BaseHTTPRequestHandler):
    """O mínimo do S3, conferindo a assinatura de cada pedido."""
    objects, uploads, fail = {}, {}, []

    def log_message(self, *a):
        pass

    def answer(self, code, body=b"", **headers):
        self.send_response(code)
        for k, v in {"Content-Length": len(body), **headers}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.fail:
            return self.answer(self.fail.pop(0))
        signed = {"Content-Type": self.headers["Content-Type"]} if "content-type;" in self.headers["Authorization"] else {}
        now = dt.datetime.strptime(self.headers["X-Amz-Date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        url = f"http://{self.headers['Host']}{self.path}"
        if aws.sign(self.command, url, signed, body, ACCESS, SECRET, "sa-east-1", "s3", now=now)["Authorization"] != self.headers["Authorization"]:
            return self.answer(403, b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
        u = urllib.parse.urlsplit(self.path)
        q, key = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True)), urllib.parse.unquote(u.path)
        if not key.startswith("/turma"):
            return self.answer(404, b"<Error><Code>NoSuchBucket</Code></Error>")
        if self.command == "GET" and "list-type" in q:
            names = sorted(k for k in self.objects if k.startswith("/turma/" + q["prefix"]))
            start = int(q.get("continuation-token") or 0)
            items = "".join(f"<Contents><Key>{k[7:]}</Key><Size>{len(self.objects[k])}</Size></Contents>" for k in names[start:start + 2])
            more = f"<NextContinuationToken>{start + 2}</NextContinuationToken>" if len(names) > start + 2 else ""
            return self.answer(200, f'<R xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{items}{more}</R>'.encode())
        if self.command == "GET":
            return self.answer(200, self.objects[key]) if key in self.objects else self.answer(404, b"<Error><Code>NoSuchKey</Code></Error>")
        if self.command == "POST" and "uploads" in q:
            self.uploads["u1"] = {}
            return self.answer(200, b"<R><UploadId>u1</UploadId></R>")
        if self.command == "POST":
            parts = self.uploads.pop("u1")
            self.objects[key] = b"".join(parts[int(n)] for n in re.findall(rb"<PartNumber>(\d+)<", body))
            return self.answer(200, b"<R/>")
        if self.command == "PUT" and "partNumber" in q:
            self.uploads["u1"][int(q["partNumber"])] = body
            return self.answer(200, ETag=f'"{q["partNumber"]}"')
        if self.command == "PUT":
            self.objects[key] = body
        elif "uploadId" in q:
            self.uploads.pop("u1", None)
        else:
            self.objects.pop(key, None)
        return self.answer(200)

    do_GET = do_PUT = do_POST = do_DELETE = handle_any


@pytest.fixture
def s3(monkeypatch):
    FakeS3.objects, FakeS3.uploads, FakeS3.fail = {}, {}, []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeS3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(stores, "time", SimpleNamespace(sleep=lambda s: None))
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def ssh(tmp_path, monkeypatch):
    """Um ssh de mentira: roda o comando neste computador, dentro de uma pasta que faz o papel do outro servidor."""
    home = tmp_path / "outro-servidor"
    home.mkdir()
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "ssh"
    fake.write_text(f'#!/bin/sh\n[ -f "{tmp_path}/fora-do-ar" ] && {{ echo "ssh: connect to host outro port 22: Connection refused" >&2; exit 255; }}\nfor last; do :; done\ncd "{home}" && exec sh -c "$last"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    return home


def three_stores(tmp_path, s3, ssh):
    return [Folder(tmp_path / "disco" / "opsteira"), S3(s3, "sa-east-1", "turma", "opsteira", ACCESS, SECRET), Server({"ssh_user": "ana", "host": "outro", "ssh_port": 22}, "cópia da turma")]


def test_every_place_keeps_lists_returns_and_deletes(tmp_path, s3, ssh, monkeypatch):
    monkeypatch.setattr(stores, "PART", 1 << 20)
    data = os.urandom(3 * CHUNK + 7)          # no S3 vai em pedaços
    for store in three_stores(tmp_path, s3, ssh):
        probe(store, PASS, SALT)
        assert store.files() == []
        for i in range(5):
            store.put(f"a{i}{SUFFIX}", Sealed(io.BytesIO(data), len(data), PASS, SALT))
        assert sorted((f["name"], f["size"]) for f in store.files()) == [(f"a{i}{SUFFIX}", sealed_size(len(data))) for i in range(5)]
        back = io.BytesIO()
        store.get(f"a3{SUFFIX}", back)
        assert opened(back.getvalue()) == data
        store.delete(f"a3{SUFFIX}")
        assert len(store.files()) == 4
        with pytest.raises(StoreError):
            store.get(f"a3{SUFFIX}", io.BytesIO())
    assert stat.S_IMODE((ssh / "cópia da turma" / f"a1{SUFFIX}").stat().st_mode) == 0o600
    assert FakeS3.uploads == {}


def test_s3_repeats_after_a_hiccup_and_explains_a_refusal(s3):
    good = S3(s3, "sa-east-1", "turma", "", ACCESS, SECRET)
    FakeS3.fail = [503, 500]
    good.put("a" + SUFFIX, Sealed(io.BytesIO(b"x"), 1, PASS, SALT))
    assert len(good.files()) == 1
    FakeS3.fail = [503] * 3
    with pytest.raises(StoreError, match="código 503"):
        good.files()
    with pytest.raises(StoreError, match="chave secreta não confere"):
        S3(s3, "sa-east-1", "turma", "", ACCESS, "errada").files()
    with pytest.raises(StoreError, match="bucket não existe"):
        S3(s3, "sa-east-1", "outro", "", ACCESS, SECRET).files()
    with pytest.raises(StoreError, match="não consegui falar"):
        S3("http://127.0.0.1:9", "sa-east-1", "turma", "", ACCESS, SECRET).files()


def test_failed_transfer_leaves_nothing_behind(tmp_path, s3, ssh, monkeypatch):
    monkeypatch.setattr(stores, "PART", 1 << 20)
    for store in three_stores(tmp_path, s3, ssh):
        short = Sealed(io.BytesIO(os.urandom(2 * CHUNK)), 3 * CHUNK, PASS, SALT)      # o arquivo encolheu no meio da cópia
        with pytest.raises((StoreError, CryptError)):
            store.put("x" + SUFFIX, short)
        assert store.files() == []
    assert not list((tmp_path / "disco" / "opsteira").iterdir()) and not list((ssh / "cópia da turma").iterdir()) and FakeS3.uploads == {}


def test_name_of_the_file_says_the_item():
    assert item_of("volume-loja-fotos-20261226-021300-123.tar.gz.ops") == ("volume-loja-fotos", "20261226-021300-123")
    assert item_of("teste-abcd.ops") is None and item_of("../panel.db") is None
    files = [{"name": f"database-loja-2026122{d}-000000-001.dump.ops"} for d in (4, 6, 5)]
    assert newest_of_each(files)["database-loja"]["name"].startswith("database-loja-20261226")


# ------------------------------------------------------------------ no painel
def settle(p):
    for _ in range(600):
        if not p._offsite:
            return
        time.sleep(0.02)
    raise AssertionError("a cópia não terminou")


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "disco-externo"


def turn_on(p, admin, folder, **more):
    view = p.offsite_save(admin, {"kind": "folder", "path": str(folder), "passphrase": PASS, "keep": 2, **more})
    settle(p)
    return view


def names(folder, item=""):
    return sorted(f.name for f in folder.glob(f"{item}*{SUFFIX}"))


def test_newest_backup_of_each_item_leaves_encrypted(panel, admin, folder):
    did = panel.create_database(admin, "loja-db", "postgres")
    panel.backup_database(admin, did)
    panel.backup_database(admin, did)
    panel.backup_panel()
    view = turn_on(panel, admin, folder)
    assert view["on"] and PASS not in json.dumps(view) and view["config"]["path"] == str(folder)
    assert [len(names(folder, x)) for x in ("database-", "panel-", "pasta-")] == [1, 1, 1]        # só o mais novo de cada um
    assert panel.offsite_view(admin)["pending"] == 0
    assert b"SQLite" not in b"".join(f.read_bytes()[:200] for f in folder.iterdir())
    panel.offsite_tick()
    assert not panel._offsite                                    # nada novo: nem abre a conexão
    for _ in range(3):
        panel.backup_database(admin, did)
        panel.offsite_tick()
        settle(panel)
    assert len(names(folder, "database-")) == 2                  # guarda só as duas mais novas
    assert panel.db.one("SELECT COUNT(*) n FROM backups WHERE offsite_at IS NOT NULL AND kind='database'")["n"] == 4


def test_failure_warns_waits_and_recovers(panel, admin, folder):
    turn_on(panel, admin, folder)
    panel.backup_panel()
    folder.rename(folder.with_name("desligado"))
    folder.write_text("não é pasta")
    panel.offsite_tick()
    settle(panel)
    assert panel.offsite_view(admin)["error"] and "backup.offsite_failed" in [a["key"] for a in panel.alerts()["active"]]
    panel.offsite_tick()
    assert not panel._offsite                                    # espera antes de insistir
    folder.unlink()
    folder.with_name("desligado").rename(folder)
    panel.offsite_send_now(admin)
    settle(panel)
    assert not panel.offsite_view(admin)["error"] and not panel.alerts()["active"] and len(names(folder, "panel-")) == 2


def test_backup_comes_back_and_is_restored_like_any_other(panel, admin, folder):
    did = panel.create_database(admin, "loja-db", "postgres")
    panel.backup_database(admin, did)
    turn_on(panel, admin, folder)
    row = panel.db.one("SELECT * FROM backups WHERE kind='database'")
    content = (panel.cfg.backups_dir / row["file"]).read_bytes()
    with pytest.raises(PanelError, match="já está neste servidor"):
        panel.offsite_fetch(admin, row["file"])
    panel.delete_backup(admin, row["id"])
    assert ("loja-db", False) in [(f["name"], f["here"]) for f in panel.offsite_files(admin)["files"]]
    panel.offsite_fetch(admin, row["file"])
    settle(panel)
    back = panel.db.one("SELECT * FROM backups WHERE file=?", (row["file"],))
    assert (panel.cfg.backups_dir / row["file"]).read_bytes() == content and (back["ref_id"], back["trigger"], back["sha256"]) == (did, "offsite", row["sha256"])
    assert abs(back["created_at"] - row["created_at"]) < 2
    assert panel.restore_backup(admin, back["id"], "loja-db")["ok"]
    for bad in ("../../etc/passwd", "teste-x.ops"):
        with pytest.raises(PanelError):
            panel.offsite_fetch(admin, bad)


def test_place_is_tested_before_saving_and_changes_send_again(panel, admin, folder, s3):
    for bad, why in (({"kind": "folder", "path": "relativa"}, "caminho completo"), ({"kind": "folder", "path": str(panel.cfg.backups_dir)}, "dentro da pasta de dados"), ({"kind": "server", "server_id": 9}, "escolha um servidor"),
                     ({"kind": "s3", "endpoint": "ftp://x"}, "endereço"), ({"kind": "folder", "path": str(folder), "passphrase": "curta"}, "pelo menos 12"), ({}, "escolha onde")):
        with pytest.raises(PanelError, match=why):
            panel.offsite_save(admin, {"passphrase": PASS, **bad})
    cloud = {"kind": "s3", "endpoint": s3, "region": "sa-east-1", "bucket": "turma", "prefix": "opsteira", "access_key": ACCESS, "passphrase": PASS}
    with pytest.raises(PanelError, match="chave secreta não confere"):
        panel.offsite_save(admin, {**cloud, "secret_key": "errada"})
    assert not panel.offsite_view(admin)["on"]
    panel.backup_panel()
    turn_on(panel, admin, folder)
    panel.offsite_save(admin, {**cloud, "secret_key": SECRET})
    settle(panel)
    assert sorted(k.split("/")[-1].split("-")[0] for k in FakeS3.objects) == ["panel", "pasta"]          # lugar novo: subiu de novo
    panel.offsite_save(admin, {**cloud, "passphrase": "", "secret_key": "", "keep": 5})                  # em branco mantém o que estava salvo
    settle(panel)
    assert SECRET not in json.dumps(panel.offsite_view(admin)) and panel.offsite_view(admin)["keep"] == 5
    panel.offsite_off(admin)
    assert not panel.offsite_view(admin)["on"] and len(FakeS3.objects) == 2 and not panel.db.setting("offsite_passphrase")


def test_new_machine_comes_back_from_the_recovery_sheet(panel, admin, tmp_path, folder, capsys):
    did = panel.create_database(admin, "loja-db", "postgres")
    panel.backup_database(admin, did)
    panel.db.set_setting("tg_token", "um-segredo-qualquer")
    (panel.cfg.data_dir / "managed-repos" / "mural").mkdir(parents=True)
    (panel.cfg.data_dir / "managed-repos" / "mural" / "app.py").write_text("print('oi')")
    (panel.cfg.data_dir / "infra" / "1" / ".terraform").mkdir(parents=True)
    (panel.cfg.data_dir / "infra" / "1" / ".terraform" / "plugin").write_text("pesado")
    panel.backup_panel()
    turn_on(panel, admin, folder)
    sheet = tmp_path / "folha.txt"
    sheet.write_text(panel.offsite_kit(admin)["text"], encoding="utf-8")
    assert "folha_de_recuperacao" in json.dumps([dict(r) for r in panel.db.q("SELECT action FROM audit")])

    new = Config(data_dir=tmp_path / "maquina-nova")
    assert kit.main(new, [str(sheet)], restore_panel_file) == 0
    db = DB(new.db_path)
    assert db.setting("tg_token") == "um-segredo-qualquer"       # a chave mestra veio junto e abre os segredos
    assert db.one("SELECT name FROM databases")["name"] == "loja-db" and json.loads(db.setting("offsite"))["path"] == str(folder)
    assert (new.data_dir / "managed-repos" / "mural" / "app.py").read_text() == "print('oi')" and not (new.data_dir / "infra" / "1" / ".terraform").exists()
    assert stat.S_IMODE((new.data_dir / "master.key").stat().st_mode) == 0o600
    assert [f.name for f in new.backups_dir.glob("database-*")] == [f.removesuffix(SUFFIX) for f in names(folder, "database-")]
    assert kit.main(new, [str(sheet)], restore_panel_file) == 0 and "já está aqui" in capsys.readouterr().out      # repetir não estraga
    sheet.write_text(sheet.read_text(encoding="utf-8").replace(PASS, "outra-senha-qualquer"), encoding="utf-8")
    assert kit.main(new, [str(sheet)], restore_panel_file) == 1 and "senha da cópia não é esta" in capsys.readouterr().err
    sheet.write_text("uma lista de compras")
    assert kit.main(new, [str(sheet)], restore_panel_file) == 1


def test_sheet_brings_the_server_address(panel, admin, ssh):
    sid = panel.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at) VALUES('reserva','outro','ana',2222,1)")
    panel.offsite_save(admin, {"kind": "server", "server_id": sid, "path": "opsteira-backup", "passphrase": PASS})
    settle(panel)
    c = kit.read(panel.offsite_kit(admin)["text"])
    assert (c["host"], c["ssh_user"], c["ssh_port"], c["path"], c["passphrase"]) == ("outro", "ana", "2222", "opsteira-backup", PASS)
    assert sorted(f["name"][:5] for f in make_store(c, c["secret"], c).files()) == ["panel", "pasta"]
    panel.db.x("DELETE FROM servers WHERE id=?", (sid,))
    with pytest.raises(PanelError, match="removido"):
        panel.offsite_files(admin)


def test_only_admin_sees_and_changes(panel, admin):
    dev = {"id": 9, "username": "dev", "role": "dev"}
    for call in (lambda: panel.offsite_view(dev), lambda: panel.offsite_save(dev, {}), lambda: panel.offsite_kit(dev), lambda: panel.offsite_files(dev), lambda: panel.offsite_fetch(dev, "x"), lambda: panel.offsite_off(dev), lambda: panel.offsite_send_now(dev)):
        with pytest.raises(PanelError):
            call()
