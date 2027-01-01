"""Locais de armazenamento: discos/pastas do computador do painel onde bancos e serviços do catálogo guardam seus dados.

Por que existe: o volume nomeado do Docker cai no disco do sistema e a pessoa não escolhe onde. Aqui o administrador cadastra pastas
(ex.: /mnt/ssd1) e, ao instalar, escolhe o local. O painel só grava em `<local>/opsteira/<nome>/…`.

Proteções: caminho absoluto sem caracteres perigosos; nunca raiz, pastas do sistema ou do próprio Docker; o disco precisa estar montado
(se ele desmontar depois, a instalação é recusada em vez de gravar no disco do sistema sem avisar); sistemas de arquivos sem permissões Linux
(NTFS, exFAT, FAT, CIFS) são bloqueados para bancos de dados.

Pasta que não existe: o painel cria. Onde o usuário dele não pode gravar, a criação é feita pelo Docker, que já roda como root, e só depois que um
administrador vê o caminho e confirma com a própria senha do painel. A senha do sistema nunca é pedida.
"""
import os
import re
import time
from typing import Any

from .area import Area
from . import security

PROC_MOUNTS = "/proc/mounts"      # trocado nos testes
PATH_OK = re.compile(r"^/[A-Za-z0-9._@+/-]{1,200}$")
FORBIDDEN: tuple[str, ...] = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var/lib/docker", "/var/run", "/snap", "/tmp")
NO_CREATE = ("/var/lib", "/var/log", "/var/cache", "/var/spool", "/var/mail", "/var/backups")   # guardam dados de outros programas: não criamos nada ali
TEMPORARY: tuple[str, ...] = ("/var/tmp", "/tmp")       # o sistema apaga sozinho arquivos antigos destas pastas
BLOCK_FS = {"ntfs": "NTFS", "ntfs3": "NTFS", "fuseblk": "NTFS/exFAT (fuseblk)", "exfat": "exFAT", "vfat": "FAT", "msdos": "FAT", "cifs": "CIFS/SMB", "smb3": "CIFS/SMB", "9p": "9p", "vboxsf": "pasta compartilhada do VirtualBox"}
WARN_FS = {"nfs": "NFS", "nfs4": "NFS", "fuse.sshfs": "SSHFS", "fuse.mergerfs": "mergerfs"}
PSEUDO = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2", "overlay", "squashfs", "securityfs", "debugfs", "tracefs", "configfs", "fusectl", "mqueue",
          "hugetlbfs", "pstore", "bpf", "autofs", "binfmt_misc", "efivarfs", "ramfs", "nsfs", "rpc_pipefs", "fuse.lxcfs", "fuse.gvfsd-fuse", "fuse.portal"}


def _unescape(s) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def read_mounts() -> list[Any]:
    out = []
    try:
        with open(PROC_MOUNTS) as f:
            for ln in f:
                p = ln.split()
                if len(p) >= 3:
                    out.append((p[0], _unescape(p[1]), p[2]))
    except OSError:
        pass
    return out


def covering_mount(path):
    """Montagem que contém `path` (a de ponto de montagem mais longo)."""
    best = ("", "/", "")
    for dev, mp, fs in read_mounts():
        if (path == mp or path.startswith(mp.rstrip("/") + "/") or mp == "/") and len(mp) >= len(best[1]):
            best = (dev, mp, fs)
    return best


def is_temporary(path) -> bool:
    return any(str(path) == t or str(path).startswith(t + "/") for t in TEMPORARY)


def validate_path(path):
    if not isinstance(path, str) or not PATH_OK.match(path) or "//" in path or "/./" in path or path.endswith("/.") or "/../" in path or path.endswith("/.."):
        raise ValueError("caminho inválido: use um caminho absoluto, só com letras, números e . _ @ + - (sem espaços nem vírgulas)")
    path = path.rstrip("/") or "/"
    if path == "/":
        raise ValueError("a raiz do sistema não pode ser um local de armazenamento")
    if path == "/var/tmp" or path.startswith("/var/tmp/"):
        raise ValueError("/var/tmp é uma pasta temporária: o sistema pode apagar arquivos antigos dela sozinho. Use outra pasta, como /srv/opsteira")
    for p in (path, os.path.realpath(path)):       # o atalho /mnt/x -> /etc também é /etc
        if p == "/":
            raise ValueError("este caminho é um atalho para a raiz do sistema e não pode ser usado")
        for f in FORBIDDEN:
            if _inside(p, f):
                raise ValueError(f"{f} é pasta do sistema e não pode ser usada")
    return path


def _inside(path, base) -> bool:
    return path == base or path.startswith(base + "/")


def can_write(folder) -> bool:
    return os.access(folder, os.W_OK | os.X_OK)


def nearest_folder(path):
    """A pasta mais funda de `path` que já existe."""
    while path != "/":
        try:
            os.stat(path)
            return path
        except (FileNotFoundError, NotADirectoryError):
            path = os.path.dirname(path)
        except PermissionError:
            raise ValueError(f"o painel não tem permissão para abrir {os.path.dirname(path)}, então não consegue conferir o que há dentro. Escolha outra pasta") from None
        except OSError as e:
            raise ValueError(f"não consegui ler {path}: {e.strerror}. O disco está com problema?") from None
    return path


def plan(path) -> dict[str, Any]:
    """O que falta para usar `path`: nada, criar a pasta, ou criar com autorização. Não altera nada."""
    real = os.path.realpath(path)
    base = nearest_folder(real)
    if not os.path.isdir(base):
        raise ValueError(f"{base} é um arquivo, não uma pasta")
    exists, state = base == real, probe(base)
    if not exists and any(_inside(real, f) for f in NO_CREATE):
        raise ValueError("esta pasta fica dentro de uma área usada por outros programas do sistema. Use outra, como /srv/opsteira")
    return {"path": path, "real": real, "exists": exists, "parent": base, "needs_permission": not exists and not can_write(base),
            "system_disk": state["system_disk"], "looks_unmounted": not exists and state["system_disk"] and real.startswith(("/mnt/", "/media/")),
            "mountpoint": state["mountpoint"], "device": state["device"], "fstype": state["fstype"], "free": state["free"], "blocked": state["blocked"]}


def probe(path) -> dict[str, Any]:
    """Estado atual de um caminho: existe, onde está montado, sistema de arquivos, espaço livre e avisos."""
    info = {"path": path, "exists": False, "mountpoint": "", "device": "", "fstype": "", "total": 0, "free": 0, "system_disk": False, "blocked": "", "warning": ""}
    try:
        real = os.path.realpath(path)
    except OSError:
        return info
    info["exists"] = os.path.isdir(real)
    if not info["exists"]:
        return info
    dev, mp, fs = covering_mount(real)
    info.update(mountpoint=mp, device=dev, fstype=fs, system_disk=(mp == "/"))
    try:
        st = os.statvfs(real)
        info["total"], info["free"] = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    except OSError:
        pass
    if fs in BLOCK_FS:
        info["blocked"] = f"sistema de arquivos {BLOCK_FS[fs]} não guarda permissões Linux; PostgreSQL, MySQL e outros bancos falham ou corrompem. Formate o disco em ext4 ou xfs."
    elif fs in WARN_FS:
        info["warning"] = f"{WARN_FS[fs]} é disco de rede: bancos de dados ficam lentos e podem corromper se a rede cair. Prefira um disco local."
    elif is_temporary(path):
        info["warning"] = "pasta temporária: o sistema pode apagar arquivos antigos daqui sozinho."
    elif info["system_disk"]:
        info["warning"] = "este caminho está no disco do sistema (/), não em um disco separado."
    return info


def discover() -> list[Any]:
    """Discos/partições montados que servem de candidatos (somente leitura; nada é alterado)."""
    seen, out = set(), []
    for dev, mp, fs in read_mounts():
        if fs in PSEUDO or mp in seen or mp.startswith(("/boot", "/snap", "/var/lib/docker", "/run", "/sys", "/proc", "/dev")) or is_temporary(mp):
            continue
        if not (dev.startswith("/dev/") or fs in BLOCK_FS or fs in WARN_FS or fs.startswith("fuse")):
            continue
        if dev.startswith("/dev/loop"):
            continue
        seen.add(mp)
        try:
            st = os.statvfs(mp)
            total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        except OSError:
            continue
        out.append({"device": dev, "mountpoint": mp, "fstype": fs, "total": total, "free": free, "system_disk": mp == "/",
                    "blocked": fs in BLOCK_FS, "suggestion": {"/": "/srv/opsteira"}.get(mp, mp + "/opsteira" if mp in ("/home", "/var", "/srv", "/opt") else mp)})
    return sorted(out, key=lambda x: x["mountpoint"])


class StorageMixin(Area):
    def _loc(self, loc_id):
        r = self.db.one("SELECT * FROM storage_locations WHERE id=?", (loc_id,))
        if not r:
            raise self.Error("local de armazenamento não encontrado", 404)
        return r

    def storage_locations(self) -> list[Any]:
        out = []
        for r in self.db.q("SELECT * FROM storage_locations ORDER BY name"):
            pr = probe(r["path"])
            used = (self.db.one("SELECT COUNT(*) n FROM databases WHERE storage_id=?", (r["id"],))["n"]
                    + self.db.one("SELECT COUNT(*) n FROM services WHERE storage_id=?", (r["id"],))["n"])
            problem = self.storage_problem(r, pr)
            out.append({"id": r["id"], "name": r["name"], "path": r["path"], "note": r["note"], "mountpoint": pr["mountpoint"], "device": pr["device"], "fstype": pr["fstype"],
                        "total": pr["total"], "free": pr["free"], "in_use": used, "ok": not problem, "missing": not pr["exists"] and not self._disk_gone(r), "problem": problem, "warning": pr["warning"], "system_disk": pr["system_disk"], "temporary": is_temporary(r["path"])})
        return out

    @staticmethod
    def _disk_gone(loc) -> bool:
        """O disco onde o local foi cadastrado não está mais montado?"""
        return bool(loc["mountpoint"]) and loc["mountpoint"] != "/" and covering_mount(os.path.realpath(loc["path"]))[1] != loc["mountpoint"]

    def storage_problem(self, loc, pr=None):
        """Motivo pelo qual NÃO se pode instalar neste local agora ('' = tudo certo)."""
        pr = pr or probe(loc["path"])
        if self._disk_gone(loc):
            return f"o disco que estava em {loc['mountpoint']} não está montado; gravar agora iria para o disco do sistema"
        if not pr["exists"]:
            return "a pasta não existe mais"
        if pr["blocked"]:
            return pr["blocked"]
        return ""

    def storage_discover(self, actor) -> list[Any]:
        self.require(actor, "admin")
        return discover()

    def _storage_plan(self, path):
        try:
            p = plan(validate_path(str(path or "").strip()))
        except ValueError as e:
            raise self.Error(str(e)) from None
        if p["blocked"]:
            raise self.Error(p["blocked"])
        return p

    def storage_check(self, actor, path):
        """O que vai acontecer se este caminho for cadastrado (a tela mostra enquanto a pessoa escreve)."""
        self.require(actor, "admin")
        return self._storage_plan(path)

    def _storage_create(self, actor, p, d, ip) -> None:
        """Cria a pasta do plano `p`, se faltar. Sem permissão, só com a senha do administrador e para o caminho que ele viu na tela."""
        if p["exists"]:
            return
        if p["needs_permission"]:
            if d.get("authorize") != p["real"] or not str(d.get("password") or ""):
                raise self.Error(f"criar {p['real']} precisa da sua autorização", 403, {"need_authorization": True, "plan": p})
            self._terminal_throttle(actor["username"])
            u = self.db.one("SELECT pass_hash FROM users WHERE id=?", (actor["id"],))
            if not u or not security.verify_password(str(d["password"]), u["pass_hash"]):
                self._tfail.setdefault(actor["username"], []).append(time.time())
                self.db.audit(actor["username"], "armazenamento.autorizacao_falhou", p["real"], "senha incorreta", ip)
                raise self.Error("senha incorreta", 403, {"need_authorization": True, "plan": p})
            ok, out = self.engine.create_folder(p["real"], os.getuid(), os.getgid())
            how = "criada pelo Docker, com autorização do administrador"
        else:
            how = "criada pelo painel"
            try:
                os.makedirs(p["real"], mode=0o755, exist_ok=True)
                ok, out = True, ""
            except OSError as e:
                ok, out = False, e.strerror
        if ok and not os.path.isdir(p["real"]):
            ok, out = False, "o Docker respondeu que criou, mas a pasta não apareceu neste computador. Isso acontece com o Docker Desktop e com o Docker instalado por snap, que não enxergam todas as pastas"
        if not ok:
            raise self.Error(f"não consegui criar {p['real']}: {out}", 500)
        self.db.audit(actor["username"], "armazenamento.pasta_criada", p["real"], how, ip)

    def storage_create_folder(self, actor, loc_id, d, ip="") -> None:
        """Recria a pasta de um local já cadastrado que sumiu do disco."""
        self.require(actor, "admin")
        loc = self._loc(loc_id)
        if self._disk_gone(loc):
            raise self.Error(self.storage_problem(loc), 409)
        self._storage_create(actor, self._storage_plan(loc["path"]), d, ip)

    def storage_add(self, actor, d, ip="") -> int:
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        p = self._storage_plan(d.get("path"))
        path = p["path"]
        if self.db.one("SELECT 1 FROM storage_locations WHERE name=? OR path=?", (name, path)):
            raise self.Error("já existe um local com esse nome ou caminho", 409)
        if p["system_disk"] and not d.get("allow_system_disk"):
            raise self.Error("este caminho está no disco do sistema, não em um disco separado: confirme se é isso mesmo que você quer", 409, {"need_system_disk": True, "plan": p})
        self._storage_create(actor, p, d, ip)
        pr = probe(path)
        lid = self.db.x("INSERT INTO storage_locations(name,path,mountpoint,device,fstype,note,created_at) VALUES(?,?,?,?,?,?,?)",
                        (name, path, pr["mountpoint"], pr["device"], pr["fstype"], str(d.get("note", ""))[:200], time.time()))
        self.db.audit(actor["username"], "armazenamento.adicionado", name, f"{path} ({pr['fstype']})")
        return lid

    def storage_remove(self, actor, loc_id) -> None:
        self.require(actor, "admin")
        r = self._loc(loc_id)
        if self.db.one("SELECT 1 FROM databases WHERE storage_id=?", (loc_id,)) or self.db.one("SELECT 1 FROM services WHERE storage_id=?", (loc_id,)):
            raise self.Error("há bancos ou serviços usando este local; remova-os (ou migre) antes", 409)
        self.db.x("DELETE FROM storage_locations WHERE id=?", (loc_id,))
        self.db.audit(actor["username"], "armazenamento.removido", r["name"], r["path"] + " (os arquivos no disco não são tocados)")

    def storage_check_for_install(self, loc_id):
        """Devolve o local se estiver apto a receber dados agora; senão levanta erro claro."""
        loc = self._loc(loc_id)
        problem = self.storage_problem(loc)
        if problem:
            raise self.Error(f"local '{loc['name']}' indisponível: {problem}", 409)
        return loc
