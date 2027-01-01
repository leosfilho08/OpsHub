"""A Opsteira já teve outros nomes. Este é o único arquivo do painel que ainda os conhece, para que quem instalou antes não perca nada.

Uma instalação nova nunca usa um nome antigo. Numa que já existia continuam com o nome da época só as coisas que não dá para renomear com tudo no ar:
a rede do Docker, as pastas de dados que já estão no disco e o que já roda num cluster. O resto é lido de todos os jeitos."""
import json
import re
from pathlib import Path

NAME = "opsteira"
FORMER = ("opshub", "terabits")         # do mais novo para o mais antigo
NAMES = (NAME, *FORMER)

# Entram na conta que gera as chaves do cofre. Trocar qualquer uma deixa ilegível tudo o que já está cifrado no banco.
VAULT_ENC, VAULT_MAC, VAULT_ATTEST = b"terabits-enc", b"terabits-mac", b"terabits-attest"
# Ninguém vê estes três, e trocá-los quebraria algo em quem já usa: o cofre embutido que já está no banco (também ao voltar de versão),
# o aparelho que o Bitwarden já conhece e a conversa com as rotinas que continuam rodando durante uma atualização.
HOSTED_VAULT, DEVICE, QUEUE = "opshub-cofre", "opshub", "opshub"

REPO_FILES = tuple(f"{n}.toml" for n in FORMER)
COMMIT_STATUSES = tuple(f"{n}/deploy" for n in FORMER)
METRICS_JOBS = tuple(f"{n}-panel" for n in FORMER)
DB_READERS = ("opshub_leitura",)
PITR_FOLDERS = ("/opshub-historico",)
ANY = "|".join(NAMES)
_BORN, _FIRST_CHANGE = "born_as", "old_names"       # o segundo é a anotação da primeira mudança de nome: "1" = já existia antes dela
TOFU = Path(__file__).resolve().parent.parent / "infra" / "tofu"
_METRIC = re.compile(rf"^(# (?:HELP|TYPE) )?{NAME}_", re.M)


def remember(db) -> None:
    """Na primeira vez que esta versão abre o banco, anota com que nome a instalação nasceu e guarda o que já está em uso com ele."""
    if db.one("SELECT 1 FROM settings WHERE key=?", (_BORN,)):
        return
    born, skipped = NAME, tuple[str, ...]()
    noted = db.one("SELECT value FROM settings WHERE key=?", (_FIRST_CHANGE,))
    if noted:
        born, skipped = ("terabits" if noted["value"] == "1" else "opshub"), ("opshub",)
    elif db.one("SELECT 1 FROM users LIMIT 1"):
        born, skipped = "terabits", ("terabits", "opshub")
    for name in skipped:            # do mais antigo para o mais novo: o que um já marcou o seguinte não muda
        _keep(db, name)
    db.set_setting(_BORN, born)


def _keep(db, name) -> None:
    db.x("UPDATE servers SET kube_mark=COALESCE(NULLIF(kube_mark,''),?), kube_namespace=COALESCE(NULLIF(kube_namespace,''),?) WHERE kind='kubernetes'", (name, name))
    if db.setting("migration_prefix") == name:      # era só o padrão que o formulário gravava; cada plano guarda o prefixo dele
        db.set_setting("migration_prefix", NAME)
    ansible = json.loads(db.setting("ansible_values") or "{}")
    if ansible.get("registry_enabled"):             # só o que difere do padrão é gravado, e o padrão mudou: o registry do servidor tem este usuário
        db.set_setting("ansible_values", json.dumps({"registry_user": name, **ansible}))
    for w in db.q("SELECT id, vars FROM infra_workspaces WHERE path=? AND COALESCE(var_file,'')='' AND last_plan_id IS NOT NULL", (str(TOFU),)):
        values = json.loads(w["vars"] or "{}")      # o prefixo dos recursos também mudou de padrão, e trocá-lo faria o OpenTofu recriar os servidores
        db.x("UPDATE infra_workspaces SET vars=? WHERE id=?", (db.seal(json.dumps({"name": name, **values})), w["id"]))


def born_as(db) -> str:
    """O nome do projeto quando esta instalação foi feita."""
    return db.setting(_BORN) or NAME


def is_old(db) -> bool:
    return born_as(db) != NAME


def label(labels, key):
    """Rótulo do Docker, com o nome de hoje ou um antigo."""
    return next((labels[k] for n in NAMES if (k := f"{n}.{key}") in labels), None)


def marks(key) -> list[str]:
    """O mesmo rótulo com cada nome, para procurar sobras: o Docker junta filtros com «e», então é uma consulta para cada um."""
    return [f"{n}.{key}" for n in NAMES]


def data_folder(base, leaf) -> str:
    """Pasta de dados de um banco ou serviço dentro de um local, como caminho relativo. Se já houver dados com esse nome em uma pasta antiga, são eles que valem."""
    for name in NAMES:
        try:
            if Path(base, name, leaf).is_dir():
                return f"{name}/{leaf}"
        except OSError:         # local de outro dono: quem instala agora começa na pasta nova
            break
    return f"{NAME}/{leaf}"


def own_folder(base, data_base, *leaves):
    """O caminho relativo de `data_base`, se for mesmo uma pasta que o painel criou em `base`; senão None."""
    return next((rel for root in NAMES for leaf in leaves if data_base == f"{base}/{(rel := f'{root}/{leaf}')}"), None)


def is_data_folder(rel, prefix="") -> bool:
    return bool(re.fullmatch(rf"({ANY})/{prefix}[a-z0-9-]+", rel))


def with_old_metrics(text, born) -> str:
    """As mesmas métricas também com os nomes que esta instalação já usou: um Prometheus que ainda não releu a configuração continua avisando."""
    used = FORMER[:FORMER.index(born) + 1]
    lines = [ln for ln in text.splitlines() if _METRIC.match(ln)]
    return text + "".join(_METRIC.sub(rf"\g<1>{name}_", ln) + "\n" for name in used for ln in lines)
