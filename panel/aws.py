"""Cliente AWS mínimo (stdlib): assinatura SigV4 e os poucos serviços usados na migração simulada.
Só aceita endpoints de emulador (loopback ou rede privada): este módulo NUNCA fala com a AWS de verdade."""
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
from xml.etree import ElementTree as ET

from . import security


class AwsError(Exception):
    def __init__(self, msg, status=0, code="") -> None:
        super().__init__(msg)
        self.status, self.code = status, code


class Unsupported(AwsError):
    """O emulador não implementa o serviço/operação (não é falha da migração)."""


def check_endpoint(url: str) -> str:
    u = urllib.parse.urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise AwsError("endpoint inválido (ex.: http://localhost:4566)")
    host = u.hostname
    if host.endswith("amazonaws.com") or host.endswith("amazonaws.com.cn"):
        raise AwsError("este ambiente é só de simulação: use o emulador (Floci), não a AWS real")
    try:
        ips = {ipaddress.ip_address(host)} if re.fullmatch(r"[0-9a-fA-F:.]+", host) else {ipaddress.ip_address(i[4][0]) for i in socket.getaddrinfo(host, None)}
    except (ValueError, socket.gaierror):
        raise AwsError(f"não consegui resolver {host}") from None
    if not all(i.is_loopback or i.is_private for i in ips):
        raise AwsError("o endpoint do emulador precisa ser local ou de rede privada")
    return url.rstrip("/")


# ------------------------------------------------------------------ SigV4
def _h(key, msg):
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def signing_key(secret, date, region, service):
    return _h(_h(_h(_h(("AWS4" + secret).encode(), date), region), service), "aws4_request")


def sign(method, url, headers, body, access, secret, region, service, now=None, content_sha=True) -> dict[Any, Any]:
    """Devolve os cabeçalhos com Authorization (AWS Signature V4)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    amz, date = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    u = urllib.parse.urlparse(url)
    hd = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    hd["host"], hd["x-amz-date"] = u.netloc, amz
    payload_hash = hashlib.sha256(body).hexdigest()
    if content_sha:
        hd["x-amz-content-sha256"] = payload_hash
    names = sorted(hd)
    canon_h = "".join(f"{k}:{hd[k]}\n" for k in names)
    signed = ";".join(names)
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    cq = "&".join(f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in sorted(q))
    path = urllib.parse.quote(urllib.parse.unquote(u.path or "/"), safe="/-_.~")
    canon = "\n".join([method, path, cq, canon_h, signed, payload_hash])
    scope = f"{date}/{region}/{service}/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canon.encode()).hexdigest()])
    sig = hmac.new(signing_key(secret, date, region, service), sts.encode(), hashlib.sha256).hexdigest()
    out = {k: v for k, v in headers.items()}
    if content_sha:
        out["X-Amz-Content-Sha256"] = payload_hash
    out.update({"X-Amz-Date": amz,
                "Authorization": f"AWS4-HMAC-SHA256 Credential={access}/{scope}, SignedHeaders={signed}, Signature={sig}"})
    return out


# ------------------------------------------------------------------ cliente
class Aws:
    def __init__(self, endpoint, region="sa-east-1", access="test", secret="test", timeout=20) -> None:
        self.endpoint, self.region, self.access, self.secret, self.timeout = check_endpoint(endpoint), region, access, secret, timeout

    def _send(self, method, path, service, body=b"", headers=None, query="") -> tuple[Any, dict[str, Any], Any]:
        url = self.endpoint + path + (("?" + query) if query else "")
        h = sign(method, url, headers or {}, body, self.access, self.secret, self.region, service)
        req = urllib.request.Request(security.http_only(url), data=body if method != "GET" else None, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            data = e.read()
            code, msg = _err(data)
            if e.code == 501 or code in ("UnknownOperationException", "UnsupportedOperation", "NotImplemented", "InvalidAction") or (e.code == 404 and not code and b"not" in data.lower() and service not in ("s3",)):
                raise Unsupported(f"{service}: operação não suportada pelo emulador ({code or e.code})", e.code, code) from None
            raise AwsError(f"{service}: {code or e.code}: {msg}"[:300], e.code, code) from None
        except (urllib.error.URLError, OSError) as e:
            raise AwsError(f"sem conexão com o emulador ({self.endpoint}): {getattr(e, 'reason', e)}") from None

    # ---- protocolos
    def json_call(self, service, prefix, target, payload, version="1.1"):
        st, _, data = self._send("POST", "/", service, json.dumps(payload).encode(),
                                 {"Content-Type": f"application/x-amz-json-{version}", "X-Amz-Target": f"{prefix}.{target}"})
        return json.loads(data or b"{}")

    def query_call(self, service, action, params, version):
        body = urllib.parse.urlencode({"Action": action, "Version": version, **params}).encode()
        st, _, data = self._send("POST", "/", service, body, {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"})
        return _xml(data)

    def rest(self, method, path, service, body=b"", headers=None, query=""):
        return self._send(method, path, service, body, headers, query)

    # ---- S3 (caminho-estilo)
    def s3_create_bucket(self, name) -> None:
        # fora de us-east-1 a AWS exige que o pedido repita a região no corpo
        body = b"" if self.region == "us-east-1" else f"<CreateBucketConfiguration><LocationConstraint>{self.region}</LocationConstraint></CreateBucketConfiguration>".encode()
        try:
            self.rest("PUT", f"/{name}", "s3", body)
        except AwsError as e:
            if e.code not in ("BucketAlreadyOwnedByYou",):
                raise

    def s3_put(self, bucket, key, data: bytes, meta=None) -> None:
        h = {"Content-Type": "application/octet-stream", **{f"x-amz-meta-{k}": v for k, v in (meta or {}).items()}}
        self.rest("PUT", f"/{bucket}/{urllib.parse.quote(key)}", "s3", data, h)

    def s3_get(self, bucket, key) -> tuple[Any, dict[Any, Any]]:
        _, h, data = self.rest("GET", f"/{bucket}/{urllib.parse.quote(key)}", "s3")
        return data, {k.lower(): v for k, v in h.items()}

    def s3_delete(self, bucket, key=None) -> None:
        self.rest("DELETE", f"/{bucket}" + (f"/{urllib.parse.quote(key)}" if key else ""), "s3")

    def s3_list(self, bucket, prefix="") -> list[Any]:
        _, _, data = self.rest("GET", f"/{bucket}", "s3", query=urllib.parse.urlencode({"list-type": "2", "prefix": prefix}))
        return [e.text for e in ET.fromstring(data).iter() if e.tag.endswith("Key")]

    # ---- Secrets Manager / SSM / Logs / ECR / ECS
    def secret_put(self, name, value, tags=None):
        try:
            return self.json_call("secretsmanager", "secretsmanager", "CreateSecret", {"Name": name, "SecretString": value, "Tags": [{"Key": k, "Value": v} for k, v in (tags or {}).items()]})
        except AwsError as e:
            if e.code != "ResourceExistsException":
                raise
            return self.json_call("secretsmanager", "secretsmanager", "PutSecretValue", {"SecretId": name, "SecretString": value})

    def secret_get(self, name):
        return self.json_call("secretsmanager", "secretsmanager", "GetSecretValue", {"SecretId": name}).get("SecretString", "")

    def secret_delete(self, name) -> None:
        self.json_call("secretsmanager", "secretsmanager", "DeleteSecret", {"SecretId": name, "ForceDeleteWithoutRecovery": True})

    def param_put(self, name, value, secure=False) -> None:
        self.json_call("ssm", "AmazonSSM", "PutParameter", {"Name": name, "Value": value, "Type": "SecureString" if secure else "String", "Overwrite": True})

    def param_get(self, name):
        return self.json_call("ssm", "AmazonSSM", "GetParameter", {"Name": name, "WithDecryption": True})["Parameter"]["Value"]

    def param_delete(self, name) -> None:
        self.json_call("ssm", "AmazonSSM", "DeleteParameter", {"Name": name})

    def log_group(self, name, days=30) -> None:
        try:
            self.json_call("logs", "Logs_20140328", "CreateLogGroup", {"logGroupName": name})
        except AwsError as e:
            if e.code != "ResourceAlreadyExistsException":
                raise
        self.json_call("logs", "Logs_20140328", "PutRetentionPolicy", {"logGroupName": name, "retentionInDays": days})

    def log_groups(self, prefix) -> list[Any]:
        return [g["logGroupName"] for g in self.json_call("logs", "Logs_20140328", "DescribeLogGroups", {"logGroupNamePrefix": prefix}).get("logGroups", [])]

    def log_group_delete(self, name) -> None:
        self.json_call("logs", "Logs_20140328", "DeleteLogGroup", {"logGroupName": name})

    def ecr_create(self, name):
        try:
            r = self.json_call("ecr", "AmazonEC2ContainerRegistry_V20150921", "CreateRepository", {"repositoryName": name, "imageScanningConfiguration": {"scanOnPush": True}, "imageTagMutability": "IMMUTABLE"})
            return r["repository"]["repositoryUri"]
        except AwsError as e:
            if e.code != "RepositoryAlreadyExistsException":
                raise
            return self.json_call("ecr", "AmazonEC2ContainerRegistry_V20150921", "DescribeRepositories", {"repositoryNames": [name]})["repositories"][0]["repositoryUri"]

    def ecr_exists(self, name) -> bool:
        try:
            self.json_call("ecr", "AmazonEC2ContainerRegistry_V20150921", "DescribeRepositories", {"repositoryNames": [name]})
            return True
        except AwsError as e:
            if e.code == "RepositoryNotFoundException":
                return False
            raise

    def ecr_delete(self, name) -> None:
        self.json_call("ecr", "AmazonEC2ContainerRegistry_V20150921", "DeleteRepository", {"repositoryName": name, "force": True})

    def ecs(self, op, payload):
        return self.json_call("ecs", "AmazonEC2ContainerServiceV20141113", op, payload)

    # ---- RDS / Route 53
    def rds_create(self, ident, engine, user, password, storage=20, klass="db.t4g.micro"):
        return self.query_call("rds", "CreateDBInstance", {"DBInstanceIdentifier": ident, "Engine": engine, "DBInstanceClass": klass, "AllocatedStorage": str(storage),
                                                           "MasterUsername": user, "MasterUserPassword": password, "StorageEncrypted": "true", "BackupRetentionPeriod": "7"}, "2014-10-31")

    def rds_describe(self, ident) -> dict[str, Any]:
        x = self.query_call("rds", "DescribeDBInstances", {"DBInstanceIdentifier": ident}, "2014-10-31")
        return {"status": _find(x, "DBInstanceStatus"), "engine": _find(x, "Engine"), "encrypted": _find(x, "StorageEncrypted")}

    def rds_delete(self, ident) -> None:
        self.query_call("rds", "DeleteDBInstance", {"DBInstanceIdentifier": ident, "SkipFinalSnapshot": "true"}, "2014-10-31")

    def r53_zone(self, domain, ref):
        body = (f'<?xml version="1.0" encoding="UTF-8"?><CreateHostedZoneRequest xmlns="https://route53.amazonaws.com/doc/2013-04-01/"><Name>{domain}</Name>'
                f"<CallerReference>{ref}</CallerReference></CreateHostedZoneRequest>").encode()
        _, _, data = self.rest("POST", "/2013-04-01/hostedzone", "route53", body, {"Content-Type": "application/xml"})
        return _find(_xml(data), "Id").split("/")[-1]

    def r53_record(self, zone, name, value, rtype="CNAME", action="UPSERT") -> None:
        body = ('<?xml version="1.0" encoding="UTF-8"?><ChangeResourceRecordSetsRequest xmlns="https://route53.amazonaws.com/doc/2013-04-01/"><ChangeBatch><Changes><Change>'
                f"<Action>{action}</Action><ResourceRecordSet><Name>{name}</Name><Type>{rtype}</Type><TTL>300</TTL><ResourceRecords><ResourceRecord><Value>{value}</Value></ResourceRecord></ResourceRecords></ResourceRecordSet>"
                "</Change></Changes></ChangeBatch></ChangeResourceRecordSetsRequest>").encode()
        self.rest("POST", f"/2013-04-01/hostedzone/{zone}/rrset/", "route53", body, {"Content-Type": "application/xml"})

    def r53_records(self, zone) -> list[Any]:
        _, _, data = self.rest("GET", f"/2013-04-01/hostedzone/{zone}/rrset", "route53")
        root, out = _xml(data), []
        for rs in root.iter():
            if rs.tag.endswith("ResourceRecordSet"):
                out.append((_find(rs, "Name"), _find(rs, "Type"), _find(rs, "Value")))
        return out

    def r53_zone_delete(self, zone) -> None:
        self.rest("DELETE", f"/2013-04-01/hostedzone/{zone}", "route53")

    def ping(self) -> bool:
        """Teste de conexão: lista buckets (S3 existe em todo emulador)."""
        self.rest("GET", "/", "s3")
        return True


def _xml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return ET.Element("x")


def _find(root, tag):
    for e in root.iter():
        if e.tag.split("}")[-1] == tag:
            return (e.text or "").strip()
    return ""


def _err(data) -> tuple[Any, Any]:
    try:
        j = json.loads(data)
        return (j.get("__type") or j.get("code") or "").split("#")[-1], j.get("message") or j.get("Message") or ""
    except ValueError:
        pass
    root = _xml(data)
    return _find(root, "Code"), _find(root, "Message")
