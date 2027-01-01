"""Folha de recuperação: um texto que a pessoa guarda fora do servidor e que basta, sozinho, para restaurar tudo em uma máquina nova."""
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from .crypt import CryptError
from .stores import StoreError

FIELDS = [("kind", "Tipo"), ("endpoint", "Endereço"), ("region", "Região"), ("bucket", "Bucket"), ("prefix", "Pasta no bucket"), ("access_key", "Chave de acesso"), ("secret", "Chave secreta"),
          ("host", "Servidor"), ("ssh_user", "Usuário SSH"), ("ssh_port", "Porta SSH"), ("path", "Pasta"), ("passphrase", "Senha da cópia")]
TITLE = "Opsteira: folha de recuperação"
HELP = """Guarde esta folha FORA do servidor: em um gerenciador de senhas ou impressa em lugar seguro.
Quem tem esta folha consegue abrir as cópias. Sem ela, ninguém consegue, nem quem fez a Opsteira.

Para restaurar em uma máquina nova:
  1. Instale a Opsteira (docs/INSTALACAO.md) e pare o painel: sudo systemctl stop opsteira-panel, ou Ctrl+C se ele roda no terminal.
  2. Copie esta folha para a máquina e, na pasta da Opsteira, com o usuário que roda o painel, rode:
       python3 -m panel offsite-restore folha-de-recuperacao.txt
  3. Ligue o painel e entre com o usuário e a senha de antes.
     Em Backups, clique em Reconstruir nesta máquina.
  4. Apague a folha da máquina.
"""


def write(c, secret, passphrase, server=None) -> str:
    values = {**c, **(server or {}), "secret": secret, "passphrase": passphrase}
    return f"{TITLE}\n{'=' * len(TITLE)}\n\n{HELP}\n" + "".join(f"{label}: {values[key]}\n" for key, label in FIELDS if values.get(key) not in (None, ""))


def read(text) -> dict[str, Any]:
    labels, out = {label: key for key, label in FIELDS}, {}
    for line in text.splitlines():
        label, found, value = line.partition(":")
        if found and label.strip() in labels:
            out[labels[label.strip()]] = value.strip()
    if out.get("kind") not in ("s3", "server", "folder") or not out.get("passphrase"):
        raise ValueError("este arquivo não é uma folha de recuperação da Opsteira")
    return {"region": "", "prefix": "", "secret": "", **out}


def restore(cfg, text, restore_panel_file, say=print) -> int:
    """Em uma máquina nova: traz o banco do painel, a pasta dele com a chave mestra e o último backup de cada banco e volume."""
    from . import download, make_store, newest_of_each
    c = read(text)
    store, passphrase = make_store(c, c["secret"], c), c["passphrase"]
    newest = newest_of_each(store.files())
    panel = next((f for item, f in newest.items() if item.startswith("panel-")), None)
    if not panel:
        raise ValueError("não encontrei backup do painel neste lugar. Confira o bucket e a pasta na folha")
    cfg.ensure_dirs()
    name = panel["name"].removesuffix(".ops")
    folder = name.replace("panel-", "pasta-", 1).replace(".sqlite.gz", ".tar.gz")
    with tempfile.TemporaryDirectory(dir=cfg.data_dir, prefix="restaurando-") as tmp:
        say(f"painel: {name}")
        download(store, name, Path(tmp) / name, passphrase)
        download(store, folder, Path(tmp) / folder, passphrase)
        saved = restore_panel_file(cfg, Path(tmp) / name)
        if saved:
            say(f"  o banco que estava aqui foi guardado em {saved}")
        key = cfg.data_dir / "master.key"
        if key.exists():
            key.rename(key.with_name(f"master.key.antes-{int(key.stat().st_mtime)}"))
        filtered: Any = {"filter": "data"}
        with tarfile.open(Path(tmp) / folder) as tar:
            tar.extractall(cfg.data_dir, **(filtered if hasattr(tarfile, "data_filter") else {}))        # nosec B202 - o arquivo foi feito por nós e a cifra confere que ninguém mexeu
        key.chmod(0o600)
    failed = 0
    for item, f in sorted(newest.items()):
        if item.startswith("pasta-"):
            continue
        name = f["name"].removesuffix(".ops")
        if (cfg.backups_dir / name).exists():
            say(f"{item}: {name} já está aqui")
            continue
        try:
            say(f"{item}: {name}")
            download(store, name, cfg.backups_dir / name, passphrase)
        except (StoreError, CryptError, OSError) as e:       # um arquivo com problema não impede os outros
            failed += 1
            say(f"  FALHOU: {e}")
    return failed


def main(cfg, args, restore_panel_file) -> int:
    if len(args) != 1:
        print("uso: python3 -m panel offsite-restore folha-de-recuperacao.txt   (com o painel parado; a folha é baixada em Backups)", file=sys.stderr)
        return 2
    try:
        failed = restore(cfg, Path(args[0]).read_text(encoding="utf-8"), restore_panel_file)
    except (OSError, ValueError, StoreError, CryptError) as e:
        print(f"não consegui restaurar: {e}", file=sys.stderr)
        return 1
    print("\nPronto. Ligue o painel, entre com o usuário e a senha de antes e use Reconstruir nesta máquina, em Backups (ou rode: python3 -m panel rebuild).")
    return 1 if failed else 0
