"""Arquivos de um volume com Docker de verdade: o dono, o que já existe, um atalho para fora e um nome estranho."""
from conftest import docker

from panel.engine import DockerEngine


def test_list_read_and_write_in_a_real_volume(tag, tmp_path):
    e, vol = DockerEngine(), f"tb-vol-{tag}-dados"
    docker("run", "--rm", "-v", f"{vol}:/data", "alpine:3.20", "sh", "-c",
           "mkdir /data/sub '/data/com espaço'; echo um > /data/a.txt; chown 1000:1000 /data/a.txt /data/sub; chmod 600 /data/a.txt; ln -s /etc /data/fora; touch \"/data/quebra\nlinha\" '/data/$(touch x)'; mkfifo /data/fila")
    assert {x["name"]: (x["dir"], x["link"]) for x in e.folder_list(vol, "")} == {
        "a.txt": (False, False), "sub": (True, False), "com espaço": (True, False), "fora": (False, True), "$(touch x)": (False, False), "fila": (False, False)}
    assert e.folder_list(vol, "nada") is None and e.path_size(vol, "nada") is None and e.path_size(vol, "fila") is None and e.path_size(vol, "sub")[1] and not e.path_size(vol, "a.txt")[1]
    out, new = tmp_path / "saida", tmp_path / "novo"
    assert e.path_read(vol, "a.txt", str(out))[0] and out.read_text() == "um\n"
    assert e.path_read(vol, "", str(out))[0] and out.read_bytes()[:2] == b"\x1f\x8b"
    # o atalho abre o /etc do container descartável, nunca o do servidor
    assert e.path_read(vol, "fora/hostname", str(out))[0] and out.read_text().strip() != docker("info", "-f", "{{.Name}}")
    new.write_text("dois")
    assert e.path_write(vol, "", "a.txt", str(new)) == (False, "já existe um arquivo com esse nome")
    assert e.path_write(vol, "", "sub", str(new), True) == (False, "já existe uma pasta com esse nome")
    assert e.path_write(vol, "nada", "x", str(new)) == (False, "a pasta ou o arquivo não existe mais")
    assert e.path_write(vol, "", "a.txt", str(new), True) == (True, "") and e.path_write(vol, "sub", "-rf $(id)", str(new)) == (True, "")
    look = docker("run", "--rm", "-v", f"{vol}:/data:ro", "alpine:3.20", "sh", "-c", "cd /data; cat a.txt; echo; stat -c '%u %a %n' a.txt 'sub/-rf $(id)'; ls -A . sub | grep -c envio")
    assert look.splitlines() == ["dois", "1000 600 a.txt", "1000 644 sub/-rf $(id)", "0"]
