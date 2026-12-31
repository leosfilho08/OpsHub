"""Transforma o que um teste deixou (relatórios JUnit ou o próprio log) numa lista de casos: nome, resultado, tempo e motivo da falha."""
import re
from typing import Any
import xml.etree.ElementTree as ET  # nosec B405 - DOCTYPE e ENTITY são recusados antes de ler (ver _xml)

MAX_CASES, NAME_MAX, MESSAGE_MAX = 500, 200, 2000
PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"

# Linhas de resultado do `go test -v`, do `cargo test`, do `python -m unittest -v` e do TAP (`node --test`, bats)
LINES = (
    (re.compile(r"^\s*--- (PASS|FAIL|SKIP): (\S+) \(([\d.]+)s\)"), {"PASS": PASSED, "FAIL": FAILED, "SKIP": SKIPPED}),
    (re.compile(r"^test (?P<name>\S.*?) \.\.\. (?P<how>ok|FAILED|ignored)\b"), {"ok": PASSED, "FAILED": FAILED, "ignored": SKIPPED}),
    (re.compile(r"^(?P<name>\w+ \([\w.]+\)) \.\.\. (?P<how>ok|FAIL|ERROR|skipped)\b"), {"ok": PASSED, "FAIL": FAILED, "ERROR": FAILED, "skipped": SKIPPED}),
    (re.compile(r"^\s*(?P<how>ok|not ok) \d+ (?:- )?(?P<name>[^#]+?)\s*(?P<skip># (?i:skip).*)?$"), {"ok": PASSED, "not ok": FAILED}),
)


def case(name, status, ms=0, message="") -> dict[str, Any]:
    return {"name": str(name)[:NAME_MAX], "status": status, "ms": round(ms), "message": str(message).strip()[:MESSAGE_MAX]}


def _xml(raw):
    """O relatório vem do teste: definição de entidade num XML serve para esgotar a memória ou ler arquivos, e nenhum JUnit precisa dela."""
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"\x00" in raw:
        return None
    try:
        return ET.fromstring(raw)  # nosec B314
    except ET.ParseError:
        return None


def _seconds(v):
    try:
        return max(0.0, float(str(v or 0).replace(",", "")))
    except ValueError:
        return 0.0


def _junit_case(c) -> dict[str, Any]:
    bad = next((x for x in c if x.tag in ("failure", "error")), None)
    status = FAILED if bad is not None else SKIPPED if c.find("skipped") is not None else PASSED
    group = (c.get("classname") or "").strip()
    name = (c.get("name") or "sem nome").strip()
    message = "" if bad is None else "\n".join(x for x in (bad.get("message"), bad.text and bad.text.strip()) if x)
    return case(f"{group} › {name}" if group and group != name else name, status, _seconds(c.get("time")) * 1000, message)


def from_junit(files) -> list[Any]:
    """files: {nome: bytes}. O mesmo relatório copiado de dois lugares conta uma vez só."""
    out = []
    for raw in dict.fromkeys(files.values()):
        root = _xml(raw)
        out += [_junit_case(c) for c in root.iter("testcase")] if root is not None else []
    return out


def _go(m, how) -> dict[str, Any]:
    return case(m[2], how[m[1]], _seconds(m[3]) * 1000)


def from_log(text) -> list[Any]:
    """Casos lidos do log, para as ferramentas que não gravam relatório."""
    for i, (rx, how) in enumerate(LINES):
        found = [m for m in map(rx.match, text.splitlines()) if m]
        if found:
            return [_go(m, how) if i == 0 else case(m["name"], SKIPPED if m.groupdict().get("skip") else how[m["how"]]) for m in found]
    return []


def read_cases(files, log) -> list[Any]:
    """Todos os casos, com as falhas primeiro. Vazio: a ferramenta não disse caso a caso, e vale o código de saída."""
    return sorted(from_junit(files) or from_log(log), key=lambda c: c["status"] != FAILED)


def totals(cases) -> dict[str, Any]:
    return {"total": len(cases), "failed": sum(c["status"] == FAILED for c in cases), "skipped": sum(c["status"] == SKIPPED for c in cases)}
