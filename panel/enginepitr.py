"""O histórico de um PostgreSQL no Docker, para voltar a um minuto exato.

O banco guarda cada mudança (WAL) em uma pasta à parte, junto com cópias completas feitas de tempos em tempos. Um momento é remontado em um
banco de ensaio isolado: a cópia completa anterior a ele mais as mudanças até aquele instante. O banco que está no ar não é tocado."""
import json
import re
import time
from typing import Any

from . import legacy
from .engine_env import env_file
from .part import Part

RECOVERING, READY, SHORT, DEAD = "recovering", "ready", "short", "dead"       # como está o banco de ensaio; short = o histórico acaba antes do momento pedido
HISTORY = "/opsteira-historico"        # onde a pasta aparece dentro do container do banco
# Um banco que já estava no ar antes da mudança de nome continua com a pasta no lugar em que ela foi montada
_FIND = "for h in " + " ".join((HISTORY, *legacy.PITR_FOLDERS)) + "; do [ ! -d \"$h\" ] || break; done"
SEGMENT_SECONDS = 60                 # com movimento, no máximo um minuto fica fora do histórico
# O nome de cada cópia completa é o segundo seguinte ao fim dela, o primeiro para onde dá para voltar.
# Um arquivo que já está guardado e é igual conta como guardado: o banco pode pedir de novo depois de uma queda.
_ARCHIVE = f'f={HISTORY}/wal/%f.gz; if [ -f "$f" ]; then gzip -dc "$f" | cmp -s - "%p"; else gzip -c "%p" > "$f.tmp" && sync "$f.tmp" && mv "$f.tmp" "$f"; fi'
_PREPARE = f'''set -e; cd {HISTORY}
if [ "$1" = novo ] && [ -d base ]; then rm -rf anterior; mkdir anterior; mv wal base anterior/; touch anterior; fi
mkdir -p wal base; chown postgres:postgres . wal base; chmod 700 .'''
_BASE = f'''set -e; {_FIND}; cd "$h/base"; rm -rf ./*.tmp; umask 077
pg_basebackup -U "$1" -w -D nova.tmp -Ft -z -X none --checkpoint=fast
[ "$(ls nova.tmp/*.tar.gz | wc -l)" = 1 ] || {{ echo "este banco usa tablespaces, e o histórico não copia essas pastas"; exit 1; }}
tar xzOf nova.tmp/base.tar.gz backup_label | sed -n 's/^START WAL LOCATION: .*(file \\([0-9A-F]*\\)).*/\\1/p' > nova.tmp/inicio
[ -s nova.tmp/inicio ]; n=$(($(date +%s) + 1)); mv nova.tmp "$n"; echo "pronta $n"'''
# Fica a cópia completa mais nova que ainda alcança o começo do prazo, com todas as que vieram depois dela.
_PRUNE = f'''set -e; {_FIND}; cd "$h/base"; keep=
[ ! -d ../anterior ] || [ "$(stat -c %Y ../anterior)" -gt "$1" ] || rm -rf ../anterior
for b in $(ls | grep -E '^[0-9]+$' | sort -n); do [ "$b" -gt "$1" ] || keep=$b; done
for b in $(ls | grep -E '^[0-9]+$' | sort -n); do [ -z "$keep" ] || [ "$b" -ge "$keep" ] || rm -rf "./$b"; done
first=$(ls | grep -E '^[0-9]+$' | sort -n | head -n 1); [ -n "$first" ] || exit 0
pg_archivecleanup -x .gz "$h/wal" "$(cat "$first/inicio")"'''
_LIST = f'{_FIND}; cd "$h" && ls base && du -sk . | cut -f1'
_REPLAY = f'''set -e; b=$1; shift; mkdir -p "$PGDATA"; tar xzf "{HISTORY}/base/$b/base.tar.gz" -C "$PGDATA"
rm -f "$PGDATA/standby.signal"; touch "$PGDATA/recovery.signal"; chown -R postgres:postgres "$PGDATA"; chmod 700 "$PGDATA"
exec docker-entrypoint.sh "$@"'''


class PitrEngineMixin(Part):
    def _image_command(self, image):
        """O comando da imagem. Algumas, como as que trazem extensões, passam opções próprias que não podem se perder."""
        rc, out = self._run(["image", "inspect", "--format", "{{json .Config.Cmd}}", image], timeout=15)
        cmd = json.loads(out) if rc == 0 and out.strip().startswith("[") else []
        return cmd if cmd and cmd[0] == "postgres" else ["postgres"]

    def history_command(self, image) -> list[Any]:
        return [*self._image_command(image), "-c", "archive_mode=on", "-c", f"archive_command={_ARCHIVE}", "-c", f"archive_timeout={SEGMENT_SECONDS}", "-c", "wal_level=replica"]

    def history_prepare(self, image, history, fresh=False) -> tuple[bool, Any]:
        """Com `fresh`, o banco é outro: o histórico do antigo não serve para ele e fica separado até o prazo acabar."""
        rc, out = self._run(["run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh", *self._mount_args(history, HISTORY), image, "-c", _PREPARE, "sh", "novo" if fresh else ""], timeout=300)
        return rc == 0, out.strip()[-400:]

    def _as_postgres(self, container, args, timeout=60) -> tuple[bool, Any]:
        rc, out = self._run(["exec", "-u", "postgres", container, *args], timeout=timeout)
        return rc == 0, out

    def _ask(self, container, user, sql, timeout=60):
        ok, out = self._as_postgres(container, ["psql", "-U", user, "-d", "template1", "-v", "ON_ERROR_STOP=1", "-qAtc", sql], timeout)
        return out.strip() if ok else ""

    def history_base(self, container, user) -> tuple[Any, Any]:
        """Cópia completa, com o banco no ar. Devolve (ok, erro)."""
        ok, out = self._as_postgres(container, ["sh", "-c", _BASE, "sh", user], timeout=6 * 3600)
        return ok and bool(re.search(r"^pronta \d+$", out, re.M)), out.strip()[-400:]

    def history_prune(self, container, oldest) -> tuple[bool, Any]:
        return self._as_postgres(container, ["sh", "-c", _PRUNE, "sh", str(int(oldest))], timeout=600)

    def history_list(self, container, image, history) -> tuple[list[Any], int] | None:
        """(momentos das cópias completas, bytes ocupados), ou None quando não deu para ler. Funciona também com o banco parado."""
        ok, out = self._as_postgres(container, ["sh", "-c", _LIST])
        if not ok:
            rc, out = self._run(["run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh", *self._mount_args(history, HISTORY, True), image, "-c", _LIST], timeout=60)
            ok = rc == 0
        lines = out.split()
        if not ok or not lines or not lines[-1].isdigit():
            return None
        return sorted(int(x) for x in lines[:-1] if x.isdigit()), int(lines[-1]) * 1024

    def history_health(self, container, user) -> tuple[Any, ...] | None:
        """(última mudança guardada, última falha), em segundos desde 1970; 0 = nunca. None quando o banco não respondeu."""
        out = self._ask(container, user, "SELECT coalesce(extract(epoch FROM last_archived_time), 0)::bigint || ' ' || coalesce(extract(epoch FROM last_failed_time), 0)::bigint FROM pg_stat_archiver")
        return tuple(map(int, out.split())) if re.fullmatch(r"\d+ \d+", out) else None

    def history_flush(self, container, user, seconds=60) -> bool:
        """Fecha o arquivo de mudanças em uso e espera ele ser guardado. O comando vazio deixa uma marca depois do momento pedido: é ela que diz onde parar."""
        self._ask(container, user, "SELECT txid_current()")
        name, end = self._ask(container, user, "SELECT pg_walfile_name(pg_switch_wal())"), time.monotonic() + seconds
        while name and time.monotonic() < end:
            if self._ask(container, user, "SELECT left(last_archived_wal, 24) FROM pg_stat_archiver") >= name:
                return True
            time.sleep(0.3)
        return False

    def cluster_bytes(self, container, user) -> int:
        out = self._ask(container, user, "SELECT sum(pg_database_size(oid))::bigint FROM pg_database")
        return int(out) if out.isdigit() else 0

    def history_replay(self, name, image, env, history, base, until=None) -> tuple[bool, Any]:
        """Liga o banco de ensaio e deixa ele refazer as mudanças até `until` (data e hora em UTC) ou, sem isso, até a última guardada."""
        self.drop_trial(name)
        target = ["-c", f"recovery_target_time={until}", "-c", "recovery_target_action=promote"] if until else []
        cmd = [*self._image_command(image), "-c", f'restore_command=gzip -dc "{HISTORY}/wal/%f.gz" > "%p"', *target, "-c", "archive_mode=off"]
        with env_file({**env, "PGDATA": "/opsteira-ensaio/dados"}) as ef:
            rc, out = self._run(["run", "-d", "--name", name, "--network", "none", "--memory", "1g", "--label", "opsteira.trial=1", *self._log_args(), "--env-file", ef, "-v", "/opsteira-ensaio",
                                 *self._mount_args(history, HISTORY, True), "--entrypoint", "sh", image, "-c", _REPLAY, "sh", str(base), *cmd], timeout=300)
        return rc == 0, out.strip()[-600:]

    def history_state(self, name, user):
        """(situação do banco de ensaio, detalhe). Pronto: o horário da última mudança refeita. Parado: o motivo."""
        out = self._ask(name, user, "SELECT pg_is_in_recovery() || ' ' || coalesce(extract(epoch FROM pg_last_xact_replay_timestamp()), 0)::bigint", 20)
        if out.startswith("false "):
            return READY, int(out.split()[1])
        if out or self.status(name) in ("running", "created"):
            return RECOVERING, ""
        logs = self.logs(name, 40)
        fatal = re.findall(r"(?:FATAL|ERROR|PANIC): +(.+)", logs)
        return (SHORT if "before configured recovery target was reached" in logs else DEAD), (fatal or [logs.strip()])[-1][-300:]
