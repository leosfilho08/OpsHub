"""Preferências de exibição e acessibilidade de cada pessoa. Ficam na conta para valer em qualquer computador;
o navegador guarda uma cópia para aplicar antes de a tela aparecer (static/js/core/prefs.js)."""
import json

HOVER = ("none", "soft", "strong", "outline")
OPTIONS = {
    "theme": ("auto", "light", "dark"), "text": ("100", "110", "125", "150"), "font": ("normal", "readable"), "contrast": ("normal", "high"),
    "spacing": ("normal", "wide"), "links": ("auto", "underline"), "focus": ("normal", "strong"), "motion": ("auto", "reduce"), "effects": ("full", "lite"),
    "targets": ("normal", "large"), "hv_btn": HOVER, "hv_link": HOVER, "hv_row": HOVER, "hv_nav": HOVER, "hv_color": ("brand", "blue", "green", "amber", "purple"),
    "tips": ("on", "off"), "tip_size": ("normal", "large"), "tip_delay": ("now", "short", "long"),
}


class PrefsMixin:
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
