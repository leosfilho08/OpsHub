"""Login, conta própria, usuários e acesso."""
from typing import Any

from .. import __version__, security
from ..about import sees_versions
from . import Redirect


def register(route, panel) -> None:
    @route("GET", "/api/me", "viewer", client="self")
    def me(ctx) -> dict[str, Any]:
        out = {"username": ctx.user["username"], "role": ctx.user["role"], "totp": bool(ctx.user.get("totp_enabled")), "must_2fa": bool(ctx.user.get("must_2fa")), "prefs": panel.access.my_prefs(ctx.user), "guide": panel.system.guide_first(ctx.user), "screens": panel.access.my_screens(ctx.user)}
        if sees_versions(ctx.user):
            out["version"] = __version__
        if ctx.user.get("client_id") is not None:
            out["client"] = (panel.db.one("SELECT name FROM clients WHERE id=?", (ctx.user["client_id"],)) or {"name": ""})["name"] or "organização"
            out["org"] = panel.orgs.org_brief(ctx.user)
        ck = security.cookie_value(ctx.headers.get("Cookie", ""))
        if ck and not ctx.headers.get("Authorization"):         # sessão do navegador (cookie): devolve o token anti-CSRF depois de recarregar a página
            out["csrf"] = security.csrf_for(ck)
        return out

    @route("GET", "/api/auth/config")
    def auth_config(ctx) -> dict[str, Any]: return panel.access.auth_public(ctx.ip)

    @route("GET", "/api/auth/captcha")
    def auth_captcha(ctx) -> dict[str, Any]: return panel.access.captcha_new()

    @route("POST", "/api/login/mfa")
    def login_mfa(ctx) -> dict[str, Any]:
        tok, u = panel.access.login_mfa(str(ctx.body.get("ticket", "")), str(ctx.body.get("code", "")), ctx.ip, ctx.headers.get("User-Agent", ""))
        return {"token": tok, "user": u}

    @route("POST", "/api/login/otp")
    def login_otp(ctx) -> dict[str, Any]:
        tok, u = panel.access.login_otp(str(ctx.body.get("ticket", "")), str(ctx.body.get("code", "")), ctx.ip, ctx.headers.get("User-Agent", ""))
        return {"token": tok, "user": u}

    @route("POST", "/api/login/otp/resend")
    def login_otp_resend(ctx): return panel.access.login_otp_resend(str(ctx.body.get("ticket", "")), ctx.ip)

    @route("GET", "/api/access/invites", "admin")
    def invites_list(ctx): return panel.access.invites_list(ctx.user)

    @route("POST", "/api/access/invites", "admin")
    def invite_add(ctx): return panel.access.invite_add(ctx.user, ctx.body)

    @route("POST", "/api/access/invites/remove", "admin")
    def invite_remove(ctx): return panel.access.invite_remove(ctx.user, ctx.body.get("email", ""))

    @route("POST", "/api/auth/google/start")
    def google_start(ctx): return panel.access.google_start(ctx.ip)

    @route("GET", "/api/auth/google/callback")
    def google_callback(ctx):
        q = ctx.query
        return Redirect(panel.access.google_callback(q.get("code", ""), q.get("state", ""), q.get("error", ""), ctx.ip))

    @route("POST", "/api/auth/google/finish")
    def google_finish(ctx): return panel.access.google_finish(str(ctx.body.get("x", "")), ctx.ip, ctx.headers.get("User-Agent", ""))

    @route("POST", "/api/auth/forgot")
    def auth_forgot(ctx) -> dict[str, Any]: return panel.access.forgot_password(str(ctx.body.get("identifier", "")), ctx.ip, ctx.body.get("captcha"))

    @route("POST", "/api/auth/reset/check")
    def auth_reset_check(ctx) -> dict[str, Any]: return panel.access.reset_check(str(ctx.body.get("token", "")))

    @route("POST", "/api/auth/reset")
    def auth_reset(ctx) -> dict[str, Any]: return panel.access.reset_password(str(ctx.body.get("token", "")), str(ctx.body.get("password", "")), str(ctx.body.get("code", "")), ctx.ip)

    @route("POST", "/api/auth/verify-email")
    def auth_verify_email(ctx) -> dict[str, Any]: return panel.access.verify_email(str(ctx.body.get("token", "")))

    @route("GET", "/api/auth/settings", "admin")
    def auth_settings_get(ctx) -> dict[str, Any]: return panel.access.auth_settings(ctx.user)

    @route("PUT", "/api/auth/settings", "admin")
    def auth_settings_put(ctx) -> dict[str, Any]: return panel.access.auth_settings_set(ctx.user, ctx.body)

    @route("POST", "/api/users/{name}/reset-link", "admin")
    def user_reset_link(ctx, name) -> dict[str, Any]: return panel.access.admin_reset_link(ctx.user, name)

    @route("PUT", "/api/me/prefs", "viewer", client="self")
    def my_prefs(ctx): return panel.access.set_my_prefs(ctx.user, ctx.body)

    @route("POST", "/api/me/screens", "viewer", client="self")
    def my_screens(ctx) -> dict[str, Any]: return panel.access.set_my_screens(ctx.user, ctx.body)

    @route("GET", "/api/me/profile", "viewer", client="self")
    def my_profile(ctx): return panel.access.my_profile(ctx.user)

    @route("PUT", "/api/me/email", "viewer", client="self")
    def my_email(ctx) -> dict[str, Any]: return panel.access.set_my_email(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("email", "")))

    @route("POST", "/api/me/google/unlink", "viewer", client="self")
    def my_google_unlink(ctx) -> dict[str, Any]: return panel.access.google_unlink(ctx.user, str(ctx.body.get("password", "")))

    @route("GET", "/api/me/2fa", "viewer", client="self")
    def twofa_get(ctx) -> dict[str, Any]: return panel.access.twofa_status(ctx.user)

    @route("POST", "/api/me/2fa/setup", "viewer", client="self")
    def twofa_setup(ctx): return panel.access.twofa_setup(ctx.user, str(ctx.body.get("password", "")))

    @route("POST", "/api/me/2fa/enable", "viewer", client="self")
    def twofa_enable(ctx): return panel.access.twofa_enable(ctx.user, str(ctx.body.get("code", "")))

    @route("POST", "/api/me/2fa/disable", "viewer", client="self")
    def twofa_disable(ctx): return panel.access.twofa_disable(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("code", "")))

    @route("POST", "/api/me/2fa/recovery", "viewer", client="self")
    def twofa_recovery(ctx) -> dict[str, Any]: return panel.access.twofa_regenerate_codes(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("code", "")))

    @route("GET", "/api/me/sessions", "viewer", client="self")
    def sessions_get(ctx) -> list[dict[str, Any]]: return panel.access.sessions(ctx.user)

    @route("DELETE", "/api/me/sessions/{sid}", "viewer", client="self")
    def sessions_del(ctx, sid) -> dict[str, Any]:
        panel.access.session_revoke(ctx.user, sid)
        return {"ok": True}

    @route("POST", "/api/me/sessions/revoke-others", "viewer", client="self")
    def sessions_others(ctx) -> dict[str, Any]:
        panel.access.sessions_revoke_others(ctx.user)
        return {"ok": True}

    @route("POST", "/api/users/{name}/2fa/reset", "admin")
    def user_2fa_reset(ctx, name) -> dict[str, Any]:
        panel.access.twofa_reset(ctx.user, name)
        return {"ok": True}

    @route("POST", "/api/users/{name}/sessions/revoke", "admin")
    def user_sessions_revoke(ctx, name) -> dict[str, Any]:
        panel.access.sessions_revoke_user(ctx.user, name)
        return {"ok": True}

    @route("GET", "/api/users", "admin")
    def users(ctx) -> list[Any]: return panel.db.q("SELECT username,role,disabled,created_at,totp_enabled,email,email_verified,client_id,org_admin,(google_sub<>'') AS google FROM users ORDER BY username")

    @route("POST", "/api/users", "admin")
    def users_create(ctx) -> dict[str, Any]:
        panel.access.create_user(ctx.user, str(ctx.body.get("username", "")), str(ctx.body.get("password", "")), str(ctx.body.get("role", "viewer")), str(ctx.body.get("email", "")), ctx.body.get("client_id"), bool(ctx.body.get("org_admin")))
        return {"ok": True}

    @route("PATCH", "/api/users/{name}", "admin")
    def users_patch(ctx, name) -> dict[str, Any]:
        b = ctx.body
        panel.access.set_user(ctx.user, name, b.get("role"), b.get("disabled"), b.get("password"), b.get("email"), b.get("client_id", False), b.get("org_admin"))
        return {"ok": True}

    @route("POST", "/api/me/password", "viewer", client="self")
    def my_pw(ctx) -> dict[str, Any]:
        panel.access.change_own_password(ctx.user, str(ctx.body.get("old", "")), str(ctx.body.get("new", "")))
        return {"ok": True}

    @route("POST", "/api/tokens", "dev", client="self")
    def tokens(ctx) -> dict[str, Any]: return {"token": panel.access.create_api_token(ctx.user, str(ctx.body.get("label", "api")), ctx.body.get("days", 90), ctx.body.get("scope", ""), ctx.body.get("app_id"))}

    @route("GET", "/api/tokens", "dev", client="self")
    def tokens_list(ctx) -> list[dict[str, Any]]: return panel.access.api_tokens(ctx.user)
