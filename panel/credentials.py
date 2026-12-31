"""O que o painel pode contar sobre uma credencial guardada sem nunca devolvê-la: os últimos caracteres, a data da troca e os testes feitos.
Vale para todas as integrações (IA, GitHub, GitLab, registries, avisos, login). O valor em si fica cifrado em `settings` ou na tabela da integração.
Nada aqui apaga ou troca uma credencial: um teste que falha só registra o que aconteceu."""
import contextlib
import time
from collections.abc import Iterator
from typing import Any

from .area import Area

KEEP = 20       # testes guardados por credencial

LABELS = {"ok": "conectado", "auth": "erro de autenticação", "invalid_key": "credencial inválida", "rate_limited": "limite de requisições", "provider_down": "falha temporária do provedor",
          "model_unavailable": "modelo indisponível", "network": "sem conexão", "other": "falhou"}
TEMPORARY = {"rate_limited", "provider_down", "network"}        # não dizem nada sobre a chave: ela pode estar certa


def failure_kind(status) -> str:
    """Traduz o código HTTP do provedor. 5xx e falta de rede nunca viram “chave errada”."""
    if status == 0:
        return "network"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "provider_down"
    return "auth" if status in (401, 403) else "other"


def view(row) -> dict[str, Any]:
    return {"ok": bool(row["ok"]), "kind": row["kind"], "label": LABELS.get(row["kind"], LABELS["other"]), "soft": row["kind"] in TEMPORARY, "at": row["at"],
            "detail": row["detail"], "model": row["model"], "latency_ms": row["latency_ms"], "by": row["user"]}


class CredentialsMixin(Area):
    def credential_record(self, user, name, ok, kind, detail, model="", latency_ms=None) -> None:
        self.db.x("INSERT INTO credential_checks(name,at,ok,kind,detail,model,latency_ms,user) VALUES(?,?,?,?,?,?,?,?)",
                  (name, time.time(), 1 if ok else 0, kind, str(detail)[:400], model, latency_ms, user))
        self.db.x("DELETE FROM credential_checks WHERE name=? AND id NOT IN (SELECT id FROM credential_checks WHERE name=? ORDER BY id DESC LIMIT ?)", (name, name, KEEP))

    def credential_checks(self, name, since=None) -> dict[str, Any]:
        """`last_test` só vale se foi feito depois da última mudança (`since`); o histórico guarda todos."""
        rows = [view(r) for r in self.db.q("SELECT * FROM credential_checks WHERE name=? ORDER BY id DESC LIMIT ?", (name, KEEP))]
        return {"last_test": rows[0] if rows and rows[0]["at"] >= (since or 0) else None, "history": rows}

    def credential_info(self, name, setting, tail=True) -> dict[str, Any]:
        """Situação de uma credencial guardada em `settings`. `tail=False` para senhas, das quais nem o final aparece."""
        v, at = self.db.setting(setting), self.db.setting_at(setting)
        return {"saved": bool(v), "hint": "…" + v[-4:] if tail and len(v) >= 12 else "", "updated_at": at if v else None, **self.credential_checks(name, at)}

    def credential_forget(self, name) -> None:
        self.db.x("DELETE FROM credential_checks WHERE name=?", (name,))

    @contextlib.contextmanager
    def credential_checked(self, actor, name) -> Iterator[dict[str, Any]]:
        """Roda um teste de conexão e guarda o resultado, inclusive quando ele falha."""
        check, t0 = {"detail": "conexão ok"}, time.time()
        try:
            yield check
        except self.Error as e:
            self.credential_record(actor["username"], name, False, e.extra.get("kind") or "other", e)
            raise
        self.credential_record(actor["username"], name, True, "ok", check["detail"], latency_ms=int((time.time() - t0) * 1000))
