"""O OpsHub já teve outro nome. Este é o único arquivo do painel que ainda o conhece, para que quem instalou antes não perca nada.

Uma instalação nova nunca usa o nome antigo. Numa que já existia continuam com ele só as coisas que não dá para renomear com tudo no ar:
a rede do Docker, as pastas de dados que já estão no disco e o que já roda num cluster. O resto é lido dos dois jeitos."""
import json
import re
from pathlib import Path

NAME = "opshub"
OLD = "terabits"

# Entram na conta que gera as chaves do cofre. Trocar qualquer uma deixa ilegível tudo o que já está cifrado no banco.
VAULT_ENC, VAULT_MAC, VAULT_ATTEST = b"terabits-enc", b"terabits-mac", b"terabits-attest"

REPO_FILE = f"{OLD}.toml"
COMMIT_STATUS = f"{OLD}/deploy"
METRICS_JOB = f"{OLD}-panel"
_FLAG = "old_names"
TOFU = Path(__file__).resolve().parent.parent / "infra" / "tofu"
_METRIC = re.compile(rf"^(# (?:HELP|TYPE) )?{NAME}_", re.M)


def remember(db) -> None:
    """Na primeira vez que esta versão abre o banco, anota se a instalação já existia e guarda nos clusters dela o nome que já está em uso lá."""
    if db.one("SELECT 1 FROM settings WHERE key=?", (_FLAG,)):
        return
    old = bool(db.one("SELECT 1 FROM users LIMIT 1"))
    if old:
        db.x("UPDATE servers SET kube_mark=?, kube_namespace=COALESCE(NULLIF(kube_namespace,''),?) WHERE kind='kubernetes'", (OLD, OLD))
        if db.setting("migration_prefix") == OLD:       # era só o padrão que o formulário gravava; cada plano guarda o prefixo dele
            db.set_setting("migration_prefix", NAME)
        ansible = json.loads(db.setting("ansible_values") or "{}")
        if ansible.get("registry_enabled"):             # só o que difere do padrão é gravado, e o padrão mudou: o registry do servidor tem este usuário
            db.set_setting("ansible_values", json.dumps({"registry_user": OLD, **ansible}))
        for w in db.q("SELECT id, vars FROM infra_workspaces WHERE path=? AND COALESCE(var_file,'')='' AND last_plan_id IS NOT NULL", (str(TOFU),)):
            values = json.loads(w["vars"] or "{}")      # o prefixo dos recursos também mudou de padrão, e trocá-lo faria o OpenTofu recriar os servidores
            db.x("UPDATE infra_workspaces SET vars=? WHERE id=?", (db.seal(json.dumps({"name": OLD, **values})), w["id"]))
    db.set_setting(_FLAG, "1" if old else "")


def is_old(db) -> bool:
    return db.setting(_FLAG) == "1"


def label(labels, key):
    """Rótulo do Docker, com o nome de hoje ou o antigo."""
    return labels.get(f"{NAME}.{key}", labels.get(f"{OLD}.{key}"))


def data_folder(base, leaf) -> str:
    """Pasta de dados de um banco ou serviço dentro de um local, como caminho relativo. Se já houver dados com esse nome na pasta antiga, são eles que valem."""
    try:
        kept = Path(base, OLD, leaf).is_dir() and not Path(base, NAME, leaf).exists()
    except OSError:         # local de outro dono: quem instala agora começa na pasta nova
        kept = False
    return f"{OLD if kept else NAME}/{leaf}"


def own_folder(base, data_base, *leaves):
    """O caminho relativo de `data_base`, se for mesmo uma pasta que o painel criou em `base`; senão None."""
    return next((rel for root in (NAME, OLD) for leaf in leaves if data_base == f"{base}/{(rel := f'{root}/{leaf}')}"), None)


def is_data_folder(rel, prefix="") -> bool:
    return bool(re.fullmatch(rf"({NAME}|{OLD})/{prefix}[a-z0-9-]+", rel))


def with_old_metrics(text) -> str:
    """As mesmas métricas também com o nome antigo: um Prometheus que ainda não releu a configuração continua avisando."""
    return text + "\n".join(_METRIC.sub(lambda m: f"{m[1] or ''}{OLD}_", ln) for ln in text.splitlines() if _METRIC.match(ln)) + "\n"
