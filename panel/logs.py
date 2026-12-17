"""Logs do próprio painel: panel.log (erros e eventos) e access.log (uma linha por requisição), com rotação e permissão 0600."""
import logging
import logging.handlers
import os
from pathlib import Path

_cache = {}


def get_logger(dir_path, name):
    key = (str(dir_path), name)
    if key in _cache:
        return _cache[key]
    lg = logging.getLogger(f"terabits.{name}.{len(_cache)}")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    try:
        Path(dir_path).mkdir(parents=True, exist_ok=True)
        f = Path(dir_path) / f"{name}.log"
        h = logging.handlers.RotatingFileHandler(f, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(h)
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    except OSError:
        lg.addHandler(logging.NullHandler())
    _cache[key] = lg
    return lg
