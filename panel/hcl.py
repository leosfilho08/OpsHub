"""Leitura simples dos arquivos do OpenTofu/Terraform: variáveis, saídas, recursos e o resumo de um plan."""
import json
import re
from typing import Any

SECRET_HINT = re.compile(r"(password|passwd|secret|token|private)", re.I)


# ------------------------------------------------------------------ leitura dos arquivos .tf
def _blocks(text, kind) -> list[Any]:
    """Extrai blocos `kind "nome" { ... }` respeitando chaves aninhadas e strings."""
    out = []
    for m in re.finditer(rf'^\s*{kind}\s+"([^"]+)"\s*\{{', text, re.M):
        i, depth, instr, esc = m.end(), 1, False, False
        while i < len(text) and depth:
            ch = text[i]
            if instr:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    instr = False
            elif ch == '"':
                instr = True
            elif ch == "#":
                i = text.find("\n", i) - 1 if text.find("\n", i) != -1 else len(text)
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        out.append((m.group(1), text[m.end():i - 1]))
    return out


def _attr(body, name):
    m = re.search(rf'^\s*{name}\s*=\s*(.+?)\s*$', body, re.M)
    return m.group(1).strip() if m else None


def parse_variables(text) -> list[Any]:
    out = []
    for name, body in _blocks(text, "variable"):
        top = re.sub(r"\n\s*validation\s*\{.*?\n\s*\}", "", body, flags=re.S)
        desc = _attr(top, "description")
        typ = _attr(top, "type") or "string"
        default = _attr(top, "default")
        out.append({"name": name, "description": desc.strip('"') if desc else "", "type": typ, "default": default, "required": default is None,
                    "sensitive": (_attr(top, "sensitive") or "") == "true" or bool(SECRET_HINT.search(name)), "validation": "validation" in body,
                    "validation_msg": (re.search(r'error_message\s*=\s*"([^"]+)"', body) or [None, ""])[1]})
    return out


def parse_outputs(text) -> list[dict[str, Any]]:
    return [{"name": n, "description": (_attr(b, "description") or "").strip('"'), "sensitive": (_attr(b, "sensitive") or "") == "true"} for n, b in _blocks(text, "output")]


def parse_resources(text) -> list[dict[str, Any]]:
    return [{"type": b[0], "name": n} for n, b in [(m.group(2), (m.group(1),)) for m in re.finditer(r'^\s*resource\s+"([^"]+)"\s+"([^"]+)"', text, re.M)]]


def coerce(value, typ):
    """Converte o texto digitado para o tipo HCL declarado (string/number/bool/list/map)."""
    t = typ.strip()
    if t == "number":
        try:
            f = float(value)
        except (TypeError, ValueError):
            raise ValueError("informe um número") from None
        return int(f) if f == int(f) else f
    if t == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "sim"):
            return True
        if str(value).lower() in ("false", "0", "não", "nao"):
            return False
        raise ValueError("informe verdadeiro ou falso")
    if t.startswith(("list", "set", "map", "object", "tuple")):
        v = json.loads(value) if isinstance(value, str) else value
        if t.startswith(("list", "set", "tuple")) and not isinstance(v, list):
            raise ValueError("informe uma lista JSON, ex.: [\"a\",\"b\"]")
        if t.startswith(("map", "object")) and not isinstance(v, dict):
            raise ValueError("informe um objeto JSON, ex.: {\"chave\":\"valor\"}")
        return v
    s = str(value)
    if "\n" in s or "\r" in s or len(s) > 4000:
        raise ValueError("texto inválido (quebra de linha ou muito longo)")
    return s


def _summary(text):
    try:
        return json.loads(text or "{}")
    except ValueError:
        return {}


def _plan_summary(js) -> dict[Any, Any]:
    """Lê `show -json` do plan: contagem de recursos a criar/alterar/destruir e a lista com o endereço de cada um."""
    try:
        d = json.loads(js)
    except ValueError:
        return {}
    add = change = destroy = 0
    items = []
    for rc in d.get("resource_changes", []):
        acts = rc.get("change", {}).get("actions", [])
        if acts in (["no-op"], ["read"]):
            continue
        if acts == ["create"]:
            add += 1
            kind = "create"
        elif acts == ["delete"]:
            destroy += 1
            kind = "delete"
        elif acts == ["update"]:
            change += 1
            kind = "update"
        elif "delete" in acts and "create" in acts:
            add += 1
            destroy += 1
            kind = "replace"
        else:
            continue
        items.append({"address": rc.get("address"), "type": rc.get("type"), "action": kind})
    return {"add": add, "change": change, "destroy": destroy, "changes": items[:300]}
