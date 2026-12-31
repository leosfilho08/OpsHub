"""Horário para publicar: os dias e as horas em que uma versão nova pode ir ao ar.

Escrito como texto, para caber em uma linha de código: `seg-sex 08:00-18:00; sab 09:00-12:00`. Vazio = a qualquer hora.
Um horário que termina antes de começar (`sex 22:00-02:00`) atravessa a meia-noite.
"""
import re
from datetime import datetime, timedelta
from typing import Any

DAYS = ("seg", "ter", "qua", "qui", "sex", "sab", "dom")
MAX_ROWS = 7
_ROW = re.compile(r"^([a-z,\s-]+?)\s+(\d{1,2}):(\d{2})\s*(?:-|às|as|até)\s*(\d{1,2}):(\d{2})$")
EXAMPLE = "ex.: seg-sex 08:00-18:00"


def _days(text) -> tuple[Any, ...]:
    out = set()
    for part in filter(None, re.split(r"[,\s]+", re.sub(r"\s*-\s*", "-", text.strip()))):
        ends = part.split("-")
        if len(ends) > 2 or any(e not in DAYS for e in ends):
            raise ValueError(f"dia desconhecido: {part} (use {', '.join(DAYS)})")
        first, last = DAYS.index(ends[0]), DAYS.index(ends[-1])
        out |= {(first + i) % 7 for i in range((last - first) % 7 + 1)}
    return tuple(sorted(out))


def parse(text) -> list[Any]:
    """[(dias, início, fim)], em minutos do dia. Levanta ValueError com o que está errado."""
    rows = []
    for raw in filter(None, (x.strip() for x in re.split(r"[;\n]", str(text or "").lower().replace("á", "a")))):
        m = _ROW.match(raw)
        if not m:
            raise ValueError(f"não entendi «{raw[:40]}» ({EXAMPLE})")
        start, end = int(m[2]) * 60 + int(m[3]), int(m[4]) * 60 + int(m[5])
        if int(m[3]) > 59 or int(m[5]) > 59 or start >= 1440 or end > 1440:
            raise ValueError(f"hora inválida em «{raw[:40]}»")
        if start == end:
            raise ValueError(f"em «{raw[:40]}» o começo e o fim são iguais")
        rows.append((_days(m[1]), start, end))
    if len(rows) > MAX_ROWS:
        raise ValueError(f"no máximo {MAX_ROWS} horários")
    return rows


def _write_days(days) -> str:
    out, i = [], 0
    while i < len(days):
        j = i
        while j + 1 < len(days) and days[j + 1] == days[j] + 1:
            j += 1
        out += [f"{DAYS[days[i]]}-{DAYS[days[j]]}"] if j - i > 1 else [DAYS[d] for d in days[i:j + 1]]
        i = j + 1
    return ",".join(out)


def normalize(text) -> str:
    """O mesmo horário, escrito sempre do mesmo jeito (para comparar com o padrão)."""
    clock = lambda m: f"{m // 60:02d}:{m % 60:02d}"  # noqa: E731
    return "; ".join(f"{_write_days(days)} {clock(start)}-{clock(end)}" for days, start, end in parse(text))


def _spans(rows, now) -> list[Any]:
    """Os períodos abertos de ontem até daqui a oito dias, em ordem e sem sobreposição."""
    midnight, found = now.replace(hour=0, minute=0, second=0, microsecond=0), []
    for days, start, end in rows:
        for shift in range(-1, 9):
            day = midnight + timedelta(days=shift)
            if day.weekday() in days:
                at = lambda minutes, day=day: (day + timedelta(minutes=minutes)).timestamp()  # noqa: E731
                found.append((at(start), at(end if end > start else end + 1440)))
    out = []
    for a, b in sorted(found):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def state(text, now: datetime) -> dict[str, Any]:
    """{open, opens_at, closes_at}. Sem horário definido, ou aberto a semana toda, `closes_at` é None."""
    rows = parse(text)
    if not rows:
        return {"open": True, "opens_at": None, "closes_at": None}
    ts, spans = now.timestamp(), _spans(rows, now)
    current = next((s for s in spans if s[0] <= ts < s[1]), None)
    if current:
        return {"open": True, "opens_at": None, "closes_at": current[1] if current[1] - ts < 7 * 86400 else None}
    return {"open": False, "opens_at": next(s[0] for s in spans if s[0] > ts), "closes_at": None}
