"""Aviso de queda da própria Opsteira. Com o painel fora do ar, nenhum canal de aviso funciona, então quem avisa tem de estar em outro lugar.

O painel visita, de tempos em tempos, um endereço de um serviço de fora (Healthchecks.io, Uptime Kuma e outros). Quando as visitas param,
é ele que manda a mensagem. A visita só acontece com o painel saudável: banco, cofre e disco. Um painel travado também para de visitar."""
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from . import security
from .area import Area
from .notifyconfig import local_address

EVERY = (1, 5, 15)                # minutos
FAILS = 3                         # visitas seguidas sem resposta até avisar aqui
OUTSIDE = {"hc-ping.com": "Healthchecks.io", "uptime.betterstack.com": "Better Stack", "cronitor.link": "Cronitor"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k) -> None:
        return None


def visit(url) -> None:
    """Visita o endereço. Um redirecionamento conta como erro: quase sempre é a página de login, e não o endereço das visitas."""
    req = urllib.request.Request(security.http_only(url), headers={"User-Agent": "opsteira-panel"})
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
        r.read(1024)


class HeartbeatMixin(Area):
    heartbeat_fn = staticmethod(visit)
    _heartbeat: Any = None             # {at, ok_at, fails, error}: vale enquanto o painel está ligado

    def heartbeat_view(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        url, st = self.db.setting("heartbeat_url"), self._heartbeat or {}
        host = urlsplit(url).hostname or ""
        return {"on": bool(url), "where": OUTSIDE.get(host, host), "every": self._heartbeat_every(), "last": st.get("ok_at"), "error": st.get("error", ""), "choices": list(EVERY)}

    def _heartbeat_every(self) -> int:
        return int(self.db.setting("heartbeat_every") or 5)

    def heartbeat_save(self, actor, d) -> None:
        """Visita o endereço antes de salvar. Vazio mantém o que já estava."""
        self.require(actor, "admin")
        url = str(d.get("url") or "").strip() or self.db.setting("heartbeat_url")
        if not url:
            raise self.Error("cole o endereço que o serviço de fora deu")
        if local_address(url):
            raise self.Error("este endereço é deste mesmo computador: se ele cair, o serviço cai junto. Use um que rode em outro lugar")
        try:
            every = int(d.get("every") or self._heartbeat_every())
        except (TypeError, ValueError):
            every = 0
        if every not in EVERY:
            raise self.Error(f"escolha {', '.join(map(str, EVERY[:-1]))} ou {EVERY[-1]} minutos")
        error = self._visit(url)
        if error:
            raise self.Error(f"o teste falhou e nada foi salvo: {error}", 502)
        self.db.set_setting("heartbeat_url", url)
        self.db.set_setting("heartbeat_every", str(every))
        self._heartbeat = {"at": time.time(), "ok_at": time.time(), "fails": 0, "error": ""}
        self._heartbeat_alert(False)
        self.db.audit(actor["username"], "aviso_queda.ligado", OUTSIDE.get(urlsplit(url).hostname or "", urlsplit(url).hostname), f"a cada {every} min")

    def heartbeat_off(self, actor) -> None:
        self.require(actor, "admin")
        self.db.set_setting("heartbeat_url", "")
        self._heartbeat = None
        self._heartbeat_alert(False)
        self.db.audit(actor["username"], "aviso_queda.desligado", "")

    def _visit(self, url) -> str:
        """'' se deu certo; senão o motivo, sem mostrar o endereço, que vale como senha."""
        try:
            self.heartbeat_fn(url)
            return ""
        except urllib.error.HTTPError as e:
            return f"o serviço respondeu com o código {e.code}. Confira se copiou o endereço inteiro"
        except (OSError, ValueError) as e:
            return f"não foi possível abrir o endereço ({str(getattr(e, 'reason', e))[:120]})"

    def heartbeat_tick(self) -> None:
        url, now = self.db.setting("heartbeat_url"), time.time()
        st = self._heartbeat or {"at": 0, "ok_at": None, "fails": 0, "error": ""}
        if not url or now - st["at"] < self._heartbeat_every() * 60 or not all(self.p.access.ready_state().values()):
            return
        error = self._visit(url)
        self._heartbeat = {"at": now, "ok_at": st["ok_at"] if error else now, "fails": st["fails"] + 1 if error else 0, "error": error}
        self._heartbeat_alert(self._heartbeat["fails"] >= FAILS, error)

    def _heartbeat_alert(self, firing, detail="") -> None:
        self.set_alert("heartbeat.failed", firing, "warning", "O aviso de queda da Opsteira não está funcionando", f"o painel não consegue visitar o serviço de fora: {detail}")
