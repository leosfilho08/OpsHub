"""Leitor de YAML mínimo (só biblioteca padrão) para arquivos docker-compose de lojas de aplicativos.

Cobre o que os composes reais usam: mapas e listas em bloco, escalares simples/aspas, `|` e `>` (com -, +), listas/mapas em linha ([a, b], {a: b}),
comentários, linhas de continuação, âncoras (&x), aliases (*x) e a junção de mapas (<<: *x), com teto de expansão. NÃO cobre tags nem chaves complexas:
nesses casos levanta YamlError e o item vira "não suportado"
(o painel nunca executa conteúdo que não entendeu). É conferido contra o PyYAML nos testes, com arquivos reais da loja do CasaOS.
"""
import re
from typing import Any

MAX_LINES, MAX_DEPTH, MAX_COPIES = 20000, 40, 50000
_ANCHOR = re.compile(r"^&([\w.-]+)(?:\s+(.*))?$")
_ALIAS = re.compile(r"^\*([\w.-]+)$")


class YamlError(ValueError):
    pass


_BOOL = {"true": True, "false": False, "yes": True, "no": False, "on": True, "off": False}
_INT = re.compile(r"^[-+]?(0|[1-9][0-9]*)$")
_FLOAT = re.compile(r"^[-+]?(\.[0-9]+|[0-9]+\.[0-9]*)([eE][-+]?[0-9]+)?$|^[-+]?[0-9]+[eE][-+]?[0-9]+$")
_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "/": "/", " ": " ", "_": "\u00a0", "N": "\u0085", "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "v": "\v"}


def _plain(s):
    t = s.strip()
    if t in ("", "~") or t.lower() == "null":
        return None
    if t.lower() in _BOOL:
        return _BOOL[t.lower()]
    if _INT.match(t):
        return int(t)
    if _FLOAT.match(t):
        return float(t)
    return t


def _strip_comment(s):
    """Remove ' #comentário' fora de aspas."""
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q and not (q == '"' and s[i - 1] == "\\"):
                q = None
        elif ch in "\"'" and (i == 0 or s[i - 1] in " \t[{,:"):
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _dq(s, i) -> tuple[str, Any]:
    """String entre aspas duplas começando em s[i]=='"' → (valor, índice após o fecho)."""
    out, i = [], i + 1
    while i < len(s):
        ch = s[i]
        if ch == "\\":
            i += 1
            if i >= len(s):
                raise YamlError("aspas não fechadas")
            c = s[i]
            if c == "x":
                out.append(chr(int(s[i + 1:i + 3], 16)))
                i += 2
            elif c == "u":
                out.append(chr(int(s[i + 1:i + 5], 16)))
                i += 4
            elif c in _ESC:
                out.append(_ESC[c])
            else:
                raise YamlError(f"escape desconhecido \\{c}")
        elif ch == '"':
            return "".join(out), i + 1
        else:
            out.append(ch)
        i += 1
    raise YamlError("aspas não fechadas")


def _sq(s, i) -> tuple[str, Any]:
    out, i = [], i + 1
    while i < len(s):
        if s[i] == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(s[i])
        i += 1
    raise YamlError("aspas não fechadas")


def _flow(s, i=0, depth=0) -> tuple[Any, Any]:
    """Coleção em linha a partir de s[i] in '[{' → (valor, índice após o fecho)."""
    if depth > MAX_DEPTH:
        raise YamlError("aninhamento excessivo")
    close = "]" if s[i] == "[" else "}"
    is_map, out_l, out_m = s[i] == "{", [], {}
    i += 1

    def skip(i):
        while i < len(s) and s[i] in " \t":
            i += 1
        return i

    def scalar(i, stop):
        i = skip(i)
        if i >= len(s):
            raise YamlError("coleção não fechada")
        if s[i] == '"':
            return _dq(s, i)
        if s[i] == "'":
            return _sq(s, i)
        if s[i] in "[{":
            return _flow(s, i, depth + 1)
        j = i
        while j < len(s) and s[j] not in stop:
            if s[j] == ":" and (j + 1 >= len(s) or s[j + 1] in " ,]}"):
                break
            j += 1
        return _plain(s[i:j]), j
    while True:
        i = skip(i)
        if i >= len(s):
            raise YamlError("coleção não fechada")
        if s[i] == close:
            return (out_m if is_map else out_l), i + 1
        if is_map:
            k, i = scalar(i, ",}")
            i = skip(i)
            if i < len(s) and s[i] == ":":
                v, i = scalar(i + 1, ",}")
            else:
                v = None
            out_m[k] = v
        else:
            v, i = scalar(i, ",]")
            out_l.append(v)
        i = skip(i)
        if i < len(s) and s[i] == ",":
            i += 1


def _split_key(c) -> tuple[Any, Any] | None:
    """'chave: valor' → (chave, resto) ou None se a linha não for um par."""
    if c[:1] in "\"'":
        try:
            k, j = (_dq(c, 0) if c[0] == '"' else _sq(c, 0))
        except YamlError:
            return None
        rest = c[j:].lstrip()
        if rest.startswith(":") and (len(rest) == 1 or rest[1] == " "):
            return k, rest[1:].strip()
        return None
    if c[:1] in "[{&*!|>%@`":
        return None
    q = None
    for i, ch in enumerate(c):
        if ch == ":" and (i + 1 == len(c) or c[i + 1] == " "):
            return _plain(c[:i]) if not re.match(r"^[A-Za-z_]", c[:1]) else c[:i].strip(), c[i + 1:].strip()
    return None


class _P:
    def __init__(self, text) -> None:
        self.lines = text.splitlines()
        if len(self.lines) > MAX_LINES:
            raise YamlError("arquivo grande demais")
        self.i, self.anchors, self.copies = 0, {}, 0
        self.at = 1                      # linha do que está sendo lido, para o aviso de erro

    def alias(self, rest):
        """Cópia do valor marcado com &nome; o teto impede um arquivo pequeno de virar gigabytes."""
        m = _ALIAS.match(rest)
        if not m or m[1] not in self.anchors:
            raise YamlError(f"alias desconhecido: {rest[:40]}")

        def copy(v):
            self.copies += 1
            if self.copies > MAX_COPIES:
                raise YamlError("aliases demais")
            return {k: copy(x) for k, x in v.items()} if isinstance(v, dict) else [copy(x) for x in v] if isinstance(v, list) else v
        return copy(self.anchors[m[1]])

    def merge(self, out, rest) -> dict[str, Any]:
        """`<<: *x` ou `<<: [*x, *y]`: o que já está escrito no mapa vale mais."""
        names = [x.strip() for x in rest[1:-1].split(",")] if rest.startswith("[") and rest.endswith("]") else [rest]
        base = {}
        for n in names:
            v = self.alias(n)
            if not isinstance(v, dict):
                raise YamlError("<<: precisa apontar para um mapa")
            base = {**v, **base}
        return {**base, **out}

    def peek(self) -> tuple[int, Any] | None:
        while self.i < len(self.lines):
            raw, self.at = self.lines[self.i], self.i + 1
            if raw.startswith("\t") or re.match(r"^ *\t", raw):
                if raw.strip() and not raw.strip().startswith("#"):
                    raise YamlError("tabulação na indentação")
            st = raw.strip()
            if not st or st.startswith("#"):
                self.i += 1
                continue
            if st in ("---", "...") and raw.startswith(st):
                self.i += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            return ind, _strip_comment(raw.strip())
        return None

    def node(self, min_indent, depth=0):
        if depth > MAX_DEPTH:
            raise YamlError("aninhamento excessivo")
        t = self.peek()
        if not t or t[0] < min_indent:
            return None
        ind, c = t
        if c == "-" or c.startswith("- "):
            return self.seq(ind, depth)
        if _split_key(c) is not None:
            return self.map(ind, depth)
        # escalar solto (várias linhas)
        self.i += 1
        return self.value_from(c, ind - 1, depth)

    def seq(self, ind, depth) -> list[Any]:
        out = []
        while True:
            t = self.peek()
            if not t or t[0] != ind or not (t[1] == "-" or t[1].startswith("- ")):
                if t and t[0] > ind:
                    raise YamlError(f"indentação inesperada na linha {self.i + 1}")
                return out
            c = t[1]
            if c == "-":
                self.i += 1
                nxt = self.peek()
                out.append(self.node(ind + 1, depth + 1) if nxt and nxt[0] > ind else None)
            else:
                rest = c[1:]
                off = len(rest) - len(rest.lstrip(" "))
                self.lines[self.i] = " " * (ind + 1 + off) + rest.lstrip(" ")
                out.append(self.node(ind + 1, depth + 1))

    def map(self, ind, depth) -> dict[Any, Any]:
        out, merges = {}, []
        while True:
            t = self.peek()
            if not t or t[0] < ind:
                for rest in merges:
                    out = self.merge(out, rest)
                return out
            if t[0] > ind:
                raise YamlError(f"indentação inesperada na linha {self.i + 1}")
            kv = _split_key(t[1])
            if kv is None:
                if t[1] == "-" or t[1].startswith("- "):
                    for rest in merges:
                        out = self.merge(out, rest)
                    return out
                raise YamlError(f"linha {self.i + 1}: esperado 'chave: valor'")
            k, rest = kv
            if k in out:
                raise YamlError(f"chave repetida: {k}")
            self.i += 1
            if k == "<<":
                merges.append(rest)
                continue
            anchor = _ANCHOR.match(rest)
            if anchor and anchor[2] is None:
                rest = ""
            if rest == "":
                nxt = self.peek()
                if nxt and nxt[0] > ind:
                    out[k] = self.node(ind + 1, depth + 1)
                elif nxt and nxt[0] == ind and (nxt[1] == "-" or nxt[1].startswith("- ")):
                    out[k] = self.seq(ind, depth + 1)
                else:
                    out[k] = None
            else:
                out[k] = self.value_from(rest, ind, depth)
            if anchor:
                self.anchors[anchor[1]] = out[k]

    def value_from(self, rest, parent_indent, depth):
        """Valor escalar/coleção em linha que começou em `rest` (a linha já foi consumida)."""
        if rest[0] == "*":
            return self.alias(rest)
        m = _ANCHOR.match(rest)
        if m and m[2]:
            if _split_key(m[2]) is not None:
                raise YamlError("âncora nesta posição não é suportada")
            v = self.anchors[m[1]] = self.value_from(m[2], parent_indent, depth)
            return v
        if rest[0] in "&!":
            raise YamlError("âncoras sem valor e tags não são suportadas")
        if rest[0] in "|>":
            return self.block_scalar(rest, parent_indent)
        if rest[0] in "[{":
            text = rest
            while True:
                try:
                    v, end = _flow(text, 0, depth)
                    if text[end:].strip():
                        raise YamlError("texto após a coleção")
                    return v
                except YamlError as e:
                    if "não fechada" not in str(e) or self.i >= len(self.lines):
                        raise
                    text += " " + _strip_comment(self.lines[self.i].strip())
                    self.i += 1
        if rest[0] == '"' or rest[0] == "'":
            text = rest
            while True:
                try:
                    v, end = (_dq(text, 0) if text[0] == '"' else _sq(text, 0))
                    if text[end:].strip() and not text[end:].strip().startswith("#"):
                        raise YamlError("texto após as aspas")
                    return v
                except YamlError as e:
                    if "não fechadas" not in str(e) or self.i >= len(self.lines):
                        raise
                    nxt = self.lines[self.i].strip()
                    if text[0] == '"' and re.search(r"(?<!\\)(\\\\)*\\$", text):      # \ no fim da linha: junta sem espaço
                        text = text[:-1] + nxt
                    else:
                        text = text + (" " if nxt else "\n") + nxt if not text.endswith("\n") else text + nxt
                    self.i += 1
        # escalar simples; linhas mais indentadas continuam o texto
        parts = [rest]
        while True:
            t = self.peek()
            if not t or t[0] <= parent_indent:
                break
            if _split_key(t[1]) is not None:
                raise YamlError(f"indentação inesperada na linha {self.i + 1}")      # "chave: valor" não continua um texto
            parts.append(t[1])
            self.i += 1
        return _plain(" ".join(parts)) if len(parts) == 1 else " ".join(parts)

    def block_scalar(self, header, parent_indent):
        m = re.match(r"^([|>])([-+]?)([1-9]?)([-+]?)\s*$", header)
        if not m:
            raise YamlError(f"cabeçalho de bloco inválido: {header}")
        style, chomp = m.group(1), (m.group(2) or m.group(4))
        lines, block_ind = [], int(m.group(3)) + parent_indent + 1 if m.group(3) else None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if not raw.strip():
                lines.append("")
                self.i += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if ind <= parent_indent:
                break
            if block_ind is None:
                block_ind = ind
            if ind < block_ind:
                break
            lines.append(raw[block_ind:])
            self.i += 1
        trailing = 0
        while lines and lines[-1] == "":
            lines.pop()
            trailing += 1
        if style == "|":
            text = "\n".join(lines)
        else:
            text, prev_more = "", False
            for k, ln in enumerate(lines):
                more = ln.startswith(" ")
                if k == 0:
                    text = ln
                elif ln == "":
                    text += "\n"
                elif lines[k - 1] == "":
                    text += ln
                elif more or prev_more:
                    text += "\n" + ln
                else:
                    text += " " + ln
                prev_more = more
        if not lines:
            return ""
        if chomp == "-":
            return text
        if chomp == "+":
            return text + "\n" * (trailing + 1)
        return text + "\n"


def load(text):
    return _load(_P(text))


def _load(p):
    v = p.node(0)
    if p.peek() is not None:
        raise YamlError(f"conteúdo inesperado na linha {p.i + 1}")
    return v


def check(text):
    """(conteúdo, None), (None, {line, text}) com o erro, ou (None, None) quando o arquivo usa algo que este leitor não cobre."""
    try:
        p = _P(text)
        return _load(p), None
    except YamlError as e:
        msg = str(e)
        if "não suportad" in msg or "não são suportadas" in msg or "não é suportada" in msg:
            return None, None
        said = re.search(r"\b(?:na )?linha (\d+):? ?", msg)
        return None, {"line": int(said[1]) if said else p.at, "text": (msg.replace(said[0], "").strip() if said else msg)}
