"""Trazer um banco de fora: reconhece o arquivo e deixa só o que serve para entrar no banco criado pelo painel.

Um arquivo de outro servidor cita donos, permissões e nomes de banco que não existem aqui. Essas linhas saem; o resto passa sem mudança."""
import gzip
import json
import re

from . import dbengines
from .dbengines import _MARIA
from .dbquery import MONGO_LOGIN

KINDS = {"postgres": ".sql, .sql.gz ou .dump (pg_dump)", "mysql": ".sql ou .sql.gz (mysqldump)", "mariadb": ".sql ou .sql.gz (mariadb-dump ou mysqldump)", "mongo": ".archive ou .archive.gz (mongodump --archive)", "redis": ".rdb"}
_PG_OUT = re.compile(rb"^(ALTER [^;]* OWNER TO [^;]+;|(GRANT|REVOKE) .+;|ALTER DEFAULT PRIVILEGES .+;|(CREATE|DROP|ALTER) DATABASE .+;|\\connect .*|SET (SESSION AUTHORIZATION|ROLE|transaction_timeout)\b.*;|\\(un)?restrict .*)$")
_PG_COPY = re.compile(rb"^COPY .* FROM stdin;$", re.I)
_MY_OUT = re.compile(rb"^(CREATE DATABASE .*;|/\*!\d+ DROP DATABASE .*;|DROP DATABASE .*;|USE `.*`;|/\*!999999\\- .*|/\*M!999999\\- .*|SET @@GLOBAL\.GTID_PURGED.*;)$", re.I)
_DEFINER = re.compile(rb"DEFINER=`[^`]*`@`[^`]*`")


class BadFile(ValueError):
    """O arquivo não serve; o texto do erro é para a pessoa."""


def _open(path):
    with open(path, "rb") as f:
        packed = f.read(2) == b"\x1f\x8b"
    return gzip.open(path, "rb") if packed else open(path, "rb")


def recognize(path):
    """(motor, formato) do arquivo; motor "" para um SQL que não diz de qual banco saiu."""
    try:
        with _open(path) as f:
            head = f.read(4000)
    except (OSError, EOFError):
        raise BadFile("o arquivo está incompleto ou estragado") from None
    if head.startswith(b"PGDMP"):
        return "postgres", "dump"
    if head.startswith(b"REDIS"):
        return "redis", "rdb"
    if head.startswith(b"\x6d\xe2\x99\x81"):
        return "mongo", "archive"
    if head[257:262] == b"ustar":
        raise BadFile("este arquivo é uma pasta compactada (.tar). Envie o arquivo do banco que está dentro dela")
    if head.startswith(b"PK"):
        raise BadFile("este arquivo é um .zip. Extraia e envie o arquivo do banco que está dentro dele")
    if b"PostgreSQL database cluster dump" in head:
        raise BadFile("este arquivo traz o servidor inteiro (pg_dumpall). Exporte um banco só, com pg_dump")
    for mark, engine in ((b"PostgreSQL database dump", "postgres"), (b"MariaDB dump", "mariadb"), (b"MySQL dump", "mysql")):
        if mark in head:
            return engine, "sql"
    if b"\0" in head or not head.strip():
        raise BadFile("não reconheci este arquivo como uma cópia de banco")
    return "", "sql"


def check(engine, path):
    """O formato do arquivo, conferindo se ele é do mesmo tipo de banco."""
    made, form = recognize(path)
    family = {"mariadb": "mysql"}
    if made and family.get(made, made) != family.get(engine, engine) or form != "sql" and made != engine:
        raise BadFile(f"este arquivo é de {dbengines.engine_label(made)}, e o banco é {dbengines.engine_label(engine)}")
    if form == "sql" and engine in ("mongo", "redis"):
        raise BadFile(f"este arquivo é SQL, e o banco é {dbengines.engine_label(engine)}. Ele aceita {KINDS[engine]}")
    return form


def _postgres(source, dest) -> None:
    copying = False
    for line in source:
        bare = line.rstrip(b"\r\n")
        if copying:
            copying = bare != b"\\."
        elif _PG_OUT.match(bare):
            continue
        else:
            copying = bool(_PG_COPY.match(bare))
        dest.write(line)


def _mysql(source, dest, engine) -> None:
    names = set()
    for line in source:
        data = line.startswith((b"INSERT", b"(", b"REPLACE"))
        if not data and len(line) < 4000:
            bare = line.rstrip(b"\r\n")
            used = re.match(rb"USE `(.*)`;$", bare)
            if used and not names.issuperset({used[1]}):
                names.add(used[1])
                if len(names) > 1:
                    raise BadFile("este arquivo traz mais de um banco. Exporte um por vez")
            if _MY_OUT.match(bare):
                continue
            line = _DEFINER.sub(b"", line)
            if engine == "mariadb":
                line = line.replace(b"utf8mb4_0900_ai_ci", b"utf8mb4_unicode_ci")
        dest.write(line)


def prepare(engine, form, path, dest) -> None:
    """Escreve em `dest`, compactado, o que vai entrar no banco. O .rdb do Redis fica como veio, só que descompactado."""
    try:
        with _open(path) as source, (open(dest, "wb") if form == "rdb" else gzip.open(dest, "wb", 4)) as out:
            if form == "sql" and engine == "postgres":
                _postgres(source, out)
            elif form == "sql":
                _mysql(source, out, engine)
            else:
                while piece := source.read(1 << 20):
                    out.write(piece)
    except (OSError, EOFError) as e:
        if getattr(e, "errno", None):
            raise
        raise BadFile("o arquivo está incompleto ou estragado") from None


def clear_command(d):
    """Esvazia o banco antes: sem isto, uma tabela que só existia aqui ficaria misturada com as do arquivo. PostgreSQL e Redis já trocam tudo."""
    if d["engine"] in ("mysql", "mariadb"):
        pw = _MARIA if d["engine"] == "mariadb" else 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
        name = "`" + d["db_name"].replace("`", "``") + "`"
        return ["sh", "-c", pw + 'exec "$(command -v mariadb || command -v mysql)" -uroot -e "$1"', "sh", f"DROP DATABASE IF EXISTS {name}; CREATE DATABASE {name}"]
    if d["engine"] == "mongo":
        return dbengines.mongo_js(MONGO_LOGIN + f"db.getSiblingDB({json.dumps(d['db_name'])}).dropDatabase()")
    return None


def load_command(d, form, rename=None):
    """O comando que recebe o arquivo preparado, já descompactado, pela entrada."""
    if form == "dump":
        whole = dbengines._PG_RESTORE.replace('psql -U "$U" -d "$NEW" -v ON_ERROR_STOP=1 -q -o /dev/null || undo', 'pg_restore -U "$U" -d "$NEW" --no-owner --no-privileges --exit-on-error || undo')
        return ["sh", "-c", whole, "sh", d["db_user"], d["db_name"]]
    if d["engine"] in ("mysql", "mariadb"):
        pw = _MARIA if d["engine"] == "mariadb" else 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
        return ["sh", "-c", pw + 'exec "$(command -v mariadb || command -v mysql)" --default-character-set=utf8mb4 -uroot "$1"', "sh", d["db_name"]]
    return dbengines.restore_command(d, rename)
