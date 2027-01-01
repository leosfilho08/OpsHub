"""O que o painel precisa saber de cada banco de dados: imagem, senha, endereço, backup, restauração e como ver se está pronto.

As senhas nunca vão na linha de comando: os comandos leem as variáveis que o container já tem. Assim eles também servem para um
banco instalado por uma loja do catálogo, em que a senha do administrador é diferente da senha do usuário."""
import gzip
import json
import re
import struct
from typing import Any
from urllib.parse import quote

DB_ENGINES = {
    "postgres": dict(label="PostgreSQL", image="postgres:16-alpine", port=5432, mount="/var/lib/postgresql/data", scheme="postgres", env="DATABASE_URL", ext="sql.gz"),
    "mysql": dict(label="MySQL", image="mysql:8.4", port=3306, mount="/var/lib/mysql", scheme="mysql", env="DATABASE_URL", ext="sql.gz"),
    "mariadb": dict(label="MariaDB", image="mariadb:11", port=3306, mount="/var/lib/mysql", scheme="mysql", env="DATABASE_URL", ext="sql.gz"),
    "mongo": dict(label="MongoDB", image="mongo:7", port=27017, mount="/data/db", scheme="mongodb", env="MONGODB_URI", ext="archive.gz"),
    "redis": dict(label="Redis", image="redis:7-alpine", port=6379, mount="/data", scheme="redis", env="REDIS_URL", ext="rdb"),
}
MONGO_NO_AVX = "mongo:4.4"      # a última que liga em um processador sem AVX
# A primeira é a sugerida. Trocar a versão de um banco que já existe exige exportar e importar: os arquivos de dados não são compatíveis.
VERSIONS = {
    "postgres": {"16": "postgres:16-alpine", "18": "postgres:18-alpine", "17": "postgres:17-alpine", "15": "postgres:15-alpine", "14": "postgres:14-alpine"},
    "mysql": {"8.4": "mysql:8.4", "8.0": "mysql:8.0"},
    "mariadb": {"11": "mariadb:11", "11.4": "mariadb:11.4", "10.11": "mariadb:10.11"},
    "mongo": {"7": "mongo:7", "8": "mongo:8", "6": "mongo:6", "4.4": MONGO_NO_AVX},
    "redis": {"7": "redis:7-alpine", "8": "redis:8-alpine"},
}
LIVE_RESTORE = ("mysql", "mariadb", "mongo")      # recebem o backup com o banco atendendo: uma gravação no meio estraga a restauração
ENGINE_NAMES = ", ".join(DB_ENGINES)


def needs_avx(image) -> bool:
    """A imagem é um MongoDB que não liga em um processador sem AVX (da versão 5 em diante)?"""
    m = re.search(r"(?:^|/)mongo(?:db)?(?::(\d+)?[^/]*)?$", (image or "").split("@")[0])
    return m is not None and int(m[1] or 99) >= 5


def versions_for(no_avx) -> dict[Any, Any]:
    """As versões que este servidor roda, a sugerida primeiro."""
    return {k: [n for n, image in v.items() if not (no_avx and needs_avx(image))] for k, v in VERSIONS.items()}


def engine_label(engine):
    return DB_ENGINES.get(engine, {}).get("label", engine)


_MARIA = 'export MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}"; '
# Guarda todos os bancos criados pelo usuário, e não só o inicial. O nome antigo do programa atende imagens antigas.
_MARIA_DUMP = _MARIA + r'''C=$(command -v mariadb || command -v mysql); D=$(command -v mariadb-dump || command -v mysqldump)
L=$("$C" -uroot -N -B -e "SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT IN ('information_schema','performance_schema','mysql','sys')") || exit 1
[ -n "$L" ] || { echo "-- nenhum banco criado ainda"; exit 0; }
set -f; IFS='
'
exec "$D" -uroot --single-transaction --routines --events --triggers --add-drop-database --databases $L'''

# A senha vai num arquivo que só o dono lê, apagado no fim: na linha de comando ela apareceria na lista de processos.
_MONGO = r'''U="${MONGO_INITDB_ROOT_USERNAME:-$MONGODB_ROOT_USER}"; P="${MONGO_INITDB_ROOT_PASSWORD:-$MONGODB_ROOT_PASSWORD}"
[ -z "$P" ] || U="${U:-root}"
umask 077; F=$(mktemp); trap 'rm -f "$F"' EXIT
if [ -n "$P" ]; then printf "password: '%s'\n" "$(printf %s "$P" | sed "s/'/''/g")" > "$F"; set -- --config="$F" --username="$U" --authenticationDatabase=admin; else set --; fi
'''
_MONGO_DUMP = _MONGO + 'mongodump "$@" --archive'
# As contas do servidor (banco admin) ficam como estão: trazer as antigas poderia trocar a senha que o painel usa.
_MONGO_RESTORE = _MONGO + "mongorestore \"$@\" --archive --drop --stopOnError --nsExclude='admin.*'"
_MONGO_RENAMED = 'OLD=$1; NEW=$2\n' + _MONGO_RESTORE + ' --nsFrom="$OLD.*" --nsTo="$NEW.*"'
# Pelo nome da máquina, e não por 127.0.0.1: durante a criação, o MongoDB atende só no endereço local e ainda sem senha.
_MONGO_READY = r'''const e = process.env, p = e.MONGO_INITDB_ROOT_PASSWORD || e.MONGODB_ROOT_PASSWORD;
if (p) db.getSiblingDB("admin").auth(e.MONGO_INITDB_ROOT_USERNAME || e.MONGODB_ROOT_USER || "root", p); db.adminCommand({ping: 1}).ok'''
# A imagem 4.4 não traz o mongosh, e sim o `mongo`, que não conhece process.env nem EJSON.
_MONGO_OLD = 'var process = {env: {}}; ' + json.dumps(["MONGO_INITDB_ROOT_USERNAME", "MONGO_INITDB_ROOT_PASSWORD", "MONGODB_ROOT_USER", "MONGODB_ROOT_PASSWORD", "OPSTEIRA_NOVA"]) + '''.forEach(k => { process.env[k] = _getEnv(k) });
var EJSON = {stringify: v => JSON.stringify(v), parse: t => JSON.parse(t, (k, v) => !v || typeof v !== "object" ? v : v.$oid ? ObjectId(v.$oid) : v.$date ? new Date(v.$date) : v.$numberLong ? NumberLong(v.$numberLong)
 : v.$numberInt ? NumberInt(v.$numberInt) : v.$numberDouble ? Number(v.$numberDouble) : v.$numberDecimal ? NumberDecimal(v.$numberDecimal) : v)};
'''


def mongo_js(script, seconds=0, by_name=False, before="") -> list[Any]:
    """Roda JavaScript no MongoDB com o programa que a imagem tiver. `by_name`: pelo nome da máquina, que só atende depois da criação."""
    run = f"timeout {int(seconds)} " if seconds else ""
    host = '--host "$(hostname)" ' if by_name else ""
    return ["sh", "-c", f'{before}S=mongosh; J=$1; command -v mongosh >/dev/null || {{ S=mongo; J=$2$1; }}; exec {run}"$S" --quiet {host}--eval "$J" </dev/null', "sh", script, _MONGO_OLD]

_MARIA_LOAD = 'exec "$(command -v mariadb || command -v mysql)" -uroot'
# Só as três linhas que abrem cada banco levam o nome dele; nos dados, uma quebra de linha vira \n, então nenhum valor começa uma linha assim.
_MARIA_RENAMED = _MARIA + r'''sed -e "/^\/\*!40000 DROP DATABASE IF EXISTS \`$1\`\*\/;/s/\`$1\`/\`$2\`/" -e "/^CREATE DATABASE .*\`$1\`/s/\`$1\`/\`$2\`/" -e "s/^USE \`$1\`;/USE \`$2\`;/" | ''' + _MARIA_LOAD.removeprefix("exec ")


# O backup entra em um banco novo, e os nomes só são trocados no fim. Se algo falha, o de antes continua inteiro; e nada criado depois do backup sobra.
_PG_RESTORE = r'''set -e; U=$1; D=$2; NEW="$2_restaurando"; OLD="$2_anterior"
q() { psql -U "$U" -d template1 -v ON_ERROR_STOP=1 -qAt -c "$1"; }
undo() { q "ALTER DATABASE \"$D\" ALLOW_CONNECTIONS true" || :; q "DROP DATABASE IF EXISTS \"$NEW\"" || :; exit 1; }
q "DROP DATABASE IF EXISTS \"$NEW\"" 2>/dev/null
q "CREATE DATABASE \"$NEW\" TEMPLATE template0"
psql -U "$U" -d "$NEW" -v ON_ERROR_STOP=1 -q -o /dev/null || undo
q "UPDATE pg_db_role_setting SET setdatabase=(SELECT oid FROM pg_database WHERE datname='$NEW') WHERE setdatabase=(SELECT oid FROM pg_database WHERE datname='$D')" || undo
q "SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC;', '$NEW') FROM pg_database WHERE datname='$D' AND datacl IS NOT NULL UNION ALL
SELECT format('GRANT %s ON DATABASE %I TO %s;', a.privilege_type, '$NEW', coalesce(quote_ident(r.rolname), 'PUBLIC')) FROM pg_database d, aclexplode(d.datacl) a LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE d.datname='$D' AND (a.grantee=0 OR r.oid IS NOT NULL)" | psql -U "$U" -d template1 -v ON_ERROR_STOP=1 -q || undo
q "ALTER DATABASE \"$D\" ALLOW_CONNECTIONS false" || undo
q "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$D'" >/dev/null || undo
q "ALTER DATABASE \"$D\" RENAME TO \"$OLD\"; ALTER DATABASE \"$NEW\" RENAME TO \"$D\"" || undo
q "DROP DATABASE \"$OLD\""'''


def _sh(script) -> list[Any]:
    return ["sh", "-c", script]


def start_config(d):
    """(variáveis, comando) para criar o container de um banco novo."""
    user, pw, name = d["db_user"], d["db_password"], d["db_name"]
    if d["engine"] == "postgres":
        fixed = {"PGDATA": DB_ENGINES["postgres"]["mount"]} if re.match(r"postgres:(1[89]|[2-9]\d)", d.get("image") or "") else {}       # desde a 18, a imagem usa outra pasta
        return {"POSTGRES_USER": user, "POSTGRES_PASSWORD": pw, "POSTGRES_DB": name, **fixed}, None
    if d["engine"] in ("mysql", "mariadb"):
        p = "MYSQL" if d["engine"] == "mysql" else "MARIADB"
        return {f"{p}_ROOT_PASSWORD": pw, f"{p}_DATABASE": name, f"{p}_USER": user, f"{p}_PASSWORD": pw}, None
    if d["engine"] == "mongo":
        return {"MONGO_INITDB_ROOT_USERNAME": user, "MONGO_INITDB_ROOT_PASSWORD": pw, "MONGO_INITDB_DATABASE": name}, None
    return {"REDISCLI_AUTH": pw}, ["redis-server", "--requirepass", pw, "--save", "300", "1", "--save", "60", "1000", "--appendonly", "no"]


def url(d) -> str:
    spec, pw = DB_ENGINES[d["engine"]], quote(d["db_password"] or "", safe="")
    user = quote(d["db_user"] or "", safe="")
    host = f"{d['container']}:{spec['port']}"
    if d["engine"] == "redis":
        return f"redis://:{pw}@{host}/0"
    if d["engine"] == "mongo":
        return f"mongodb://{user}:{pw}@{host}/{d['db_name']}?authSource=admin" if pw else f"mongodb://{host}/{d['db_name']}"
    return f"{spec['scheme']}://{user}:{pw}@{host}/{d['db_name']}"


def dump_command(d) -> list[Any]:
    if d["engine"] == "postgres":
        return ["pg_dump", "-U", d["db_user"], "--clean", "--if-exists", "--no-owner", d["db_name"]]
    return _sh({"mysql": 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -uroot --single-transaction --routines "$MYSQL_DATABASE"', "mariadb": _MARIA_DUMP, "mongo": _MONGO_DUMP}[d["engine"]])


def restore_command(d, rename=None) -> list[Any]:
    """`rename`: (nome no backup, nome no destino), quando o backup traz os dados sob o nome de outro banco."""
    if d["engine"] == "postgres":
        return [*_sh(_PG_RESTORE), "sh", d["db_user"], d["db_name"]]
    if rename and d["engine"] == "mongo":
        return [*_sh(_MONGO_RENAMED), "sh", *rename]
    if rename and d["engine"] == "mariadb":
        return [*_sh(_MARIA_RENAMED), "sh", *rename]
    return _sh({"mysql": 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot "$MYSQL_DATABASE"', "mariadb": _MARIA + _MARIA_LOAD, "mongo": _MONGO_RESTORE}[d["engine"]])



# ------------------------------------------------------------------ o que há dentro de um backup
_PLAIN = re.compile(r"[A-Za-z0-9_-]{1,64}")        # o nome entra em um comando: só o que não tem significado especial


def engine_of(path):
    """O tipo de banco que gerou o arquivo; "" se não deu para saber."""
    name = str(path)
    if name.endswith(".rdb"):
        return "redis"
    if name.endswith(".archive.gz"):
        return "mongo"
    try:
        with gzip.open(path, "rb") as f:
            head = f.read(400)
    except (OSError, EOFError):
        return ""
    return next((e for mark, e in ((b"-- PostgreSQL database", "postgres"), (b"-- MariaDB dump", "mariadb"), (b"-- MySQL dump", "mysql")) if mark in head), "")


def _saved_names(engine, path):
    """Os bancos que o arquivo traz. O do MongoDB começa com a lista das coleções; no do MariaDB, cada banco começa com `USE`."""
    names = set()
    with gzip.open(path, "rb") as f:
        if engine == "mariadb":
            return {m[1].decode(errors="replace") for m in (re.match(rb"USE `(.+)`;$", line.rstrip()) for line in f) if m}
        f.read(4)
        while True:
            size = f.read(4)
            if len(size) < 4 or size == b"\xff\xff\xff\xff":
                break
            doc = f.read(max(struct.unpack("<i", size)[0] - 4, 0))
            m = re.match(rb"\x02db\x00....([^\x00]+)\x00", doc, re.S)
            if m:
                names.add(m[1].decode(errors="replace"))
    return names - {"admin", "config", "local"}


def rename_for(d, path) -> tuple[Any, Any] | None:
    """Que nome trocar para os dados entrarem no banco `d`, que não é o de onde o backup saiu; None se não precisa. PostgreSQL, MySQL e Redis não guardam o nome."""
    if d["engine"] not in ("mongo", "mariadb"):
        return None
    names = _saved_names(d["engine"], path)
    if not names:
        raise ValueError("este backup não tem dados: o banco estava vazio quando ele foi feito")
    if d["db_name"] in names:
        return None
    if len(names) > 1:
        raise ValueError(f"este backup traz mais de um banco ({', '.join(sorted(names))}) e nenhum se chama {d['db_name']}; crie um banco com o nome do original e restaure nele")
    old = names.pop()
    if not (_PLAIN.fullmatch(old) and _PLAIN.fullmatch(d["db_name"])):
        raise ValueError(f"não consigo trocar o nome {old} por {d['db_name']}; crie um banco com o nome do original e restaure nele")
    return old, d["db_name"]


def ready_command(d) -> list[Any]:
    if d["engine"] == "postgres":
        return ["pg_isready", "-h", "127.0.0.1", "-U", d["db_user"], "-d", d["db_name"]]      # por TCP: durante a criação o Postgres só atende no socket
    if d["engine"] == "redis":
        return ["redis-cli", "ping"]
    if d["engine"] == "mongo":
        return mongo_js(_MONGO_READY, by_name=True)
    return _sh({"mysql": 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqladmin -h127.0.0.1 -uroot ping',
                "mariadb": _MARIA + 'exec "$(command -v mariadb-admin || command -v mysqladmin)" -h127.0.0.1 -uroot ping'}[d["engine"]])


_MONGO_COUNT = r'''const e = process.env, p = e.MONGO_INITDB_ROOT_PASSWORD || e.MONGODB_ROOT_PASSWORD, a = db.getSiblingDB("admin");
if (p) a.auth(e.MONGO_INITDB_ROOT_USERNAME || e.MONGODB_ROOT_USER || "root", p);
a.adminCommand({listDatabases: 1}).databases.map(d => d.name).filter(n => !["admin", "config", "local"].includes(n)).reduce((t, n) => t + db.getSiblingDB(n).getCollectionNames().length, 0)'''
_SQL_COUNT = "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema NOT IN ('information_schema','performance_schema','mysql','sys','pg_catalog')"
CONTENT = {"postgres": ("tabela", "tabelas"), "mysql": ("tabela", "tabelas"), "mariadb": ("tabela", "tabelas"), "mongo": ("coleção", "coleções"), "redis": ("chave", "chaves")}


def count_command(d) -> list[Any]:
    """Quantas tabelas, coleções ou chaves há no banco. A resposta é só o número."""
    if d["engine"] == "postgres":
        return ["psql", "-U", d["db_user"], "-d", d["db_name"], "-Atc", _SQL_COUNT]
    if d["engine"] == "redis":
        return ["redis-cli", "DBSIZE"]
    if d["engine"] == "mongo":
        return mongo_js(_MONGO_COUNT, by_name=True)
    return _sh({"mysql": f'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B -e "{_SQL_COUNT}"', "mariadb": _MARIA + f'exec "$(command -v mariadb || command -v mysql)" -uroot -N -B -e "{_SQL_COUNT}"'}[d["engine"]])


def recognize(image, env) -> dict[str, Any] | None:
    """Um serviço de loja que é MariaDB ou MongoDB: devolve motor, usuário, senha e banco, ou None quando falta a senha do administrador."""
    repo = image.split("@")[0].rsplit("/", 1)[-1].split(":")[0].lower()
    get = lambda *names: next((env[n] for n in names if env.get(n)), "")  # noqa: E731
    if repo == "mariadb":
        root = get("MARIADB_ROOT_PASSWORD", "MYSQL_ROOT_PASSWORD")
        if not root:
            return None
        user, pw = get("MARIADB_USER", "MYSQL_USER"), get("MARIADB_PASSWORD", "MYSQL_PASSWORD")
        if not (user and pw):
            user, pw = "root", root
        return {"engine": "mariadb", "db_user": user, "db_password": pw, "db_name": get("MARIADB_DATABASE", "MYSQL_DATABASE")}
    if re.fullmatch(r"mongo(db)?", repo):
        pw = get("MONGO_INITDB_ROOT_PASSWORD", "MONGODB_ROOT_PASSWORD")
        return {"engine": "mongo", "db_user": (get("MONGO_INITDB_ROOT_USERNAME", "MONGODB_ROOT_USER") or "root") if pw else "", "db_password": pw,
                "db_name": get("MONGO_INITDB_DATABASE", "MONGODB_DATABASE") or "app"}
    return None
