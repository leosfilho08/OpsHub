"""Preferências de exibição e acessibilidade de cada pessoa. Ficam na conta para valer em qualquer computador;
o navegador guarda uma cópia para aplicar antes de a tela aparecer (ui/src/core/prefs.ts)."""
import json
import re
from typing import Any

from .area import Area

HOVER = ("none", "soft", "strong", "outline")
OPTIONS = {
    "theme": ("auto", "light", "dark"), "text": ("100", "110", "125", "150"), "font": ("normal", "readable"), "contrast": ("normal", "high"),
    "spacing": ("normal", "wide"), "links": ("auto", "underline"), "focus": ("normal", "strong"), "motion": ("auto", "reduce"),
    "targets": ("normal", "large"), "hv_btn": HOVER, "hv_link": HOVER, "hv_row": HOVER, "hv_nav": HOVER, "hv_color": ("brand", "blue", "green", "amber", "purple"),
    "tips": ("on", "off"), "tip_size": ("normal", "large"), "tip_delay": ("now", "short", "long"),
}


SCREEN = re.compile(r"[a-z0-9-]{1,30}")
ALL_SCREENS = "*"           # a pessoa pulou as explicações de todas as telas
MAX_SCREENS = 80


class PrefsMixin(Area):
    def my_prefs(self, actor):
        """None quando a pessoa nunca escolheu nada nesta conta (o navegador segue com o que tiver)."""
        row = self.db.one("SELECT prefs FROM users WHERE id=?", (actor["id"],))
        return json.loads(row["prefs"]) if row and row["prefs"] else None

    def set_my_prefs(self, actor, d):
        if not isinstance(d, dict):
            raise self.Error("preferências inválidas")
        for k, v in d.items():
            if k not in OPTIONS or v not in OPTIONS[k]:
                raise self.Error(f"preferência inválida: {str(k)[:40]}")
        self.db.x("UPDATE users SET prefs=? WHERE id=?", (json.dumps(d), actor["id"]))
        return d

    # ------------------------------------------------------------------ explicação na primeira visita a cada tela
    def my_screens(self, actor) -> list[Any]:
        """As telas cuja explicação esta pessoa já fechou."""
        return [r["screen"] for r in self.db.q("SELECT screen FROM screens_seen WHERE user_id=? ORDER BY screen", (actor["id"],))]

    def set_my_screens(self, actor, d) -> dict[str, Any]:
        """`seen`: fechou a desta tela. `all`: pulou todas. `reset`: quer ver todas de novo."""
        if d.get("reset"):
            self.db.x("DELETE FROM screens_seen WHERE user_id=?", (actor["id"],))
            return {"screens": []}
        name = ALL_SCREENS if d.get("all") else str(d.get("seen") or "")
        if not d.get("all") and not SCREEN.fullmatch(name):
            raise self.Error("tela inválida")
        self.db.x("INSERT OR IGNORE INTO screens_seen(user_id,screen) SELECT ?,? WHERE (SELECT COUNT(*) FROM screens_seen WHERE user_id=?)<?", (actor["id"], name, actor["id"], MAX_SCREENS))
        return {"screens": self.my_screens(actor)}
