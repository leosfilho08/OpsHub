"""Locais de armazenamento: validação, disco desmontado, bancos instalados no disco escolhido, apagar dados só quando pedido."""
import os

import pytest

from panel import storage
from panel.service import PanelError
from helpers import ADMIN_PW


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """Um 'disco' em tmp_path com /proc/mounts falso (ext4 separado do sistema)."""
    mnt = tmp_path / "ssd1"
    mnt.mkdir()
    mounts = tmp_path / "mounts"
    mounts.write_text(f"/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 {mnt} ext4 rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(mounts))
    monkeypatch.setattr(storage, "FORBIDDEN", tuple(f for f in storage.FORBIDDEN if f != "/tmp"))
    return {"path": str(mnt), "mounts": mounts}


def add(panel, admin, disk, name="ssd1"):
    return panel.storage_add(admin, {"name": name, "path": disk["path"]})


def test_path_validation(panel, admin, disk):
    for bad in ("", "relativo", "/", "/etc", "/etc/x", "/usr/local", "/var/lib/docker/volumes", "/mnt/a b", "/mnt/../etc", "/mnt//x", "/mnt/a;rm", "/mnt/$(id)", "/mnt/x\n"):
        with pytest.raises(PanelError):
            panel.storage_add(admin, {"name": "teste1", "path": bad})
    with pytest.raises(PanelError):                       # nome inválido
        panel.storage_add(admin, {"name": "Ab", "path": disk["path"]})


def test_add_list_and_duplicate(panel, admin, disk):
    lid = add(panel, admin, disk)
    row = next(r for r in panel.storage_locations() if r["id"] == lid)
    assert row["ok"] and row["fstype"] == "ext4" and row["mountpoint"] == disk["path"] and not row["system_disk"]
    with pytest.raises(PanelError) as e:
        add(panel, admin, disk)
    assert e.value.status == 409


def test_system_disk_needs_explicit_confirmation(panel, admin, tmp_path, monkeypatch):
    sysdir = tmp_path / "srv"
    sysdir.mkdir()
    m = tmp_path / "m2"
    m.write_text("/dev/sda1 / ext4 rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(m))
    monkeypatch.setattr(storage, "FORBIDDEN", ())
    with pytest.raises(PanelError) as e:
        panel.storage_add(admin, {"name": "no-sistema", "path": str(sysdir)})
    assert "disco do sistema" in str(e.value)
    assert panel.storage_add(admin, {"name": "no-sistema", "path": str(sysdir), "allow_system_disk": True})


@pytest.mark.parametrize("fs", ["ntfs3", "exfat", "vfat", "cifs", "fuseblk"])
def test_filesystems_without_unix_permissions_are_blocked(panel, admin, tmp_path, monkeypatch, fs):
    d = tmp_path / "x"
    d.mkdir()
    m = tmp_path / "m3"
    m.write_text(f"/dev/sda1 / ext4 rw 0 0\n/dev/sdc1 {d} {fs} rw 0 0\n")
    monkeypatch.setattr(storage, "PROC_MOUNTS", str(m))
    monkeypatch.setattr(storage, "FORBIDDEN", ())
    with pytest.raises(PanelError):
        panel.storage_add(admin, {"name": "disco-x", "path": str(d)})


def test_only_admin_manages_storage(panel, admin, disk):
    panel.create_user(admin, "dev1", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Senha-Dev-12345")[0])
    with pytest.raises(PanelError) as e:
        panel.storage_add(dev, {"name": "meu-disco", "path": disk["path"]})
    assert e.value.status == 403
    with pytest.raises(PanelError):
        panel.storage_discover(dev)


def test_database_is_created_on_chosen_disk(panel, admin, disk, engine):
    lid = add(panel, admin, disk)
    did = panel.create_database(admin, "pgdados", "postgres", storage_id=lid)
    db = next(d for d in panel.databases(admin) if d["id"] == did)
    assert os.path.isdir(f"{disk['path']}/opsteira/db-pgdados/data")               # a pasta foi criada no disco escolhido
    assert db["storage"]["name"] == "ssd1" and db["data_path"].startswith(disk["path"])
    spec = engine.dbs[next(k for k in engine.dbs if "pgdados" in k)]
    assert spec["volume"] == f"{disk['path']}/opsteira/db-pgdados/data"            # volume = caminho absoluto (bind), não volume nomeado
    # sem local escolhido continua usando volume nomeado (comportamento anterior)
    did2 = panel.create_database(admin, "pgpadrao", "postgres")
    assert not next(d for d in panel.databases(admin) if d["id"] == did2)["data_path"].startswith("/")


def test_unmounted_disk_refuses_instead_of_writing_to_system_disk(panel, admin, disk):
    lid = add(panel, admin, disk)
    disk["mounts"].write_text("/dev/sda1 / ext4 rw 0 0\n")                           # o disco foi desmontado
    row = next(r for r in panel.storage_locations() if r["id"] == lid)
    assert not row["ok"] and "não está montado" in row["problem"]
    with pytest.raises(PanelError) as e:
        panel.create_database(admin, "pgx", "postgres", storage_id=lid)
    assert e.value.status == 409


def test_remove_location_refused_while_in_use(panel, admin, disk):
    lid = add(panel, admin, disk)
    did = panel.create_database(admin, "pgdados", "postgres", storage_id=lid)
    with pytest.raises(PanelError) as e:
        panel.storage_remove(admin, lid)
    assert e.value.status == 409
    panel.delete_database(admin, did)
    panel.storage_remove(admin, lid)
    assert os.path.isdir(f"{disk['path']}/opsteira/db-pgdados")                    # remover o local não apaga arquivos


def test_delete_database_keeps_data_unless_asked(panel, admin, disk):
    lid = add(panel, admin, disk)
    did = panel.create_database(admin, "pgkeep", "postgres", storage_id=lid)
    panel.delete_database(admin, did)
    assert os.path.isdir(f"{disk['path']}/opsteira/db-pgkeep/data")                # padrão: dados preservados
    did = panel.create_database(admin, "pgwipe", "postgres", storage_id=lid)
    panel.delete_database(admin, did, delete_data=True)
    assert not os.path.exists(f"{disk['path']}/opsteira/db-pgwipe")
    assert os.path.isdir(f"{disk['path']}/opsteira/db-pgkeep")                     # só apagou o próprio banco
    log = " ".join(a["detail"] for a in panel.audit_log() if a["action"].startswith("banco") or "database" in a["action"])
    assert "APAGADOS" in log or any("APAGADOS" in a["detail"] for a in panel.audit_log())


def test_recreate_uses_stored_image_and_mount(panel, admin, disk, engine):
    lid = add(panel, admin, disk)
    did = panel.create_database(admin, "pgrec", "postgres", storage_id=lid, image="postgres:15-alpine")
    name = next(k for k in engine.dbs if "pgrec" in k)
    engine.dbs.pop(name)                                                             # container sumiu
    panel.database_action(admin, did, "start")
    assert engine.dbs[name]["image"] == "postgres:15-alpine"
    assert engine.dbs[name]["volume"] == f"{disk['path']}/opsteira/db-pgrec/data"


def test_ensure_dirs_failure_is_reported(panel, admin, disk, engine):
    lid = add(panel, admin, disk)
    engine.shared["fail_ensure_dirs"] = True
    with pytest.raises(PanelError):
        panel.create_database(admin, "pgfail", "postgres", storage_id=lid)
    assert not any(d["name"] == "pgfail" for d in panel.databases(admin))


def test_image_and_mount_are_validated(panel, admin, disk):
    lid = add(panel, admin, disk)
    for img in ("postgres; rm -rf /", "$(id)", "a b"):
        with pytest.raises(PanelError):
            panel.create_database(admin, "pgimg", "postgres", storage_id=lid, image=img)
    with pytest.raises(PanelError):
        panel.create_database(admin, "pgmnt", "postgres", storage_id=lid, mount="/data;rm -rf /")


# ---------------------------------------------------------------- pasta que ainda não existe

@pytest.fixture
def locked(monkeypatch):
    """Como se o usuário do painel não pudesse gravar em pasta nenhuma (os testes podem rodar como root)."""
    monkeypatch.setattr(storage, "can_write", lambda folder: False)


def test_missing_folder_is_created(panel, admin, disk):
    path = disk["path"] + "/dados/opsteira"
    check = panel.storage_check(admin, path)
    assert not check["exists"] and not check["needs_permission"] and check["parent"] == disk["path"]
    assert not os.path.exists(path)                                                  # conferir não cria nada
    lid = panel.storage_add(admin, {"name": "novo", "path": path})
    assert os.path.isdir(path) and next(r for r in panel.storage_locations() if r["id"] == lid)["ok"]
    assert any(a["action"] == "armazenamento.pasta_criada" and a["target"] == path for a in panel.audit_log())


def test_nothing_is_created_when_the_request_is_refused(panel, admin, disk):
    add(panel, admin, disk)
    with pytest.raises(PanelError):                                                  # nome repetido
        panel.storage_add(admin, {"name": "ssd1", "path": disk["path"] + "/outra"})
    disk["mounts"].write_text("/dev/sda1 / ext4 rw 0 0\n")
    with pytest.raises(PanelError) as e:                                             # iria para o disco do sistema
        panel.storage_add(admin, {"name": "outra", "path": disk["path"] + "/outra"})
    assert e.value.extra["need_system_disk"] and not os.path.exists(disk["path"] + "/outra")


def test_protected_folder_needs_password_and_the_same_path(panel, admin, disk, engine, locked):
    path = disk["path"] + "/dados"
    for extra in ({}, {"password": ADMIN_PW}, {"authorize": path}, {"authorize": disk["path"] + "/outra", "password": ADMIN_PW}, {"authorize": path, "password": "errada"}):
        with pytest.raises(PanelError) as e:
            panel.storage_add(admin, {"name": "novo", "path": path, **extra})
        assert e.value.status == 403 and e.value.extra["need_authorization"] and e.value.extra["plan"]["real"] == path
    assert not os.path.exists(path) and not any(h[0] == "create_folder" for h in engine.history)
    assert panel.storage_add(admin, {"name": "novo", "path": path, "authorize": path, "password": ADMIN_PW})
    assert ("create_folder", path) in engine.history and os.path.isdir(path)
    log = [(a["action"], a["target"]) for a in panel.audit_log()]
    assert ("armazenamento.autorizacao_falhou", path) in log and ("armazenamento.pasta_criada", path) in log
    assert ADMIN_PW not in str(panel.audit_log())


def test_wrong_passwords_lock_the_authorization(panel, admin, disk, locked):
    body = {"name": "novo", "path": disk["path"] + "/dados", "authorize": disk["path"] + "/dados"}
    for _ in range(5):
        with pytest.raises(PanelError):
            panel.storage_add(admin, {**body, "password": "errada"})
    with pytest.raises(PanelError) as e:
        panel.storage_add(admin, {**body, "password": ADMIN_PW})
    assert e.value.status == 429


def test_docker_failure_does_not_register_the_place(panel, admin, disk, engine, locked, monkeypatch):
    path = disk["path"] + "/dados"
    body = {"name": "novo", "path": path, "authorize": path, "password": ADMIN_PW}
    monkeypatch.setattr(type(engine), "create_folder", lambda *a: (True, ""))          # Docker Desktop: diz que criou, mas foi em outro lugar
    with pytest.raises(PanelError) as e:
        panel.storage_add(admin, body)
    assert "não apareceu" in str(e.value) and not panel.storage_locations()


def test_links_to_system_folders_and_other_programs_areas_are_refused(panel, admin, disk):
    os.symlink("/etc", disk["path"] + "/atalho")
    for path in (disk["path"] + "/atalho", disk["path"] + "/atalho/novo", "/var/lib/pasta-nova-opsteira"):
        with pytest.raises(PanelError):
            panel.storage_check(admin, path)
    open(disk["path"] + "/arquivo", "w").close()
    with pytest.raises(PanelError) as e:
        panel.storage_check(admin, disk["path"] + "/arquivo")
    assert "arquivo" in str(e.value)


def test_registered_folder_that_vanished_can_be_created_again(panel, admin, disk):
    path = disk["path"] + "/dados"
    lid = panel.storage_add(admin, {"name": "novo", "path": path})
    os.rmdir(path)
    row = panel.storage_locations()[0]
    assert row["missing"] and not row["ok"]
    panel.storage_create_folder(admin, lid, {})
    assert panel.storage_locations()[0]["ok"]
    os.rmdir(path)
    disk["mounts"].write_text("/dev/sda1 / ext4 rw 0 0\n")                            # agora foi o disco que saiu: não cria no disco errado
    assert not panel.storage_locations()[0]["missing"]
    with pytest.raises(PanelError) as e:
        panel.storage_create_folder(admin, lid, {})
    assert e.value.status == 409 and not os.path.exists(path)


def test_only_admin_checks_or_creates_folders(panel, admin, disk):
    panel.create_user(admin, "dev1", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Senha-Dev-12345")[0])
    for call in (lambda: panel.storage_check(dev, disk["path"]), lambda: panel.storage_create_folder(dev, 1, {})):
        with pytest.raises(PanelError) as e:
            call()
        assert e.value.status == 403
