"""Simulador da AWS embutido no painel: fala o protocolo de verdade (SigV4 verificado) para os serviços usados na migração.
É o destino padrão da tela de migração. Quem preferir pode apontar para outro emulador local, como o Floci (porta 4566)."""
import hashlib
import hmac
import json
import re
import threading
import urllib.parse
import uuid
from typing import Any
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

from .aws import signing_key


class SimulatedAws:
    def __init__(self, access="test", secret="test", unsupported=(), region="sa-east-1", store=None) -> None:
        self.store = store                          # pasta para os arquivos do S3; sem ela, tudo fica na memória
        self.access, self.secret, self.region = access, secret, region
        self.unsupported, self.fail = set(unsupported), set()      # serviços ausentes; "servico:Operacao" que devem falhar
        self.lock = threading.Lock()
        self.calls = []
        self.reset()
        self.srv: Any = None

    def reset(self) -> None:
        self.s3, self.secrets, self.params, self.logs, self.ecr = {}, {}, {}, {}, {}
        self.ecs = {"clusters": {}, "taskdefs": {}, "services": {}}
        self.rds, self.r53 = {}, {}

    # ------------------------------------------------------------------ ciclo de vida
    def start(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a) -> None: pass
            def do_GET(self) -> None: outer._handle(self, "GET")
            def do_POST(self) -> None: outer._handle(self, "POST")
            def do_PUT(self) -> None: outer._handle(self, "PUT")
            def do_DELETE(self) -> None: outer._handle(self, "DELETE")
            def do_HEAD(self) -> None: outer._handle(self, "HEAD")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def stop(self) -> None:
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()

    # ------------------------------------------------------------------ SigV4 (servidor)
    def _verify(self, h, method, path, query, body):
        auth = h.headers.get("Authorization", "")
        m = re.match(r"AWS4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/([^/]+)/([^/]+)/aws4_request, SignedHeaders=([^,]+), Signature=([0-9a-f]+)", auth)
        if not m:
            return None, "MissingAuthenticationToken"
        akid, date, region, service, signed, sig = m.groups()
        if akid != self.access:
            return None, "InvalidClientTokenId"
        names = signed.split(";")
        canon_h = "".join(f"{n}:{' '.join(h.headers.get(n, '').split())}\n" for n in names)
        q = urllib.parse.parse_qsl(query, keep_blank_values=True)
        cq = "&".join(f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in sorted(q))
        cpath = urllib.parse.quote(urllib.parse.unquote(path or "/"), safe="/-_.~")
        phash = h.headers.get("X-Amz-Content-Sha256") or hashlib.sha256(body).hexdigest()
        if phash != "UNSIGNED-PAYLOAD" and phash != hashlib.sha256(body).hexdigest():
            return None, "XAmzContentSHA256Mismatch"
        canon = "\n".join([method, cpath, cq, canon_h, signed, phash])
        sts = "\n".join(["AWS4-HMAC-SHA256", h.headers.get("X-Amz-Date", ""), f"{date}/{region}/{service}/aws4_request", hashlib.sha256(canon.encode()).hexdigest()])
        exp = hmac.new(signing_key(self.secret, date, region, service), sts.encode(), hashlib.sha256).hexdigest()
        return (service, None) if hmac.compare_digest(exp, sig) else (None, "SignatureDoesNotMatch")

    # ------------------------------------------------------------------ despacho
    def _handle(self, h, method) -> None:
        path, _, query = h.path.partition("?")
        n = int(h.headers.get("Content-Length") or 0)
        body = h.rfile.read(n) if n else b""
        service, err = self._verify(h, method, path, query, body)
        if err:
            return self._reply(h, 403, {"__type": err, "message": "assinatura inválida"})
        try:
            with self.lock:
                if service in self.unsupported:
                    self.calls.append((service, "*", "501"))
                    return self._reply(h, 501, {"__type": "NotImplemented", "message": f"{service} não implementado"})
                fn = getattr(self, "_svc_" + service, None)
                if not fn:
                    return self._reply(h, 501, {"__type": "NotImplemented", "message": f"serviço {service} desconhecido"})
                code, payload, ctype, hdr = fn(h, method, path, query, body)
        except _Err as e:
            return self._reply(h, e.status, e.body(service))
        self._reply(h, code, payload, ctype, hdr)

    @staticmethod
    def _reply(h, code, payload, ctype="application/x-amz-json-1.1", hdr=None) -> None:
        data = payload if isinstance(payload, bytes) else (payload.encode() if isinstance(payload, str) else json.dumps(payload).encode())
        h.send_response(code)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(data)))
        for k, v in (hdr or {}).items():
            h.send_header(k, v)
        h.end_headers()
        if h.command != "HEAD":
            h.wfile.write(data)

    def _json(self, h, service, body, ops) -> tuple[int, Any, str, dict[Any, Any]]:
        op = h.headers.get("X-Amz-Target", "").split(".")[-1]
        self.calls.append((service, op, "ok"))
        if f"{service}:{op}" in self.fail:
            raise _Err(500, "InternalFailure", f"falha injetada em {op}")
        fn = ops.get(op)
        if not fn:
            raise _Err(400, "UnknownOperationException", op)
        return 200, fn(json.loads(body or b"{}")), "application/x-amz-json-1.1", {}

    # ---- S3
    def _keep(self, bucket, key, body):
        if not self.store:
            return body
        f = self.store / hashlib.sha256(f"{bucket}/{key}".encode()).hexdigest()
        f.write_bytes(body)
        f.chmod(0o600)
        return f

    def _svc_s3(self, h, method, path, query, body):
        parts = urllib.parse.unquote(path).lstrip("/").split("/", 1)
        bucket, key = parts[0], (parts[1] if len(parts) > 1 else "")
        self.calls.append(("s3", method, bucket))
        if not bucket:
            xml = "<ListAllMyBucketsResult><Buckets>" + "".join(f"<Bucket><Name>{b}</Name></Bucket>" for b in self.s3) + "</Buckets></ListAllMyBucketsResult>"
            return 200, xml, "application/xml", {}
        if not key:
            if method == "PUT":
                if bucket in self.s3:
                    raise _Err(409, "BucketAlreadyOwnedByYou", bucket)
                region = h.headers["Authorization"].split("/")[2]
                if region != "us-east-1" and region.encode() not in body:
                    raise _Err(400, "IllegalLocationConstraintException", bucket)
                self.s3[bucket] = {}
                return 200, b"", "application/xml", {}
            if bucket not in self.s3:
                raise _Err(404, "NoSuchBucket", bucket)
            if method == "DELETE":
                if self.s3[bucket]:
                    raise _Err(409, "BucketNotEmpty", bucket)
                del self.s3[bucket]
                return 204, b"", "application/xml", {}
            prefix = dict(urllib.parse.parse_qsl(query)).get("prefix", "")
            keys = "".join(f"<Contents><Key>{escape(k)}</Key><Size>{v['size']}</Size></Contents>" for k, v in sorted(self.s3[bucket].items()) if k.startswith(prefix))
            return 200, f"<ListBucketResult><Name>{bucket}</Name>{keys}</ListBucketResult>", "application/xml", {}
        if bucket not in self.s3:
            raise _Err(404, "NoSuchBucket", bucket)
        if method == "PUT":
            meta = {k.lower(): v for k, v in h.headers.items() if k.lower().startswith("x-amz-meta-")}
            self.s3[bucket][key] = {"data": self._keep(bucket, key, body), "size": len(body), "etag": hashlib.md5(body, usedforsecurity=False).hexdigest(), "meta": meta}
            return 200, b"", "application/xml", {"ETag": f'"{self.s3[bucket][key]["etag"]}"'}
        obj = self.s3[bucket].get(key)
        if method == "DELETE":
            gone = self.s3[bucket].pop(key, None)
            if gone and self.store:
                gone["data"].unlink(missing_ok=True)
            return 204, b"", "application/xml", {}
        if not obj:
            raise _Err(404, "NoSuchKey", key)
        return 200, obj["data"].read_bytes() if self.store else obj["data"], "application/octet-stream", {"ETag": f'"{obj["etag"]}"', **obj["meta"]}

    # ---- Secrets Manager
    def _svc_secretsmanager(self, h, method, path, query, body):
        def create(d) -> dict[str, Any]:
            if d["Name"] in self.secrets:
                raise _Err(400, "ResourceExistsException", d["Name"])
            self.secrets[d["Name"]] = d.get("SecretString", "")
            return {"ARN": f"arn:aws:secretsmanager:{self.region}:000000000000:secret:{d['Name']}-AbCdEf", "Name": d["Name"]}

        def put(d) -> dict[str, Any]:
            self._need(self.secrets, d["SecretId"], "ResourceNotFoundException")
            self.secrets[d["SecretId"]] = d["SecretString"]
            return {"Name": d["SecretId"]}

        def get(d) -> dict[str, Any]:
            self._need(self.secrets, d["SecretId"], "ResourceNotFoundException")
            return {"Name": d["SecretId"], "SecretString": self.secrets[d["SecretId"]]}

        def delete(d) -> dict[str, Any]:
            self.secrets.pop(d["SecretId"], None)
            return {"Name": d["SecretId"]}
        return self._json(h, "secretsmanager", body, {"CreateSecret": create, "PutSecretValue": put, "GetSecretValue": get, "DeleteSecret": delete})

    @staticmethod
    def _need(store, key, code) -> None:
        if key not in store:
            raise _Err(400, code, key)

    def _svc_ssm(self, h, method, path, query, body):
        def put(d) -> dict[str, Any]:
            self.params[d["Name"]] = {"v": d["Value"], "t": d.get("Type", "String")}
            return {"Version": 1}

        def get(d) -> dict[str, Any]:
            self._need(self.params, d["Name"], "ParameterNotFound")
            return {"Parameter": {"Name": d["Name"], "Value": self.params[d["Name"]]["v"], "Type": self.params[d["Name"]]["t"]}}

        def delete(d) -> dict[Any, Any]:
            self._need(self.params, d["Name"], "ParameterNotFound")
            del self.params[d["Name"]]
            return {}
        return self._json(h, "ssm", body, {"PutParameter": put, "GetParameter": get, "DeleteParameter": delete})

    def _svc_logs(self, h, method, path, query, body):
        def create(d) -> dict[Any, Any]:
            if d["logGroupName"] in self.logs:
                raise _Err(400, "ResourceAlreadyExistsException", d["logGroupName"])
            self.logs[d["logGroupName"]] = {"days": None}
            return {}

        def retention(d) -> dict[Any, Any]:
            self._need(self.logs, d["logGroupName"], "ResourceNotFoundException")
            self.logs[d["logGroupName"]]["days"] = d["retentionInDays"]
            return {}

        def describe(d) -> dict[str, Any]:
            return {"logGroups": [{"logGroupName": k, "retentionInDays": v["days"]} for k, v in self.logs.items() if k.startswith(d.get("logGroupNamePrefix", ""))]}

        def delete(d) -> dict[Any, Any]:
            self._need(self.logs, d["logGroupName"], "ResourceNotFoundException")
            del self.logs[d["logGroupName"]]
            return {}
        return self._json(h, "logs", body, {"CreateLogGroup": create, "PutRetentionPolicy": retention, "DescribeLogGroups": describe, "DeleteLogGroup": delete})

    def _svc_ecr(self, h, method, path, query, body):
        def create(d) -> dict[str, Any]:
            n = d["repositoryName"]
            if n in self.ecr:
                raise _Err(400, "RepositoryAlreadyExistsException", n)
            self.ecr[n] = {"uri": f"000000000000.dkr.ecr.{self.region}.amazonaws.com/{n}", "immutable": d.get("imageTagMutability") == "IMMUTABLE", "scan": bool(d.get("imageScanningConfiguration", {}).get("scanOnPush"))}
            return {"repository": {"repositoryName": n, "repositoryUri": self.ecr[n]["uri"]}}

        def describe(d) -> dict[str, Any]:
            out = []
            for n in d.get("repositoryNames", []):
                if n not in self.ecr:
                    raise _Err(400, "RepositoryNotFoundException", n)
                out.append({"repositoryName": n, "repositoryUri": self.ecr[n]["uri"], "imageTagMutability": "IMMUTABLE" if self.ecr[n]["immutable"] else "MUTABLE"})
            return {"repositories": out}

        def delete(d) -> dict[Any, Any]:
            if d["repositoryName"] not in self.ecr:
                raise _Err(400, "RepositoryNotFoundException", d["repositoryName"])
            del self.ecr[d["repositoryName"]]
            return {}
        return self._json(h, "ecr", body, {"CreateRepository": create, "DescribeRepositories": describe, "DeleteRepository": delete})

    def _svc_ecs(self, h, method, path, query, body):
        e = self.ecs

        def cluster(d) -> dict[str, Any]:
            e["clusters"][d["clusterName"]] = True
            return {"cluster": {"clusterName": d["clusterName"], "status": "ACTIVE"}}

        def taskdef(d) -> dict[str, Any]:
            rev = sum(1 for k in e["taskdefs"] if k.split(":")[0] == d["family"]) + 1
            arn = f"{d['family']}:{rev}"
            e["taskdefs"][arn] = d
            return {"taskDefinition": {"taskDefinitionArn": f"arn:aws:ecs:{self.region}:000000000000:task-definition/{arn}", "family": d["family"], "revision": rev}}

        def service(d) -> dict[str, Any]:
            self._need(e["clusters"], d["cluster"], "ClusterNotFoundException")
            if not d.get("networkConfiguration", {}).get("awsvpcConfiguration", {}).get("subnets"):
                raise _Err(400, "InvalidParameterException", "networkConfiguration é obrigatório com awsvpc")
            e["services"][(d["cluster"], d["serviceName"])] = d
            return {"service": {"serviceName": d["serviceName"], "desiredCount": d.get("desiredCount", 1), "status": "ACTIVE"}}

        def describe(d) -> dict[str, Any]:
            sv = [{"serviceName": n, "desiredCount": e["services"][(d["cluster"], n)]["desiredCount"], "status": "ACTIVE", "taskDefinition": e["services"][(d["cluster"], n)]["taskDefinition"]}
                  for n in d.get("services", []) if (d["cluster"], n) in e["services"]]
            return {"services": sv, "failures": []}

        def delsvc(d) -> dict[Any, Any]:
            e["services"].pop((d["cluster"], d["service"]), None)
            return {}

        def delcluster(d) -> dict[Any, Any]:
            e["clusters"].pop(d["cluster"], None)
            return {}

        def deregister(d) -> dict[Any, Any]:
            e["taskdefs"].pop(d["taskDefinition"].split("/")[-1], None)
            return {}
        return self._json(h, "ecs", body, {"CreateCluster": cluster, "RegisterTaskDefinition": taskdef, "CreateService": service, "DescribeServices": describe,
                                           "DeleteService": delsvc, "DeleteCluster": delcluster, "DeregisterTaskDefinition": deregister})

    # ---- RDS (protocolo query, resposta XML)
    def _svc_rds(self, h, method, path, query, body) -> tuple[int, str, str, dict[Any, Any]]:
        p = dict(urllib.parse.parse_qsl(body.decode()))
        act = p.get("Action", "")
        self.calls.append(("rds", act, "ok"))
        if f"rds:{act}" in self.fail:
            raise _Err(500, "InternalFailure", "falha injetada")
        ident = p.get("DBInstanceIdentifier", "")

        def node() -> str:
            r = self.rds[ident]
            return (f"<DBInstance><DBInstanceIdentifier>{ident}</DBInstanceIdentifier><Engine>{r['engine']}</Engine><DBInstanceStatus>available</DBInstanceStatus>"
                    f"<StorageEncrypted>{r['enc']}</StorageEncrypted></DBInstance>")
        if act == "CreateDBInstance":
            if ident in self.rds:
                raise _Err(400, "DBInstanceAlreadyExists", ident)
            self.rds[ident] = {"engine": p["Engine"], "enc": p.get("StorageEncrypted", "false"), "user": p.get("MasterUsername"), "pw_set": bool(p.get("MasterUserPassword"))}
            return 200, f"<CreateDBInstanceResponse><CreateDBInstanceResult>{node()}</CreateDBInstanceResult></CreateDBInstanceResponse>", "text/xml", {}
        if act == "DescribeDBInstances":
            if ident not in self.rds:
                raise _Err(404, "DBInstanceNotFound", ident)
            return 200, f"<DescribeDBInstancesResponse><DescribeDBInstancesResult><DBInstances>{node()}</DBInstances></DescribeDBInstancesResult></DescribeDBInstancesResponse>", "text/xml", {}
        if act == "DeleteDBInstance":
            if ident not in self.rds:
                raise _Err(404, "DBInstanceNotFound", ident)
            x = node()
            del self.rds[ident]
            return 200, f"<DeleteDBInstanceResponse><DeleteDBInstanceResult>{x}</DeleteDBInstanceResult></DeleteDBInstanceResponse>", "text/xml", {}
        raise _Err(400, "InvalidAction", act)

    # ---- Route 53 (REST/XML)
    def _svc_route53(self, h, method, path, query, body) -> tuple[int, str, str, dict[Any, Any]]:
        self.calls.append(("route53", method, path))
        m = re.match(r"^/2013-04-01/hostedzone(?:/([^/]+))?(?:/(rrset)/?)?$", path)
        if not m:
            raise _Err(404, "NoSuchHostedZone", path)
        zid, sub = m.group(1), m.group(2)
        if not zid and method == "POST":
            name = re.search(rb"<Name>([^<]+)</Name>", body).group(1).decode()      # type: ignore[union-attr]
            zid = "Z" + uuid.uuid4().hex[:12].upper()
            self.r53[zid] = {"name": name, "records": {}}
            return 201, f"<CreateHostedZoneResponse><HostedZone><Id>/hostedzone/{zid}</Id><Name>{name}</Name></HostedZone></CreateHostedZoneResponse>", "text/xml", {}
        if zid not in self.r53:
            raise _Err(404, "NoSuchHostedZone", zid or "")
        if sub and method == "POST":
            for ch in re.findall(rb"<Change>(.*?)</Change>", body, re.S):
                f = lambda t: re.search(rb"<" + t + rb">([^<]+)</" + t + rb">", ch).group(1).decode()      # type: ignore[union-attr]
                act, name, typ, val = f(b"Action"), f(b"Name"), f(b"Type"), f(b"Value")
                if act == "DELETE":
                    self.r53[zid]["records"].pop((name, typ), None)
                else:
                    self.r53[zid]["records"][(name, typ)] = val
            return 200, "<ChangeResourceRecordSetsResponse><ChangeInfo><Status>INSYNC</Status></ChangeInfo></ChangeResourceRecordSetsResponse>", "text/xml", {}
        if sub and method == "GET":
            rs = "".join(f"<ResourceRecordSet><Name>{n}</Name><Type>{t}</Type><ResourceRecords><ResourceRecord><Value>{v}</Value></ResourceRecord></ResourceRecords></ResourceRecordSet>" for (n, t), v in self.r53[zid]["records"].items())
            return 200, f"<ListResourceRecordSetsResponse><ResourceRecordSets>{rs}</ResourceRecordSets></ListResourceRecordSetsResponse>", "text/xml", {}
        if method == "DELETE":
            del self.r53[zid]
            return 200, "<DeleteHostedZoneResponse/>", "text/xml", {}
        raise _Err(400, "InvalidInput", path)


class _Err(Exception):
    def __init__(self, status, code, msg) -> None:
        super().__init__(msg)
        self.status, self.code, self.msg = status, code, msg

    def body(self, service):
        if service in ("s3", "rds", "route53"):
            return f"<Error><Code>{self.code}</Code><Message>{escape(self.msg)}</Message></Error>".encode()
        return {"__type": self.code, "message": self.msg}
