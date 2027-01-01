"""O que a página de um banco pergunta a ele: tamanho, tabelas, uma consulta e a troca da senha. Aqui ficam só os comandos e a leitura das respostas.

A consulta usa uma conta própria, que o banco só deixa ler. Filtrar o texto não bastaria; ele é filtrado para o erro ser fácil de entender e
porque os programas de linha de comando (psql, mysql) têm comandos próprios, que rodam no container."""
import csv
import hashlib
import io
import json
import re
import shlex
from typing import Any

from . import legacy
from .dbengines import _MARIA, _MONGO_READY, mongo_js

READER = "opsteira_leitura"
MAX_ROWS = 200
MAX_CELL = 2000
MAX_QUERY = 20_000
SECONDS = 15
NULL = "\u2400"
SQL = ("postgres", "mysql", "mariadb")
FIRST = {"postgres": ("select", "with", "values", "table", "show", "explain"), "mysql": ("select", "with", "values", "table", "show", "explain", "describe", "desc")}
FIRST["mariadb"] = FIRST["mysql"]
REDIS_READS = {"get", "mget", "strlen", "getrange", "exists", "type", "ttl", "pttl", "object", "memory", "hget", "hmget", "hgetall", "hkeys", "hvals", "hlen", "hexists", "hscan", "lrange", "llen", "lindex",
               "smembers", "scard", "sismember", "sscan", "srandmember", "zrange", "zrevrange", "zrangebyscore", "zcard", "zscore", "zrank", "zcount", "zscan", "xrange", "xrevrange", "xlen", "xinfo",
               "scan", "keys", "randomkey", "dbsize", "info", "getbit", "bitcount", "pfcount", "geopos", "geodist"}


class BadQuery(ValueError):
    """A consulta não pode ser feita; o texto do erro é para a pessoa."""


def reader_password(password) -> str:
    """Senha da conta que só lê, sempre a mesma para a mesma senha do banco."""
    return hashlib.sha256(f"{READER}:{password}".encode()).hexdigest()[:40]


# ------------------------------------------------------------------ o texto da consulta
def one_statement(text, engine) -> str:
    """O comando sem comentários e sem o ponto e vírgula do fim. Recusa o que não é uma leitura única."""
    escapes, out, i, quote = engine != "postgres", [], 0, ""
    if len(text) > MAX_QUERY:
        raise BadQuery("consulta grande demais")
    while i < len(text):
        c, two = text[i], text[i:i + 2]
        if quote:
            if escapes and c == "\\" and quote != "`":
                out.append(two)
                i += 2
                continue
            if c == quote:
                quote = ""
            out.append(c)
        elif c in "'\"`":
            quote = c
            out.append(c)
        elif two == "--" or c == "#" and escapes:
            i = (text + "\n").index("\n", i)
            out.append(" ")
        elif two == "/*":
            end = text.find("*/", i + 2)
            if end < 0:
                raise BadQuery("falta fechar um comentário (*/)")
            i = end + 1
            out.append(" ")
        elif c == "\\":
            raise BadQuery("a barra invertida só pode aparecer dentro de aspas")
        elif c == ";":
            if text[i + 1:].strip():
                raise BadQuery("faça uma consulta por vez")
        else:
            out.append(" " if c in "\r\n\t" else c)
        i += 1
    if quote:
        raise BadQuery("falta fechar uma aspa")
    sql = "".join(out).strip()
    if not sql:
        raise BadQuery("escreva uma consulta")
    word = re.match(r"\(*\s*(\w*)", sql)[1].lower()      # type: ignore[index]  # sempre casa
    if word not in FIRST[engine]:
        raise BadQuery("esta tela só lê: comece com SELECT. Para mudar os dados, use a aplicação ou um programa de banco")
    return sql


def redis_command(text) -> list[Any]:
    try:
        parts = shlex.split(text)
    except ValueError:
        raise BadQuery("falta fechar uma aspa") from None
    if not parts or len(text) > MAX_QUERY:
        raise BadQuery("escreva um comando, como GET chave")
    if parts[0].lower() not in REDIS_READS:
        raise BadQuery("esta tela só lê: use comandos como GET, HGETALL, LRANGE, SMEMBERS, ZRANGE, TTL ou SCAN")
    return ["timeout", str(SECONDS), "redis-cli", *parts]


def mongo_filter(text):
    """O filtro do MongoDB em JSON. O que executa código no servidor fica de fora."""
    try:
        found = json.loads(text or "{}")
    except ValueError:
        raise BadQuery('o filtro precisa ser JSON, como {"cidade": "Recife"}') from None
    if not isinstance(found, dict) or len(text) > MAX_QUERY:
        raise BadQuery("o filtro precisa ser um objeto, entre chaves")
    if re.search(r'"\$(where|function|accumulator|expr)"', json.dumps(found)):
        raise BadQuery("$where, $function, $accumulator e $expr não funcionam nesta tela")
    return found


# ------------------------------------------------------------------ comandos (programa, entrada)
def _ident(name) -> str:
    return '"' + name.replace('"', '""') + '"'


def _tick(name) -> str:
    return "`" + name.replace("`", "``") + "`"


def _text(value) -> str:
    return "'" + value.replace("'", "''") + "'"


def _psql(user, d, *more) -> list[Any]:
    return ["timeout", str(SECONDS + 5), "psql", "-X", "-U", user, "-d", d["db_name"], "-v", "ON_ERROR_STOP=1", *more]


def _mysql(d, *more) -> list[Any]:
    pw = _MARIA if d["engine"] == "mariadb" else 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
    return ["sh", "-c", pw + 'exec timeout 60 "$(command -v mariadb || command -v mysql)" --default-character-set=utf8mb4 -uroot "$@"', "sh", *more]


def _mongosh(script) -> list[Any]:
    return mongo_js(script, SECONDS + 5)


MONGO_LOGIN = re.search(r"const e = .*?p\); ", _MONGO_READY, re.S)[0]      # type: ignore[index]


def prepare_reader(d):
    """Cria a conta que só lê, ou acerta a que já existe. Devolve None nos bancos em que a leitura é garantida pelo comando."""
    name, pw = d["db_name"], reader_password(d["db_password"])
    if d["engine"] == "postgres":
        renamed = "".join(f"IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{old}') AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{READER}') THEN ALTER ROLE {old} RENAME TO {READER}; END IF; " for old in legacy.DB_READERS)
        return _psql(d["db_user"], d, "-q"), f"""DO $$ BEGIN {renamed}IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{READER}') THEN CREATE ROLE {READER} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF; END $$;
GRANT pg_read_all_data TO {READER};
GRANT CONNECT ON DATABASE {_ident(name)} TO {READER};
ALTER ROLE {READER} SET default_transaction_read_only = on;
ALTER ROLE {READER} SET statement_timeout = '{SECONDS}s';
"""
    if d["engine"] in SQL:
        who = f"'{READER}'@'localhost'"
        gone = "".join(f"DROP USER IF EXISTS '{old}'@'localhost'; " for old in legacy.DB_READERS)
        return _mysql(d), f"{gone}CREATE USER IF NOT EXISTS {who} IDENTIFIED BY '{pw}'; ALTER USER {who} IDENTIFIED BY '{pw}'; GRANT SELECT, SHOW VIEW ON {_tick(name).replace('_', chr(92) + '_')}.* TO {who};"
    return None


def query_command(d, sql):
    """(comando, entrada) de uma consulta SQL já conferida."""
    if d["engine"] == "postgres":
        return _psql(READER, d, "--csv", "-P", f"null={NULL}", "-c", sql), None
    # a senha vai pela entrada: na linha de comando ela apareceria na lista de processos
    run = 'IFS= read -r MYSQL_PWD; export MYSQL_PWD; exec timeout "$1" "$(command -v mariadb || command -v mysql)" -u"$2" --default-character-set=utf8mb4 --batch --quick "$3" -e "$4" </dev/null'
    return ["sh", "-c", run, "sh", str(SECONDS), READER, d["db_name"], sql], reader_password(d["db_password"]) + "\n"


def rows_command(d, table, schema=""):
    """As primeiras linhas de uma tabela."""
    if d["engine"] == "mongo":
        return find_command(d, table, {})
    if d["engine"] == "postgres":
        return query_command(d, f"SELECT * FROM {_ident(schema or 'public')}.{_ident(table)} LIMIT {MAX_ROWS}")
    return query_command(d, f"SELECT * FROM {_tick(table)} LIMIT {MAX_ROWS}")


def find_command(d, collection, wanted) -> tuple[list[Any], None]:
    lit = lambda v: json.dumps(v).replace("<", "\\u003c")  # noqa: E731
    return _mongosh(MONGO_LOGIN + f"print(EJSON.stringify(db.getSiblingDB({lit(d['db_name'])}).getCollection({lit(collection)}).find(EJSON.parse({lit(json.dumps(wanted))})).maxTimeMS({SECONDS * 1000}).limit({MAX_ROWS}).toArray()))"), None


def usage_command(d):
    """Tamanho, conexões, versão e tabelas, em uma pergunta só. O `jsonb` do PostgreSQL deixa a resposta em uma linha; o `json` quebra a cada tabela."""
    if d["engine"] == "postgres":
        return _psql(d["db_user"], d, "-qAt"), """SELECT json_build_object('version', current_setting('server_version'), 'bytes', pg_database_size(current_database()),
 'connections', (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()), 'max_connections', current_setting('max_connections')::int,
 'tables', (SELECT coalesce(json_agg(t), '[]') FROM (SELECT n.nspname AS schema, c.relname AS name, greatest(s.n_live_tup, c.reltuples::bigint, 0) AS rows, pg_total_relation_size(c.oid) AS bytes
  FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_stat_user_tables s ON s.relid=c.oid
  WHERE c.relkind IN ('r','p','m') AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 4 DESC LIMIT 500) t))::jsonb;"""
    if d["engine"] in SQL:
        return _mysql(d, "-N", "-B", "--raw"), f"""SELECT CONCAT('v\t', VERSION()); SELECT CONCAT('c\t', COUNT(*)) FROM information_schema.processlist WHERE db={_text(d['db_name'])}; SELECT CONCAT('m\t', @@max_connections);
SELECT 't', HEX(table_name), COALESCE(table_rows,0), COALESCE(data_length+index_length,0) FROM information_schema.tables WHERE table_schema={_text(d['db_name'])} AND table_type='BASE TABLE' ORDER BY 4 DESC LIMIT 500;"""
    if d["engine"] == "mongo":
        return _mongosh(MONGO_LOGIN + f"""const b = db.getSiblingDB({json.dumps(d['db_name'])}), st = b.stats(), c = db.serverStatus().connections; print(JSON.stringify({{version: db.version(), bytes: Number(st.storageSize) + Number(st.indexSize), connections: Number(c.current),
 max_connections: Number(c.current) + Number(c.available), tables: b.getCollectionInfos({{type: 'collection'}}).map(i => {{ const s = b.getCollection(i.name).stats(); return {{schema: '', name: i.name, rows: Number(s.count), bytes: Number(s.storageSize) + Number(s.totalIndexSize)}} }}).sort((x, y) => y.bytes - x.bytes).slice(0, 500)}}))"""), None
    return ["sh", "-c", 'redis-cli INFO; echo "#chaves"; redis-cli --scan | head -200 | while IFS= read -r k; do printf "%s\\t" "$(redis-cli TYPE "$k")"; printf "%s\\t" "$(redis-cli MEMORY USAGE "$k")"; printf "%s\\n" "$k"; done'], None


def password_command(d, new, root):
    """Troca a senha dentro do banco. `root`: a conta de administrador usa a mesma senha e troca junto. A senha vai pela entrada."""
    if d["engine"] == "postgres":
        return _psql(d["db_user"], d, "-q"), f"ALTER ROLE {_ident(d['db_user'])} WITH PASSWORD {_text(new)};\n"
    if d["engine"] in SQL:
        users = {d["db_user"], "root"} if root else {d["db_user"]}
        return _mysql(d), "".join(f"ALTER USER IF EXISTS {_text(u)}@'{h}' IDENTIFIED BY {_text(new)};\n" for u in sorted(users) for h in ("%", "localhost"))
    if d["engine"] == "mongo":
        script = MONGO_LOGIN + f"db.getSiblingDB('admin').changeUserPassword({json.dumps(d['db_user'])}, e.OPSTEIRA_NOVA)"
        return mongo_js(script, before="IFS= read -r OPSTEIRA_NOVA; export OPSTEIRA_NOVA; "), new + "\n"
    return ["redis-cli", "SAVE"], None                   # a senha do Redis é uma opção de partida: basta guardar os dados e recriar o container


# ------------------------------------------------------------------ respostas
def _cell(v):
    return v if v is None or not isinstance(v, str) or len(v) <= MAX_CELL else v[:MAX_CELL] + "…"


_ESCAPES = {"\\t": "\t", "\\n": "\n", "\\0": "\0", "\\\\": "\\"}


def read_rows(engine, out) -> dict[str, Any]:
    """{columns, rows, more} de uma consulta; `more` diz que havia mais do que cabe na tela."""
    if engine == "mongo":
        docs = json.loads(out.strip().splitlines()[-1]) if out.strip() else []
        cols = list(dict.fromkeys(k for doc in docs for k in doc))[:60]
        flat = lambda v: v if v is None or isinstance(v, str) else next(iter(v.values())) if isinstance(v, dict) and len(v) == 1 and next(iter(v)).startswith("$") and isinstance(next(iter(v.values())), str) else json.dumps(v, ensure_ascii=False)  # noqa: E731
        return {"columns": cols, "rows": [[_cell(flat(doc.get(c))) for c in cols] for doc in docs], "more": len(docs) >= MAX_ROWS}
    if engine == "redis":
        lines = out.splitlines()
        return {"columns": ["Resposta"], "rows": [[_cell(x)] for x in lines[:MAX_ROWS]], "more": len(lines) > MAX_ROWS}
    if engine == "postgres":
        csv.field_size_limit(1 << 26)
        rows = [[None if v == NULL else v for v in row] for row in csv.reader(io.StringIO(out))]
    else:
        clean = lambda v: None if v == "NULL" else re.sub(r"\\[tn0\\]", lambda m: _ESCAPES[m[0]], v)  # noqa: E731
        rows = [[clean(v) for v in line.split("\t")] for line in out.split("\n") if line]
    head = rows.pop(0) if rows else []
    return {"columns": head, "rows": [[_cell(v) for v in r] for r in rows[:MAX_ROWS]], "more": len(rows) > MAX_ROWS}


def read_usage(engine, out):
    """{version, bytes, connections, max_connections, tables: [{schema, name, rows, bytes}]}"""
    if engine in ("postgres", "mongo"):
        return json.loads(next(x for x in reversed(out.strip().splitlines()) if x.startswith("{")))
    if engine == "redis":
        info, _, keys = out.partition("#chaves\n")
        facts = dict(x.split(":", 1) for x in info.splitlines() if ":" in x)
        kinds = [x.split("\t", 2) for x in keys.splitlines()]
        return {"version": facts.get("redis_version", "").strip(), "bytes": int(facts.get("used_memory", 0)), "connections": max(0, int(facts.get("connected_clients", 1)) - 1), "max_connections": int(facts.get("maxclients", 0)),
                "tables": [{"schema": k[0], "name": k[2], "rows": None, "bytes": int(k[1]) if k[1].isdigit() else 0} for k in kinds if len(k) == 3], "total": sum(int(m[1]) for m in re.finditer(r"^db\d+:keys=(\d+)", info, re.M))}
    got, tables = {}, []
    for line in out.splitlines():
        kind, _, rest = line.partition("\t")
        if kind == "t":
            name, rows, size = rest.split("\t")
            tables.append({"schema": "", "name": bytes.fromhex(name).decode(errors="replace"), "rows": int(rows), "bytes": int(size)})
        elif kind in "vcm":
            got[kind] = rest
    return {"version": got.get("v", ""), "bytes": sum(t["bytes"] for t in tables), "connections": int(got.get("c", 0)), "max_connections": int(got.get("m", 0)), "tables": tables}


def said(out) -> str:
    """O motivo do banco, em uma linha e sem o que é do programa."""
    lines = [x.strip() for x in out.splitlines() if x.strip() and "Using a password" not in x]
    text = next((x for x in lines if re.search(r"ERROR|Error|error", x)), lines[-1] if lines else "o banco não respondeu")
    return re.sub(r"^(psql:.*?: |ERROR \d+ \(\w+\)( at line \d+)?: |Mongo\w*Error: |\(error\) )", "", text).replace("ERROR:", "").strip()[:400]
