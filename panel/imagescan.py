"""Vulnerabilidades conhecidas (CVE) da imagem pronta, com o Trivy: o programa instalado na máquina ou, sem ele, a imagem oficial.

A lista de vulnerabilidades fica num volume próprio, então só a primeira varredura do dia baixa algo. Sem internet vale a última lista;
se nem ela existir, a varredura é dada como não executada (nunca como "imagem limpa" nem como "imagem vulnerável").
"""
import json
import os
import re
import shutil
import threading

TRIVY_IMAGE = os.environ.get("PANEL_TRIVY_IMAGE") or "aquasec/trivy:0.77.0"
CACHE_VOLUME = "tb-trivy-cache"
FOUND = 10          # código de saída pedido ao Trivy quando há achado: qualquer outro diferente de zero é falha dele
ARGS = ["image", "--quiet", "--scanners", "vuln", "--severity", "CRITICAL", "--ignore-unfixed", "--exit-code", str(FOUND), "--format", "json", "--skip-version-check"]
OFFLINE = ["--skip-db-update", "--skip-java-db-update"]
SHOWN = 15


def summary(out):
    """Texto curto a partir do JSON do Trivy: um achado por linha, com a versão que corrige."""
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return out.strip()[-1500:]
    seen = []
    for r in data.get("Results") or []:
        for v in r.get("Vulnerabilities") or []:
            line = f"  {v.get('VulnerabilityID', '?')}  {v.get('PkgName', '?')} {v.get('InstalledVersion', '')} → corrigida em {v.get('FixedVersion') or '?'}"
            if line not in seen:
                seen.append(line)
    more = [f"  … e mais {len(seen) - SHOWN}"] if len(seen) > SHOWN else []
    return "\n".join(["vulnerabilidades CRITICAL com correção disponível:", *seen[:SHOWN], *more]) if seen else "nenhuma vulnerabilidade CRITICAL com correção disponível"


class ImageScanMixin:
    _scan_lock = threading.Lock()       # o Trivy não aceita duas varreduras usando a mesma pasta de cache

    def _trivy(self, args):
        if shutil.which("trivy"):
            return self._run_raw(["trivy", *args])
        proxy = [x for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY") if os.environ.get(k) for x in ("-e", k)]
        if any(re.search(r"//(localhost|127\.)", os.environ.get(k, "")) for k in ("HTTP_PROXY", "HTTPS_PROXY")):
            proxy += ["--network", "host"]        # proxy que só escuta nesta máquina: da rede do Docker não se chega nele
        return self._run(["run", "--rm", *proxy, "-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", f"{CACHE_VOLUME}:/root/.cache/trivy", TRIVY_IMAGE, *args], timeout=900)

    def scan_image(self, image):
        """→ (sem CVE crítica corrigível, resumo, a varredura rodou)."""
        with self._scan_lock:
            rc, out = self._trivy([*ARGS, image])
            if rc not in (0, FOUND):
                rc, again = self._trivy([*ARGS, *OFFLINE, image])
                out = again if rc in (0, FOUND) else out
        if rc not in (0, FOUND):
            return True, (out.strip().splitlines() or ["sem detalhes"])[-1][-400:], False
        return rc == 0, summary(out), True
