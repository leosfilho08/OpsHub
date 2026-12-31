"""Por que um banco não fica no ar: lê o que o Docker e o próprio banco disseram e responde com a causa e o que fazer, em palavras comuns."""
import json
import re
from typing import Any

from .dbengines import DB_ENGINES, MONGO_NO_AVX, needs_avx
from .diagnose import redact

STEADY = 15                 # segundos no ar sem cair para deixar de contar como "reiniciando"
# O que pode haver na pasta de dados de um banco que nunca ligou.
EMPTY = {"", "lost+found", "mongod.lock", "diagnostic.data", "journal"}
# Paradas a pedido: 0 é a normal; 137 e 143, as do Docker quando o banco demora a parar.
ON_PURPOSE = (0, 137, 143)
KEEP = "Os dados continuam guardados: não apague a pasta nem o volume."

OTHER_VERSION = (r"Wrong mongod version|unsupported WiredTiger file version|database files are incompatible with server|initialized by PostgreSQL version|Can't handle RDB format version"
                 r"|Invalid MySQL server (?:down|up)grade|Cannot (?:down|up)grade (?:from|server)|Unsupported redo log format|redo log (?:was created|format)")
# (como aparece no log, título, causa, o que fazer)
RULES = [
    (r"Linux kernel versions? .{0,80}known incompatibility", "Versão incompatível com o Linux do servidor",
     "Esta versão do MongoDB se recusa a ligar no kernel deste servidor, por um defeito conhecido entre os dois.",
     ["Use o MongoDB 7, que liga nesse kernel.", "Se o banco já tem dados, atualize o sistema e reinicie o servidor; se continuar, restaure um backup em um banco novo na versão 7."]),
    (OTHER_VERSION, "Dados de outra versão",
     "A pasta de dados já tinha arquivos de um banco de outra versão, e esta versão não consegue abri-los.",
     ["Crie um banco com outro nome para começar do zero, ou na versão que gravou os dados para recuperá-los.", KEEP]),
    (r"No space left on device|ENOSPC|Disk is full", "Disco cheio", "Não há espaço livre no disco onde ficam os dados do banco.",
     ["Libere espaço: em Containers, limpe as imagens e o cache de build que ninguém usa.", "Depois, clique em Tentar de novo."]),
    (r"initialize specified but the data directory has files|data directory .{0,120} has files in it|exists but is not empty", "Pasta de dados ocupada",
     "A pasta de dados tem arquivos que não são de um banco pronto; pode ser uma criação interrompida no meio.",
     ["Crie o banco com outro nome, ou em outro local de armazenamento.", KEEP]),
    (r"Read-only file system", "Pasta só para leitura", "O banco não consegue gravar, porque o disco dos dados está só para leitura.",
     ["Confira o disco em Armazenamento. Um disco com defeito, ou um Windows que não foi desligado por completo, costuma ficar assim.", "Depois de acertar, clique em Tentar de novo."]),
    (r"Permission denied|Operation not permitted|wrong ownership|could not change (?:permissions|ownership)", "Sem permissão na pasta de dados",
     "O banco não tem permissão para usar a pasta de dados. Acontece em discos NTFS, exFAT e pastas de rede, que não aceitam o dono que o banco precisa.",
     ["Use um local de armazenamento em um disco do Linux (ext4 ou xfs), ou o volume do Docker.", "Se a pasta foi mexida à mão, devolva o dono dela ao banco."]),
    (r"WT_PANIC|WiredTiger\.turtle|corrupt|Bad file format|Short read or OOM|invalid (?:primary )?checkpoint|Aborting\.\.\. .*InnoDB", "Dados danificados",
     "O banco encontrou arquivos de dados danificados, o que costuma vir de um desligamento no meio de uma gravação.",
     ["Restaure o último backup, em Backups, em um banco novo.", KEEP]),
    (r"Address already in use|port is already allocated", "Porta ocupada", "A porta do banco já está em uso por outro programa neste servidor.",
     ["Veja na tela Rede quem usa a porta e pare esse programa.", "Depois, clique em Tentar de novo."]),
]
_NOISE = re.compile(r"^(?:\d{4}-\d\d-\d\d[T ][\d:.]+(?:Z| UTC)?\s+(?:\[\d+\]\s+)?)+")


def failing(fate):
    """Está caindo sozinho? Um banco parado por alguém não conta."""
    return fate["status"] == "restarting" or fate["status"] in ("exited", "dead") and (fate["oom"] or fate["exit"] not in ON_PURPOSE)


def _plain(line):
    """Uma linha do log sem a data; o MongoDB escreve em JSON, e só a mensagem interessa."""
    line = _NOISE.sub("", line).strip()
    if line.startswith('{"t":'):
        try:
            d = json.loads(line)
            error = (d.get("attr") or {}).get("error")
            return d.get("s", ""), f"{d.get('msg', '')}: {error}" if error else str(d.get("msg", ""))
        except ValueError:
            pass
    return "", line


def _evidence(log, rx=None):
    """A linha que mostra o motivo: a que a regra reconheceu ou a última que fala em erro."""
    lines = [_plain(x) for x in (log or "").splitlines() if x.strip()]
    if rx:
        return next((t for _, t in lines if re.search(rx, t, re.I)), "")
    return next((t for s, t in reversed(lines) if s in ("F", "E") or not s and re.search(r"error|fatal|illegal|cannot|can't|failed", t, re.I)), "")


def explain(engine, image, fate, log):
    """{title, cause, fix[], evidence, switch_to}. `switch_to`: a versão que resolve, quando o banco ainda não tem dados."""
    label = DB_ENGINES[engine]["label"]

    def answer(title, cause, fix, evidence="", switch_to="") -> dict[str, Any]:
        return {"title": title, "cause": cause, "fix": fix, "evidence": redact(evidence)[:300], "switch_to": switch_to}

    if engine == "mongo" and needs_avx(image) and (fate["exit"] == 132 or re.search(r"requires a CPU with AVX", log or "")):
        old = MONGO_NO_AVX.split(":")[1]
        return answer("Processador sem AVX", "O MongoDB 5 e os mais novos só ligam em um processador com a instrução AVX, e o deste servidor (ou da máquina virtual) não oferece.",
                      [f"Use o MongoDB {old}, que liga sem AVX. Ele não recebe mais correções de segurança do fabricante, então deixe o banco só na rede interna.",
                       "Se é uma máquina virtual, dá para manter a versão nova: desligue-a, escolha o tipo de processador «host» (Proxmox, KVM) ou libere o AVX no programa de virtualização, e ligue de novo."],
                      _evidence(log, r"AVX|Illegal instruction"), old)
    if fate["oom"]:
        return answer("Faltou memória", f"O {label} passou do limite de memória do container e foi encerrado.", ["Aumente a memória em Limites, nesta página.", "Confira em Monitoramento se o servidor tem memória livre."])
    for rx, title, cause, fix in RULES:
        if re.search(rx, log or "", re.I):
            return answer(title, cause, fix, _evidence(log, rx), "7" if "kernel" in rx and not re.search(r":7(\.|$|-)", image) else "")
    code = f" (código {fate['exit']})" if fate["exit"] else ""
    return answer("O banco liga e cai" if fate["exit"] or log else "O banco não ficou no ar", f"O {label} encerra logo depois de ligar{code}, e o painel não reconheceu o motivo.",
                  ["Abra os logs do banco: a causa costuma estar nas últimas linhas.", KEEP], _evidence(log))
