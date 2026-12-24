"""Locais de armazenamento: discos/pastas do computador do painel onde bancos e serviços do catálogo guardam seus dados.

Por que existe: o volume nomeado do Docker cai no disco do sistema e a pessoa não escolhe onde. Aqui o administrador cadastra pastas
(ex.: /mnt/ssd1) e, ao instalar, escolhe o local. O painel só grava em `<local>/terabits/<nome>/…`.

Proteções: caminho absoluto sem caracteres perigosos; nunca raiz, pastas do sistema ou do próprio Docker; o disco precisa estar montado
(se ele desmontar depois, a instalação é recusada em vez de gravar no disco do sistema sem avisar); sistemas de arquivos sem permissões Linux
(NTFS, exFAT, FAT, CIFS) são bloqueados para bancos de dados.
"""
import os
import re
import time

PROC_MOUNTS = "/proc/mounts"      # trocado nos testes
PATH_OK = re.compile(r"^/[A-Za-z0-9._@+/-]{1,200}$")
FORBIDDEN = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var/lib/docker", "/var/run", "/snap", "/tmp")
TEMPORARY = ("/var/tmp", "/tmp")       # o sistema apaga sozinho arquivos antigos destas pastas
BLOCK_FS = {"ntfs": "NTFS", "ntfs3": "NTFS", "fuseblk": "NTFS/exFAT (fuseblk)", "exfat": "exFAT", "vfat": "FAT", "msdos": "FAT", "cifs": "CIFS/SMB", "smb3": "CIFS/SMB", "9p": "9p", "vboxsf": "pasta compartilhada do VirtualBox"}
WARN_FS = {"nfs": "NFS", "nfs4": "NFS", "fuse.sshfs": "SSHFS", "fuse.mergerfs": "mergerfs"}
PSEUDO = {"proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2", "overlay", "squashfs", "securityfs", "debugfs", "tracefs", "configfs", "fusectl", "mqueue",
          "hugetlbfs", "pstore", "bpf", "autofs", "binfmt_misc", "efivarfs", "ramfs", "nsfs", "rpc_pipefs", "fuse.lxcfs", "fuse.gvfsd-fuse", "fuse.portal"}


def _unescape(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def read_mounts():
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


def is_temporary(path):
    return any(str(path) == t or str(path).startswith(t + "/") for t in TEMPORARY)


def validate_path(path):
    if not isinstance(path, str) or not PATH_OK.match(path) or "//" in path or "/./" in path or path.endswith("/.") or "/../" in path or path.endswith("/.."):
        raise ValueError("caminho inválido: use um caminho absoluto, só com letras, números e . _ @ + - (sem espaços nem vírgulas)")
    path = path.rstrip("/") or "/"
    if path == "/":
        raise ValueError("a raiz do sistema não pode ser um local de armazenamento")
    if path == "/var/tmp" or path.startswith("/var/tmp/"):
        raise ValueError("/var/tmp é uma pasta temporária: o sistema pode apagar arquivos antigos dela sozinho. Use outra pasta, como /srv/terabits")
    for f in FORBIDDEN:
        if path == f or path.startswith(f + "/"):
            raise ValueError(f"{f} é pasta do sistema e não pode ser usada")
    return path


def probe(path):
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


def discover():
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
                    "blocked": fs in BLOCK_FS, "suggestion": mp if mp != "/" else "/srv/terabits"})
    return sorted(out, key=lambda x: x["mountpoint"])


class StorageMixin:
    def _loc(self, loc_id):
        r = self.db.one("SELECT * FROM storage_locations WHERE id=?", (loc_id,))
        if not r:
            raise self.Error("local de armazenamento não encontrado", 404)
        return r

    def storage_locations(self):
        out = []
        for r in self.db.q("SELECT * FROM storage_locations ORDER BY name"):
            pr = probe(r["path"])
            used = (self.db.one("SELECT COUNT(*) n FROM databases WHERE storage_id=?", (r["id"],))["n"]
                    + self.db.one("SELECT COUNT(*) n FROM services WHERE storage_id=?", (r["id"],))["n"])
            problem = self.storage_problem(r, pr)
            out.append({"id": r["id"], "name": r["name"], "path": r["path"], "note": r["note"], "mountpoint": pr["mountpoint"], "device": pr["device"], "fstype": pr["fstype"],
                        "total": pr["total"], "free": pr["free"], "in_use": used, "ok": not problem, "problem": problem, "warning": pr["warning"], "system_disk": pr["system_disk"], "temporary": is_temporary(r["path"])})
        return out

    def storage_problem(self, loc, pr=None):
        """Motivo pelo qual NÃO se pode instalar neste local agora ('' = tudo certo)."""
        pr = pr or probe(loc["path"])
        if not pr["exists"]:
            return "a pasta não existe (o disco está montado?)"
        if pr["blocked"]:
            return pr["blocked"]
        if loc["mountpoint"] and loc["mountpoint"] != "/" and pr["mountpoint"] != loc["mountpoint"]:
            return f"o disco que estava em {loc['mountpoint']} não está montado; gravar agora iria para o disco do sistema"
        return ""

    def storage_discover(self, actor):
        self.require(actor, "admin")
        return discover()

    def storage_add(self, actor, d):
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        try:
            path = validate_path(str(d.get("path", "")).strip())
        except ValueError as e:
            raise self.Error(str(e)) from None
        if self.db.one("SELECT 1 FROM storage_locations WHERE name=? OR path=?", (name, path)):
            raise self.Error("já existe um local com esse nome ou caminho", 409)
        pr = probe(path)
        if not pr["exists"]:
            raise self.Error("a pasta não existe: crie-a (e monte o disco) antes de cadastrar")
        if pr["blocked"]:
            raise self.Error(pr["blocked"])
        if pr["system_disk"] and not d.get("allow_system_disk"):
            raise self.Error("este caminho está no disco do sistema, não em um disco separado. Se é isso mesmo que você quer, confirme marcando 'usar o disco do sistema'.")
        lid = self.db.x("INSERT INTO storage_locations(name,path,mountpoint,device,fstype,note,created_at) VALUES(?,?,?,?,?,?,?)",
                        (name, path, pr["mountpoint"], pr["device"], pr["fstype"], str(d.get("note", ""))[:200], time.time()))
        self.db.audit(actor["username"], "armazenamento.adicionado", name, f"{path} ({pr['fstype']})")
        return lid

    def storage_remove(self, actor, loc_id):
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
