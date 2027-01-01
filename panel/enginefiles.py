"""Ver, tirar e pôr arquivos em um volume ou pasta do servidor.

Tudo roda em um container descartável, sem rede, que só enxerga a pasta pedida: um atalho dentro dela para /etc abre o /etc do container, não o
do servidor. O caminho vai como argumento, nunca dentro do texto do comando."""
import re
from typing import Any

from .part import Part

MAX_ITEMS = 1000

LIST = r"""cd -- "$1" 2>/dev/null || exit 3
find . -mindepth 1 -maxdepth 1 ! -name '*
*' -exec stat -c '%f|%s|%Y|%n' {} + | head -n """ + str(MAX_ITEMS + 1)
SIZE = '[ -e "$1" ] || exit 3; du -sk -- "$1"; if [ -d "$1" ]; then echo pasta; elif [ -f "$1" ]; then echo arquivo; fi'
READ = 'if [ -d "$1" ]; then exec tar czf - -C "$1" .; else exec cat -- "$1"; fi'
# o arquivo só ganha o nome certo depois de chegar inteiro, e fica com o dono do que substituiu ou da pasta
WRITE = r"""cd -- "$1" || exit 3
[ -d "$2" ] && exit 4
[ -e "$2" ] && [ "$3" != sim ] && exit 5
like=.; [ -e "$2" ] && like=$2
part=".opsteira-envio-$$"
trap 'rm -f -- "$part"' EXIT
cat > "$part" && chown "$(stat -c %u:%g -- "$like")" "$part" && chmod "$([ "$like" = . ] && echo 644 || stat -c %a -- "$like")" "$part" && mv -f -- "$part" "$2" """
WHY = {3: "a pasta ou o arquivo não existe mais", 4: "já existe uma pasta com esse nome", 5: "já existe um arquivo com esse nome"}


def _at(path) -> str:
    return "/data/" + path if path else "/data"


class FilesMixin(Part):
    def folder_list(self, src, path) -> list[dict[str, Any]] | None:
        """[{name, dir, link, size, at}] ou None se a pasta não existe; até MAX_ITEMS + 1."""
        rc, out = self._run(["run", "--rm", "--network", "none", *self._mount_args(src, "/data", True), "--entrypoint", "sh", "alpine:3.20", "-c", LIST, "sh", _at(path)], timeout=120)
        if rc != 0:
            return None
        rows = [m.groups() for m in map(re.compile(r"([0-9a-f]+)\|(\d+)\|(-?\d+)\|\./(.*)$").fullmatch, out.splitlines()) if m]
        return [{"name": name, "dir": int(mode, 16) & 0o170000 == 0o040000, "link": int(mode, 16) & 0o170000 == 0o120000, "size": int(size), "at": int(at)} for mode, size, at, name in rows]

    def path_size(self, src, path) -> tuple[int, bool] | None:
        """(bytes, é pasta?) ou None se não existe."""
        rc, out = self._run(["run", "--rm", "--network", "none", *self._mount_args(src, "/data", True), "--entrypoint", "sh", "alpine:3.20", "-c", SIZE, "sh", _at(path)], timeout=300)
        m = re.search(r"^(\d+)\s[^\n]*\n(pasta|arquivo)\s*$", out, re.M)
        return (int(m[1]) * 1024, m[2] == "pasta") if rc == 0 and m else None

    def path_read(self, src, path, dest) -> tuple[bool, str]:
        """Grava em `dest` o arquivo, ou a pasta compactada em .tar.gz."""
        return self._volume_tar(self._mount_args(src, "/data", True), ["sh", "-c", READ, "sh", _at(path)], stdout=dest)

    def path_write(self, src, folder, name, origin, replace=False) -> tuple[Any, Any]:
        """Põe um arquivo na pasta. (deu certo?, motivo)"""
        script = f"({WRITE}); code=$?; echo \"fim:$code\" >&2; exit $code"
        ok, out = self._volume_tar(self._mount_args(src, "/data"), ["sh", "-c", script, "sh", _at(folder), name, "sim" if replace else "nao"], stdin=origin)
        m = re.search(r"fim:(\d+)$", out)
        return ok, "" if ok else WHY.get(int(m[1]) if m else 0, out)
