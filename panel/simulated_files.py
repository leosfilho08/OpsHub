"""Arquivos das pastas no motor simulado: são pastas de verdade, as dos serviços onde já estão e as dos volumes em um lugar temporário."""
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from .enginefiles import MAX_ITEMS, WHY
from .part import Part


class SimulatedFilesMixin(Part):
    def _folder_of(self, src):
        if str(src).startswith("/"):
            return Path(src)
        made = self.shared.setdefault("volume_dirs", {})
        key = (self.name, src)
        if key not in made:
            made[key] = Path(tempfile.mkdtemp(prefix="opsteira-volume-"))
            if self.volumes.get(src):
                (made[key] / "dados.txt").write_text(self.volumes[src])
        return made[key]

    def folder_list(self, src, path) -> list[dict[str, Any]] | None:
        at = self._folder_of(src) / path
        if not at.is_dir():
            return None
        rows = [(x, x.lstat()) for x in sorted(at.iterdir())[:MAX_ITEMS + 1]]
        return [{"name": x.name, "dir": x.is_dir() and not x.is_symlink(), "link": x.is_symlink(), "size": st.st_size, "at": int(st.st_mtime)} for x, st in rows]

    def path_size(self, src, path) -> tuple[Any, bool] | None:
        at = self._folder_of(src) / path
        return None if not at.exists() else (sum(f.stat().st_size for f in at.rglob("*") if f.is_file()), True) if at.is_dir() else (at.stat().st_size, False)

    def path_read(self, src, path, dest) -> tuple[bool, str]:
        at = self._folder_of(src) / path
        if at.is_dir():
            with tarfile.open(dest, "w:gz") as tar:
                tar.add(at, ".")
        else:
            shutil.copyfile(at, dest)
        return True, ""

    def path_write(self, src, folder, name, origin, replace=False) -> tuple[bool, Any]:
        at = self._folder_of(src) / folder
        code = 3 if not at.is_dir() else 4 if (at / name).is_dir() else 5 if (at / name).exists() and not replace else 0
        if not code:
            shutil.copyfile(origin, at / name)
            self.history.append(("path_write", src, os.path.join(folder, name)))
        return not code, WHY.get(code, "")
