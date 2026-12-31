"""Lugares fora do servidor que guardam as cópias: nuvem compatível com S3, outro servidor por SSH ou uma pasta de outro disco.

Todos têm as mesmas operações: put(nome, origem), get(nome, destino), files() e delete(nome)."""
import contextlib
import os
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .. import security
from ..aws import sign

SUFFIX = ".ops"
PART = 16 * 2 ** 20          # cada pedaço fica na memória: se a rede cair, só ele é reenviado
BLOCK = 1 << 20
TRIES = 3


class StoreError(Exception):
    pass


class Folder:
    """Pasta de um disco externo ou de rede já montado."""
    def __init__(self, path) -> None:
        self.path = Path(path)

    def _io(self, fn):
        try:
            return fn()
        except OSError as e:
            raise StoreError(f"{self.path}: {e.strerror or e}") from None

    def put(self, name, source) -> None:
        def write() -> None:
            self.path.mkdir(parents=True, exist_ok=True)
            part = self.path / (name + ".parte")
            try:
                with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                    shutil.copyfileobj(source, f, BLOCK)
                    f.flush()
                    os.fsync(f.fileno())
                if part.stat().st_size != source.size:
                    raise StoreError("a cópia ficou incompleta")
                os.replace(part, self.path / name)
            finally:
                part.unlink(missing_ok=True)
        self._io(write)

    def get(self, name, target) -> None:
        def read() -> None:
            with open(self.path / name, "rb") as f:
                shutil.copyfileobj(f, target, BLOCK)
        self._io(read)

    def files(self):
        return self._io(lambda: [{"name": f.name, "size": f.stat().st_size} for f in self.path.glob("*" + SUFFIX)])

    def delete(self, name) -> None:
        self._io(lambda: (self.path / name).unlink(missing_ok=True))


class Server:
    """Outro servidor, com a mesma chave SSH que o painel já usa para falar com ele. Só precisa de um shell comum do outro lado."""
    def __init__(self, server, path) -> None:
        self.where = f"{server['ssh_user']}@{server['host']}"
        self.args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=20", "-o", "StrictHostKeyChecking=accept-new",
                     "-p", str(int(server["ssh_port"])), "-l", server["ssh_user"], "--", server["host"]]
        self.dir = shlex.quote(path)

    def _file(self, name) -> str:
        return f"{self.dir}/{shlex.quote(name)}"

    def _run(self, command, source=None, target=None) -> str:
        """`source` tem read() e vai para a entrada do comando; `target` recebe a saída. Sem ele, devolve o texto."""
        p: Any = subprocess.Popen([*self.args, command], stdin=subprocess.PIPE if source else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            if source:
                try:
                    shutil.copyfileobj(source, p.stdin, BLOCK)
                except BrokenPipeError:
                    pass                    # o motivo vem na saída de erro
                finally:                    # sem o fim da entrada, o outro lado não saberia que parou e deixaria o pedaço lá
                    with contextlib.suppress(BrokenPipeError):
                        p.stdin.close()
                    p.stdin = None
            if target:
                shutil.copyfileobj(p.stdout, target, BLOCK)
            out, err = p.communicate(timeout=None if source or target else 60)
        except subprocess.TimeoutExpired:
            raise StoreError(f"{self.where} não respondeu a tempo") from None
        finally:
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(5)
            if p.poll() is None:
                p.kill()
                p.wait()
            for pipe in (p.stdout, p.stderr):
                pipe.close()
        if p.returncode:
            raise StoreError(self._why(err.decode("utf-8", "replace").strip()))
        return (out or b"").decode("utf-8", "replace")

    def _why(self, err) -> str:
        low = err.lower()
        if "permission denied (" in low:
            return f"{self.where} não aceitou a chave SSH do painel. Confira o servidor em Infraestrutura, Servidores"
        if any(x in low for x in ("timed out", "no route to host", "connection refused", "could not resolve")):
            return f"não consegui conectar em {self.where}: {err.splitlines()[-1][:160]}"
        return f"{self.where}: {err.splitlines()[-1][:200] if err else 'a cópia ficou incompleta'}"

    def put(self, name, source) -> None:
        part = self._file(name + ".parte")
        self._run(f'umask 077; mkdir -p {self.dir} && rm -f {self.dir}/*.parte && cat > {part} && [ "$(wc -c < {part})" -eq {int(source.size)} ] && mv {part} {self._file(name)} || {{ rm -f {part}; exit 1; }}', source)

    def get(self, name, target) -> None:
        self._run(f"cat {self._file(name)}", target=target)

    def files(self) -> list[dict[str, Any]]:
        out = self._run(f'cd {self.dir} 2>/dev/null || exit 0; for f in *{SUFFIX}; do [ -f "$f" ] && echo "$(wc -c < "$f") $f"; done; true')
        return [{"name": name, "size": int(size)} for size, name in (line.strip().split(" ", 1) for line in out.splitlines() if line.strip())]

    def delete(self, name) -> None:
        self._run(f"rm -f {self._file(name)}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k) -> None:
        return None           # a assinatura vale só para o endereço pedido


S3_WHY = {"InvalidAccessKeyId": "a chave de acesso não existe neste serviço", "SignatureDoesNotMatch": "a chave secreta não confere com a chave de acesso",
          "NoSuchBucket": "este bucket não existe. Crie-o no painel do serviço e tente de novo", "AccessDenied": "a chave não tem permissão neste bucket (precisa listar, ler, gravar e apagar)",
          "RequestTimeTooSkewed": "o relógio deste servidor está errado; ajuste a hora", "AuthorizationHeaderMalformed": "a região não é a deste bucket", "PermanentRedirect": "a região ou o endereço não é o deste bucket",
          "NoSuchKey": "o arquivo não está mais lá"}


class S3:
    """AWS S3, Cloudflare R2, Backblaze B2, MinIO e qualquer serviço que fale o protocolo S3."""
    def __init__(self, endpoint, region, bucket, prefix, access_key, secret_key) -> None:
        self.base = endpoint.rstrip("/") + "/" + urllib.parse.quote(bucket)
        self.region, self.prefix, self.access, self.secret = region or "us-east-1", prefix.strip("/"), access_key, secret_key
        self.opener = urllib.request.build_opener(_NoRedirect)

    def _key(self, name):
        return f"{self.prefix}/{name}" if self.prefix else name

    def _open(self, method, key="", query=None, body=b"", timeout=120):
        """Assina de novo a cada tentativa. Erro do serviço (5xx) ou da rede é repetido; recusa (4xx) não."""
        url = security.http_only(self.base + ("/" + urllib.parse.quote(key) if key else "") + ("?" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote) if query else ""))
        for attempt in range(1, TRIES + 1):
            headers = sign(method, url, {"Content-Type": "application/octet-stream"} if body else {}, body, self.access, self.secret, self.region, "s3")
            try:
                return self.opener.open(urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method, headers=headers), timeout=timeout)
            except urllib.error.HTTPError as e:
                if e.code < 500 or attempt == TRIES:
                    raise StoreError(self._why(e)) from None
            except OSError as e:
                if attempt == TRIES:
                    raise StoreError(f"não consegui falar com {urllib.parse.urlsplit(url).netloc}: {getattr(e, 'reason', e)}") from None
            time.sleep(attempt)

    @staticmethod
    def _why(e):
        try:
            root = ET.fromstring(e.read(20000))        # nosec B314 - a resposta vem do serviço que a pessoa configurou, e o ElementTree não busca nada fora
            said = {c.tag.rsplit("}", 1)[-1]: c.text or "" for c in root}
        except (ET.ParseError, OSError):
            said = {}
        code = said.get("Code", "")
        return S3_WHY.get(code) or f"o serviço recusou, código {e.code}" + (f": {said.get('Message') or code}"[:200] if code else "")

    def _call(self, *a, **k) -> tuple[Any, Any]:
        with self._open(*a, **k) as r:
            return r.read(), r.headers

    def put(self, name, source) -> None:
        key, first = self._key(name), source.read(PART)
        if source.size <= PART:
            self._call("PUT", key, body=first)
        else:
            self._put_parts(key, source, first)

    def _put_parts(self, key, source, piece) -> None:
        root = ET.fromstring(self._call("POST", key, {"uploads": ""})[0])        # nosec B314
        upload, tags = next(c.text for c in root if c.tag.endswith("UploadId")), []
        try:
            while piece:
                _, headers = self._call("PUT", key, {"partNumber": len(tags) + 1, "uploadId": upload}, piece, timeout=600)
                tags.append(headers["ETag"])
                piece = source.read(PART)
            parts = "".join(f"<Part><PartNumber>{i}</PartNumber><ETag>{tag}</ETag></Part>" for i, tag in enumerate(tags, 1))
            answer, _ = self._call("POST", key, {"uploadId": upload}, f"<CompleteMultipartUpload>{parts}</CompleteMultipartUpload>".encode(), timeout=600)
            if b"<Error" in answer:                    # o S3 pode responder 200 e trazer o erro no corpo
                raise StoreError("o serviço não conseguiu juntar os pedaços da cópia")
        except BaseException:
            try:
                self._call("DELETE", key, {"uploadId": upload})       # pedaços esquecidos continuam sendo cobrados
            except StoreError:
                pass
            raise

    def get(self, name, target) -> None:
        with self._open("GET", self._key(name), timeout=600) as r:
            shutil.copyfileobj(r, target, BLOCK)

    def files(self) -> list[Any]:
        out, token = [], ""
        while True:
            query = {"list-type": "2", "prefix": self._key(""), **({"continuation-token": token} if token else {})}
            root = ET.fromstring(self._call("GET", query=query)[0])               # nosec B314
            ns = root.tag.split("}")[0] + "}" if "}" in root.tag else ""
            for c in root.findall(f"{ns}Contents"):
                name = (c.findtext(f"{ns}Key") or "")[len(self._key("")):]
                if name.endswith(SUFFIX) and "/" not in name:
                    out.append({"name": name, "size": int(c.findtext(f"{ns}Size") or 0)})
            token = root.findtext(f"{ns}NextContinuationToken") or ""
            if not token:
                return out

    def delete(self, name) -> None:
        self._call("DELETE", self._key(name))
