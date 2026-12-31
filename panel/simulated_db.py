"""Respostas do banco simulado à página de um banco (demonstração e testes)."""
import json

TABLES = [("pedidos", 18420, 6_291_456), ("clientes", 2310, 1_572_864), ("produtos", 184, 131_072)]
ROWS = {"postgres": "id,nome,cidade\n1,Ana Souza,Recife\n2,Bruno Lima,\u2400\n", "sql": "id\tnome\tcidade\n1\tAna Souza\tRecife\n2\tBruno Lima\tNULL\n", "mongo": '[{"_id":{"$oid":"65a1"},"nome":"Ana Souza"}]', "redis": "Ana Souza\n"}


def _engine(args) -> str:
    text = " ".join(args)
    return "mongo" if "mongosh" in text else "redis" if "redis-cli" in text else "postgres" if "psql" in text else "sql"


def answer(args, given=None):
    """(True, texto) para os comandos de dbquery.py e dbimport.py; None para os outros."""
    engine, text = _engine(args), " ".join(args) + (given or "")
    if "redis-check-rdb" in text:
        return True, "ok"
    tables = [{"schema": "public" if engine == "postgres" else "", "name": n, "rows": r, "bytes": b} for n, r, b in TABLES]
    if "max_connections" in text and engine != "sql":
        return True, json.dumps({"version": "16.4" if engine == "postgres" else "7.0.14", "bytes": 15_728_640, "connections": 4, "max_connections": 100, "tables": tables})
    if "@@max_connections" in text:
        return True, "v\t8.4.3\nc\t4\nm\t151\n" + "".join(f"t\t{n.encode().hex()}\t{r}\t{b}\n" for n, r, b in TABLES)
    if "#chaves" in text:
        return True, "redis_version:7.4.1\nused_memory:1048576\nconnected_clients:3\nmaxclients:10000\ndb0:keys=2,expires=0\n#chaves\nstring\t64\tsessao:1\nhash\t120\tcarrinho:9\n"
    if "--csv" in args or "--batch" in text or ".find(" in text or "timeout" in args[:1] and engine == "redis":
        return True, ROWS[engine]
    return None
