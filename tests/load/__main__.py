"""Mede a Opsteira nesta máquina, em uma pasta temporária, sem tocar no painel instalado.

  python -m tests.load telas [--apps 10,100] [--pessoas 200,1000] [--limite MS]   tempo de resposta com muita gente de painel aberto
  python -m tests.load consultas [--apps 10,100]                                  consultas de cada tela e as que varrem uma tabela inteira
  python -m tests.load consumo [--apps 10,100]                                    memória, processador das rotinas de fundo e tamanho do banco
  python -m tests.load publicacoes [--juntas 1,4,8] [--por-vez N]                 várias publicações ao mesmo tempo (usa o Docker de verdade)

`--limite`: termina com erro se 95% dos pedidos não couberem nesse tempo ou se algum pedido falhar (é assim que o GitHub usa)."""
import argparse
import tempfile
from pathlib import Path


def numbers(text):
    return [int(x) for x in text.split(",")]


def show(head, rows):
    rows = [[f"{c:.1f}" if isinstance(c, float) else str(c) for c in r] for r in rows]
    wide = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
    for r in [head, *rows]:
        print("  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(r, wide))), flush=True)
    print()


def screens_cmd(a, tmp):
    from . import screens
    from .process import PanelProcess
    from .seed import seed
    bad = 0
    for apps in numbers(a.apps):
        tokens = seed(tmp / f"d{apps}", apps)
        rows = []
        for people in numbers(a.pessoas):
            with PanelProcess(tmp / f"d{apps}", PANEL_BACKGROUND="0") as panel:         # um painel novo a cada medida: o atraso de uma não passa para a outra
                r = screens.measure(panel, tokens, people, a.segundos)
            rows.append([people, r["requests"] / (a.segundos - 8), r["p50_ms"], r["p95_ms"], r["p99_ms"], r["errors"], r["cpu_pct"], r["memory_mb"]])
            bad += bool(a.limite and (r["errors"] or r["p95_ms"] > a.limite or not r["requests"]))
        print(f"{apps} aplicações cadastradas")
        show(["telas abertas", "pedidos/s", "metade em ms", "95% em ms", "99% em ms", "falhas", "CPU %", "memória MB"], rows)
    return 1 if bad else 0


def queries_cmd(a, tmp):
    from .queries import study
    from .seed import seed
    for apps in numbers(a.apps):
        rows = study(tmp / f"d{apps}", seed(tmp / f"d{apps}", apps, 1)[0])
        print(f"{apps} aplicações cadastradas")
        show(["pedido", "resposta", "consultas", "SQL em ms", "total em ms"], [[r["route"], r["status"], r["queries"], r["sql_ms"], r["total_ms"]] for r in rows])
        for r in rows:
            for table, sql in r["scans"]:
                print(f"  {r['route']} lê a tabela {table} inteira: {sql}")
    return 0


def consumption_cmd(a, tmp):
    from . import consumption
    from .seed import seed
    for apps in numbers(a.apps):
        folder = tmp / f"d{apps}"
        seed(folder, apps, 1)
        print(f"{apps} aplicações cadastradas")
        show(["memória do processo", "MB"], consumption.memory(folder))
        show(["maiores partes do banco", "MB"], consumption.disk(folder))
        show(["rotina de fundo", "a cada (s)", "CPU ms", "duração ms", "consultas", "% de um núcleo"],
             [[n, e, c, w, q, f"{c / 10 / e:.3f}"] for n, e, c, w, q in consumption.routines(folder)])
    try:
        show(["programa ao lado", "CPU", "memória"], consumption.containers())
    except OSError:
        pass
    return 0


def deploys_cmd(a, tmp):
    from .deploys import Lab
    rows = []
    for n in numbers(a.juntas):
        lab = Lab(tmp / f"p{n}", n)
        try:
            r = lab.round(a.por_vez)
        finally:
            lab.close()
        rows.append([n, r["limit"] or "todas", r["first_s"], r["median_s"], r["last_s"], len(r["failed"]), r["cpu_pct"], r["memory_mb"], r["panel_p95_ms"]])
    show(["publicações", "por vez", "1ª pronta s", "metade pronta s", "última pronta s", "falhas", "CPU %", "memória a mais MB", "painel, 95% em ms"], rows)
    return 1 if any(r[5] for r in rows) else 0


def main():
    ap = argparse.ArgumentParser(prog="python -m tests.load", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("medida", choices=["telas", "consultas", "consumo", "publicacoes"])
    ap.add_argument("--apps", default="10,100")
    ap.add_argument("--pessoas", default="200,1000")
    ap.add_argument("--segundos", type=int, default=30)
    ap.add_argument("--limite", type=float, default=0)
    ap.add_argument("--juntas", default="1,4,8")
    ap.add_argument("--por-vez", type=int, default=None)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="opsteira-carga-") as tmp:
        return {"telas": screens_cmd, "consultas": queries_cmd, "consumo": consumption_cmd, "publicacoes": deploys_cmd}[a.medida](a, Path(tmp))


if __name__ == "__main__":
    raise SystemExit(main())
