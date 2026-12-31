"""Mudanças no formato do banco do painel, numeradas e registradas em `schema_migrations`.

Regras para quem desenvolve:
- mudança nova entra no fim de `STEPS`, com o próximo número. Nunca edite, apague nem reordene uma que já saiu em uma versão;
- cada uma roda uma vez só, inteira ou nada (uma transação). Se falhar, o banco fica como estava e o painel não abre: a atualização volta
  sozinha para a versão anterior (bootguard.py);
- prefira o que a versão anterior ignora (tabela, coluna ou índice novo), porque ela pode voltar a abrir este mesmo banco.

A número 1 é tudo o que existia antes desta lista: `SCHEMA` e `MIGRATIONS`, em db.py, que não mudam mais."""
import os
import shutil
import sqlite3
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

BASE = 1
def _columns(table, *columns):
    """Passo que cria colunas. A que já existe fica como está: o banco pode ter passado por uma versão mais nova e voltado."""
    def run(conn) -> None:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for column in columns:
            if column.split()[0] not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    return run


def _app_logos(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS app_logos(app_id INTEGER PRIMARY KEY, v TEXT NOT NULL, ctype TEXT NOT NULL, data BLOB NOT NULL, updated_at REAL)")


def _screens_seen(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS screens_seen(user_id INTEGER NOT NULL, screen TEXT NOT NULL, PRIMARY KEY(user_id, screen)) WITHOUT ROWID")


def _problems(conn) -> None:
    _columns("inbox", "problem TEXT DEFAULT ''")(conn)
    _columns("apps", "fresh_base INTEGER DEFAULT 0")(conn)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_inbox_problem ON inbox(problem, app_id)")
    for nid, ts in conn.execute("SELECT id, ts FROM inbox WHERE event='deploy.success' AND problem=''").fetchall():
        conn.execute("UPDATE inbox SET problem=? WHERE id=?", ("publicou:" + time.strftime("%Y-%m-%d", time.localtime(ts)), nid))


def _store_databases(conn) -> None:
    """De que loja veio cada banco. Os que já existem são reconhecidos pela auditoria da instalação, que começa com `loja/item`."""
    _columns("databases", "store_item TEXT DEFAULT ''")(conn)
    conn.execute("""UPDATE databases SET store_item=COALESCE((SELECT substr(x.detail, 1, instr(x.detail || ' ', ' ') - 1) FROM audit x
                    WHERE x.action='catalogo.instalado' AND x.target=databases.name AND x.ts>=databases.created_at ORDER BY x.ts LIMIT 1), '') WHERE COALESCE(store_item,'')=''""")


def _progress(conn) -> None:
    """O que a etapa faz agora, quando o painel avisou que ela demora, e quem mais usava o processador na leitura."""
    _columns("stages", "doing TEXT DEFAULT ''", "slow_at REAL")(conn)
    _columns("host_samples", "busy TEXT DEFAULT ''")(conn)


STEPS = [           # (número, nome, lista de instruções SQL ou função que recebe a conexão)
    # repositório escolhido por alguém de uma organização e com token próprio: daqui em diante, só esse token vale (gitaccount.py)
    (2, "token próprio nos repositórios das organizações", [
        """UPDATE apps SET git_account=-1 WHERE client_id IS NOT NULL AND git_account=0 AND repo_url LIKE 'http%' AND git_token!='' AND EXISTS
           (SELECT 1 FROM audit x JOIN users u ON u.username=x.user WHERE x.action='app.criada' AND x.target=apps.name AND u.client_id=apps.client_id)"""]),
    (3, "variáveis que cada aplicação está usando e parada de propósito", _columns("apps", "env_applied TEXT DEFAULT ''", "stopped_at REAL")),
    (4, "avisos juntos por problema", _problems),
    (5, "limite dos tokens de API", _columns("tokens", "scope TEXT DEFAULT ''", "app_id INTEGER")),
    (6, "avisos na página de status", ["""CREATE TABLE IF NOT EXISTS status_notices(id INTEGER PRIMARY KEY, client_id INTEGER, title TEXT NOT NULL, text TEXT DEFAULT '',
        starts_at REAL NOT NULL, ends_at REAL NOT NULL, created_by TEXT DEFAULT '')"""]),
    (7, "versão nova dos aplicativos do Catálogo", _columns("services", "update_image TEXT DEFAULT ''", "update_checked REAL DEFAULT 0")),
    (8, "outros domínios e senha de acesso das aplicações", _columns("apps", "extra_domains TEXT DEFAULT ''", "access_user TEXT DEFAULT ''", "access_hash TEXT DEFAULT ''")),
    (9, "bancos instalados pelo Catálogo", _store_databases),
    (10, "modo manutenção das aplicações", _columns("apps", "maintenance_at REAL", "maintenance_text TEXT DEFAULT ''")),
    (11, "acessos das aplicações", ["""CREATE TABLE IF NOT EXISTS app_visits(app_id INTEGER NOT NULL, hour INTEGER NOT NULL, hits INTEGER DEFAULT 0, err4 INTEGER DEFAULT 0, err5 INTEGER DEFAULT 0,
        ms REAL DEFAULT 0, PRIMARY KEY(app_id,hour)) WITHOUT ROWID""",
        """CREATE TABLE IF NOT EXISTS app_pages(app_id INTEGER NOT NULL, day INTEGER NOT NULL, path TEXT NOT NULL, hits INTEGER DEFAULT 0, err5 INTEGER DEFAULT 0, ms REAL DEFAULT 0, ms_max REAL DEFAULT 0,
        PRIMARY KEY(app_id,day,path)) WITHOUT ROWID"""]),
    (12, "portas de outros serviços de uma aplicação Compose", _columns("apps", "doors TEXT DEFAULT ''")),
    (13, "países dos acessos", ["""CREATE TABLE IF NOT EXISTS app_countries(app_id INTEGER NOT NULL, day INTEGER NOT NULL, country TEXT NOT NULL, hits INTEGER DEFAULT 0,
        PRIMARY KEY(app_id,day,country)) WITHOUT ROWID"""]),
    (14, "andamento e demora das etapas, e quem usa o processador", _progress),
    (15, "aplicações abertas na rede local", _columns("apps", "lan TEXT DEFAULT ''")),
    (16, "por que o container de um banco não foi criado", _columns("databases", "start_error TEXT DEFAULT ''")),
    (17, "bancos que o código de cada aplicação procura", _columns("apps", "db_needs TEXT DEFAULT ''")),
    (18, "avisos que a versão anterior já tinha", _columns("stages", "known INTEGER DEFAULT 0")),
    (19, "imagem própria de cada aplicação", _app_logos),
    (20, "telas que cada pessoa já conhece", _screens_seen),
]
TABLE = "CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, app_version TEXT, applied_at REAL, seconds REAL)"
KEEP_COPIES = 2
LOCK_MS = 30_000            # dois processos abrindo o banco ao mesmo tempo: o segundo espera o primeiro terminar


class MigrationError(RuntimeError):
    pass


def base(schema, columns):
    def run(conn) -> None:
        for statement in _statements(schema):
            conn.execute(statement)
        for statement in columns:
            try:
                conn.execute(statement)
            except sqlite3.OperationalError as e:
                if "duplicate column name" not in str(e):       # a coluna já existe: o banco é mais novo que este passo
                    raise
    return run


def _statements(script) -> Iterator[str]:
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    if part.strip():
        yield part


def applied(conn) -> dict[Any, Any]:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone():
        return {}
    return {r[0]: tuple(r) for r in conn.execute("SELECT version,name,app_version,applied_at,seconds FROM schema_migrations ORDER BY version")}


def status(path) -> list[tuple[Any, Any, Any]]:
    """[(número, nome, quando ou None)] sem mudar nada no banco. O que veio de uma versão mais nova também aparece."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        done = applied(conn)
    finally:
        conn.close()
    names = {BASE: "formato inicial", **{n: name for n, name, _ in STEPS}, **{n: r[1] for n, r in done.items()}}
    return [(n, names[n], done[n][3] if n in done else None) for n in sorted(names)]


def migrate(conn, path, schema, columns, app_version, steps=None) -> list[Any]:
    """Leva o banco ao formato desta versão. Devolve os números aplicados agora."""
    todo = [(BASE, "formato inicial", base(schema, columns)), *(STEPS if steps is None else steps)]
    if [n for n, *_ in todo] != list(range(1, len(todo) + 1)):
        raise MigrationError("os números das migrações precisam seguir a ordem, sem repetir nem pular")
    pending = [s for s in todo if s[0] not in applied(conn)]
    if not pending:
        return []
    if conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():      # banco novo não tem o que guardar
        _copy(conn, path, pending[0][0])
    ran = []
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute(f"PRAGMA busy_timeout={LOCK_MS}")
    try:
        for number, name, action in pending:
            t0 = time.monotonic()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if number in applied(conn):         # outro processo aplicou enquanto este esperava
                    conn.execute("COMMIT")
                    continue
                conn.execute(TABLE)
                if callable(action):
                    action(conn)
                else:
                    for statement in action:
                        conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations VALUES(?,?,?,?,?)", (number, name, app_version, time.time(), round(time.monotonic() - t0, 3)))
                conn.execute("COMMIT")
            except Exception as e:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise MigrationError(f"a mudança {number} do banco ({name}) falhou e foi desfeita; nada se perdeu: {e}") from e
            ran.append(number)
    finally:
        conn.execute(f"PRAGMA busy_timeout={wait}")
    return ran


def _copy(conn, path, number) -> None:
    """Guarda o banco como estava, ao lado dele. Sem espaço para a cópia, segue assim mesmo: cada passo já é tudo ou nada."""
    if str(path) == ":memory:":
        return
    path = Path(path)
    mine = f"{path.name}.antes-da-migracao-"
    target = path.with_name(f"{mine}{number}-{int(time.time())}")
    part = path.with_name(f"{path.name}.copia-{os.getpid()}")
    try:
        if shutil.disk_usage(path.parent).free < 2 * path.stat().st_size + (64 << 20):
            print("Sem espaço para guardar uma cópia do banco antes de atualizar o formato dele.", file=sys.stderr, flush=True)
            return
        os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
        copy = sqlite3.connect(str(part))
        try:
            conn.backup(copy)
        finally:
            copy.close()
        os.replace(part, target)
    except (OSError, sqlite3.Error) as e:
        part.unlink(missing_ok=True)
        print(f"A cópia do banco antes da atualização não foi feita: {e}", file=sys.stderr, flush=True)
    for old in sorted(path.parent.glob(mine + "*"), key=lambda p: p.stat().st_mtime)[:-KEEP_COPIES]:
        old.unlink(missing_ok=True)
