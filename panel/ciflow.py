"""Desenho das etapas do CI do repositório: em que coluna cada job fica e de quais ele depende.

O GitHub não informa as dependências pela API de execuções, então elas saem do arquivo do workflow (`needs`), lido no mesmo commit.
O GitLab informa os estágios e os `needs` por GraphQL. Se nada disso puder ser lido, os jobs continuam aparecendo, sem ordem inventada."""
import re
from typing import Any

from . import miniyaml

EXPR = re.compile(r"\$\{\{.*?\}\}")
MAX_JOBS = 100

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?(?:\d\d[OE]\+? ?)?")
_SECTION = re.compile(r"section_(?:start|end):\d+:[^\r\n]*\r?")


def workflow_jobs(text) -> dict[Any, Any]:
    """Jobs do arquivo do workflow, na ordem: {chave: {"name", "needs"}}. Vazio se o arquivo não puder ser entendido."""
    try:
        jobs = (miniyaml.load(text) or {}).get("jobs")
    except (miniyaml.YamlError, AttributeError, IndexError, ValueError, RecursionError):
        return {}
    out = {}
    for key, job in (jobs if isinstance(jobs, dict) else {}).items():
        if not isinstance(job, dict):
            return {}
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else needs
        out[str(key)] = {"name": str(job.get("name") or key), "needs": [str(n) for n in needs] if isinstance(needs, list) else []}
    return {k: {**j, "needs": [n for n in j["needs"] if n in out]} for k, j in out.items()}


def _matcher(name):
    """O nome publicado pode ter a matriz no fim, «testes (3.12)», ou o job do workflow reutilizado, «testes / unidade»."""
    parts = [re.escape(p) for p in EXPR.split(name)]
    return re.compile(".*".join(parts) + r"(?: \(.*\))?(?: / .*)?", re.S)


def _key_of(name, spec):
    for key, job in spec.items():
        if name == job["name"]:
            return key
    hits = [k for k, job in spec.items() if _matcher(job["name"]).fullmatch(name)]
    return max(hits, key=lambda k: len(EXPR.sub("", spec[k]["name"])), default=None)


def _levels(spec) -> dict[Any, Any]:
    done = {}

    def level(key, path=()):
        if key in path:         # dependência em círculo: o GitHub recusaria o arquivo
            return 0
        if key not in done:
            done[key] = 1 + max((level(n, (*path, key)) for n in spec[key]["needs"]), default=-1)
        return done[key]
    return {k: level(k) for k in spec}


def arrange_github(jobs, spec, finished) -> dict[str, Any]:
    """Coluna = quantos jobs vêm antes. O GitHub só lista um job quando chega a vez dele; os que faltam entram como pendentes."""
    if not spec:
        for j in jobs:
            j.update(col=0, needs=[])
        return {"jobs": jobs, "columns": ["Jobs"] if jobs else [], "order_known": False}
    level, seen = _levels(spec), set()
    label = {k: k if EXPR.search(j["name"]) else j["name"] for k, j in spec.items()}
    for j in jobs:
        key = _key_of(j["name"], spec)
        seen.add(key)
        j.update(col=level.get(key, 0), needs=[label[n] for n in spec[key]["needs"]] if key else [])
    if not finished:
        for k in spec:
            if k not in seen:
                jobs.append({"id": "", "name": label[k], "group": "", "status": "pending", "duration_s": None, "started_at": None, "finished_at": None, "url": "",
                             "allow_failure": False, "steps": [], "col": level[k], "needs": [label[n] for n in spec[k]["needs"]]})
    used = sorted({j["col"] for j in jobs})
    for j in jobs:
        j["col"] = used.index(j["col"])
    order = list(spec)
    jobs.sort(key=lambda j: (j["col"], order.index(_key_of(j["name"], spec)) if _key_of(j["name"], spec) else len(order)))
    return {"jobs": jobs, "columns": [f"Etapa {i + 1}" for i in range(len(used))], "order_known": True}


def arrange_gitlab(jobs, stages, needs) -> dict[str, Any]:
    """Coluna = estágio do .gitlab-ci.yml. Sem a ordem dos estágios, vale a de criação dos jobs, que o GitLab numera nessa ordem."""
    jobs.sort(key=lambda j: int(j["id"] or 0))
    names = [s for s in stages if any(j["group"] == s for j in jobs)]
    names += [g for g in dict.fromkeys(j["group"] for j in jobs) if g not in names]
    for j in jobs:
        j.update(col=names.index(j["group"]), needs=needs.get(j["name"], []))
    jobs.sort(key=lambda j: j["col"])
    return {"jobs": jobs, "columns": names, "order_known": True}


def clean_log(text) -> str:
    """Log do provedor sem cores, horários por linha e marcas internas de grupo."""
    out = []
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        line = _ANSI.sub("", _SECTION.sub("", _STAMP.sub("", line))).split("\r")[-1]
        if line.startswith("##[endgroup]"):
            continue
        line = re.sub(r"^##\[group\]", "▸ ", line)
        line = re.sub(r"^##\[error\]", "✘ ", line)
        line = re.sub(r"^##\[(?:warning|notice)\]", "⚠ ", line)
        out.append(re.sub(r"^##\[\w+\]|^\[command\]", "", line).rstrip())
    return "\n".join(out).strip("\n")
