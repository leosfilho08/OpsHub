"""Servidor HTTP (JSON + arquivos estáticos). Autenticação por token Bearer (sem cookies, logo sem CSRF)."""
import gzip
import hashlib
import hmac
import json
import mimetypes
import re
import socket
import ssl
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import security, websocket
from .logs import get_logger
from .service import Panel, PanelError

COMPRESSIBLE = {"application/json", "application/javascript", "text/javascript", "image/svg+xml", "application/xml"}
_GZ = {}


def _gzip(data: bytes, cache=False) -> bytes:
    """gzip; os arquivos estáticos ficam em cache para a CPU ser gasta uma vez só."""
    if not cache:
        return gzip.compress(data, 4, mtime=0)
    key = (len(data), hash(data))
    if key not in _GZ:
        if len(_GZ) > 64:
            _GZ.clear()
        _GZ[key] = gzip.compress(data, 5, mtime=0)
    return _GZ[key]


STATIC = Path(__file__).parent / "static"
MAX_BODY = 1_000_000


class Redirect(str):
    """Resposta 302 para um caminho do próprio painel (usada no retorno do login com Google)."""


def make_handler(panel: Panel):
    routes = []
    nets = security.parse_nets(panel.cfg.trusted_proxies)
    rl_pub, rl_auth, rl_hook = security.RateLimiter(panel.cfg.rate_public), security.RateLimiter(panel.cfg.rate_auth), security.RateLimiter(max(600, panel.cfg.rate_public))
    access, errlog = get_logger(panel.cfg.logs_dir, "access"), get_logger(panel.cfg.logs_dir, "panel")

    def route(method, pattern, role=None):
        rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")
        def deco(fn):
            routes.append((method, rx, role, fn))
            return fn
        return deco

    # ------------------------------------------------------------------ rotas
    @route("GET", "/api/me", "viewer")
    def me(ctx):
        out = {"username": ctx.user["username"], "role": ctx.user["role"], "totp": bool(ctx.user.get("totp_enabled")), "must_2fa": bool(ctx.user.get("must_2fa"))}
        ck = security.cookie_value(ctx.headers.get("Cookie", ""))
        if ck and not ctx.headers.get("Authorization"):         # sessão do navegador (cookie): devolve o token anti-CSRF depois de recarregar a página
            out["csrf"] = security.csrf_for(ck)
        return out

    # ------------------------------------------------------------------ login: captcha, Google, recuperação de senha
    @route("GET", "/api/auth/config")
    def auth_config(ctx): return panel.auth_public(ctx.ip)

    @route("GET", "/api/auth/captcha")
    def auth_captcha(ctx): return panel.captcha_new()

    @route("POST", "/api/login/mfa")
    def login_mfa(ctx):
        tok, u = panel.login_mfa(str(ctx.body.get("ticket", "")), str(ctx.body.get("code", "")), ctx.ip, ctx.headers.get("User-Agent", ""))
        return {"token": tok, "user": u}

    @route("POST", "/api/login/otp")
    def login_otp(ctx):
        tok, u = panel.login_otp(str(ctx.body.get("ticket", "")), str(ctx.body.get("code", "")), ctx.ip, ctx.headers.get("User-Agent", ""))
        return {"token": tok, "user": u}

    @route("POST", "/api/login/otp/resend")
    def login_otp_resend(ctx): return panel.login_otp_resend(str(ctx.body.get("ticket", "")), ctx.ip)

    @route("GET", "/api/access/invites", "admin")
    def invites_list(ctx): return panel.invites_list(ctx.user)

    @route("POST", "/api/access/invites", "admin")
    def invite_add(ctx): return panel.invite_add(ctx.user, ctx.body)

    @route("POST", "/api/access/invites/remove", "admin")
    def invite_remove(ctx): return panel.invite_remove(ctx.user, ctx.body.get("email", ""))

    @route("POST", "/api/auth/google/start")
    def google_start(ctx): return panel.google_start(ctx.ip)

    @route("GET", "/api/auth/google/callback")
    def google_callback(ctx):
        from urllib.parse import unquote_plus
        q = {k: unquote_plus(v) for k, v in ctx.query.items()}
        return Redirect(panel.google_callback(q.get("code", ""), q.get("state", ""), q.get("error", ""), ctx.ip))

    @route("POST", "/api/auth/google/finish")
    def google_finish(ctx): return panel.google_finish(str(ctx.body.get("x", "")), ctx.ip, ctx.headers.get("User-Agent", ""))

    @route("POST", "/api/auth/forgot")
    def auth_forgot(ctx): return panel.forgot_password(str(ctx.body.get("identifier", "")), ctx.ip, ctx.body.get("captcha"))

    @route("POST", "/api/auth/reset/check")
    def auth_reset_check(ctx): return panel.reset_check(str(ctx.body.get("token", "")))

    @route("POST", "/api/auth/reset")
    def auth_reset(ctx): return panel.reset_password(str(ctx.body.get("token", "")), str(ctx.body.get("password", "")), str(ctx.body.get("code", "")), ctx.ip)

    @route("POST", "/api/auth/verify-email")
    def auth_verify_email(ctx): return panel.verify_email(str(ctx.body.get("token", "")))

    @route("GET", "/api/auth/settings", "admin")
    def auth_settings_get(ctx): return panel.auth_settings(ctx.user)

    @route("PUT", "/api/auth/settings", "admin")
    def auth_settings_put(ctx): return panel.auth_settings_set(ctx.user, ctx.body)

    @route("POST", "/api/users/{name}/reset-link", "admin")
    def user_reset_link(ctx, name): return panel.admin_reset_link(ctx.user, name)

    @route("GET", "/api/me/profile", "viewer")
    def my_profile(ctx): return panel.my_profile(ctx.user)

    @route("PUT", "/api/me/email", "viewer")
    def my_email(ctx): return panel.set_my_email(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("email", "")))

    @route("POST", "/api/me/google/unlink", "viewer")
    def my_google_unlink(ctx): return panel.google_unlink(ctx.user, str(ctx.body.get("password", "")))

    @route("GET", "/api/me/2fa", "viewer")
    def twofa_get(ctx): return panel.twofa_status(ctx.user)

    @route("POST", "/api/me/2fa/setup", "viewer")
    def twofa_setup(ctx): return panel.twofa_setup(ctx.user, str(ctx.body.get("password", "")))

    @route("POST", "/api/me/2fa/enable", "viewer")
    def twofa_enable(ctx): return panel.twofa_enable(ctx.user, str(ctx.body.get("code", "")))

    @route("POST", "/api/me/2fa/disable", "viewer")
    def twofa_disable(ctx): return panel.twofa_disable(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("code", "")))

    @route("POST", "/api/me/2fa/recovery", "viewer")
    def twofa_recovery(ctx): return panel.twofa_regenerate_codes(ctx.user, str(ctx.body.get("password", "")), str(ctx.body.get("code", "")))

    @route("GET", "/api/me/sessions", "viewer")
    def sessions_get(ctx): return panel.sessions(ctx.user)

    @route("DELETE", "/api/me/sessions/{sid}", "viewer")
    def sessions_del(ctx, sid):
        panel.session_revoke(ctx.user, sid)
        return {"ok": True}

    @route("POST", "/api/me/sessions/revoke-others", "viewer")
    def sessions_others(ctx):
        panel.sessions_revoke_others(ctx.user)
        return {"ok": True}

    @route("POST", "/api/users/{name}/2fa/reset", "admin")
    def user_2fa_reset(ctx, name):
        panel.twofa_reset(ctx.user, name)
        return {"ok": True}

    @route("POST", "/api/users/{name}/sessions/revoke", "admin")
    def user_sessions_revoke(ctx, name):
        panel.sessions_revoke_user(ctx.user, name)
        return {"ok": True}

    @route("GET", "/api/security/policy", "admin")
    def policy_get(ctx): return panel.security_policy()

    @route("PUT", "/api/security/policy", "admin")
    def policy_put(ctx): return panel.security_policy_set(ctx.user, ctx.body or {})

    @route("GET", "/api/update", "admin")
    def update_status(ctx): return panel.update_status(ctx.user)

    @route("POST", "/api/update/check", "admin")
    def update_check(ctx): return panel.update_check(ctx.user)

    @route("POST", "/api/update/apply", "admin")
    def update_apply(ctx): return panel.update_apply(ctx.user, ctx.body)

    @route("POST", "/api/update/rollback", "admin")
    def update_rollback(ctx): return panel.update_rollback(ctx.user, ctx.body)

    @route("GET", "/api/doctor", "dev")
    def doctor(ctx): return panel.doctor()

    @route("GET", "/api/onboarding", "viewer")
    def onboarding(ctx): return panel.onboarding()

    @route("POST", "/api/onboarding/dismiss", "admin")
    def onboarding_dismiss(ctx): return panel.onboarding_dismiss(ctx.user)

    @route("GET", "/api/readiness", "viewer")
    def readiness(ctx): return panel.readiness()

    @route("GET", "/api/overview", "viewer")
    def overview(ctx): return panel.overview(ctx.user)

    @route("GET", "/api/apps", "viewer")
    def apps(ctx): return [panel.app_view(a, ctx.user, full=False) for a in panel.db.q("SELECT * FROM apps ORDER BY name")]

    @route("POST", "/api/apps", "dev")
    def create_app(ctx):
        aid = panel.create_app(ctx.user, ctx.body)
        return {"id": aid}

    @route("GET", "/api/apps/{id}", "viewer")
    def app_get(ctx, id): return panel.app_view(panel.get_app(int(id)), ctx.user)

    @route("PATCH", "/api/apps/{id}", "dev")
    def app_patch(ctx, id):
        panel.update_app(ctx.user, int(id), ctx.body)
        return {"ok": True}

    @route("DELETE", "/api/apps/{id}", "admin")
    def app_del(ctx, id):
        panel.delete_app(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/deploy", "dev")
    def deploy(ctx, id): return {"deployment": panel.start_deploy(ctx.user["username"], int(id))}

    @route("POST", "/api/apps/{id}/rollback", "dev")
    def rollback(ctx, id): return {"deployment": panel.start_rollback(ctx.user, int(id), (ctx.body or {}).get("deployment_id"), bool((ctx.body or {}).get("backup_first")))}

    @route("POST", "/api/apps/{id}/restart", "dev")
    def restart(ctx, id):
        panel.restart_app(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/scale", "dev")
    def scale(ctx, id):
        b = ctx.body or {}
        return {"deployment": panel.start_scale(ctx.user, int(id), b.get("replicas"), b.get("server_ids"))}

    @route("POST", "/api/deployments/{id}/approve", "admin")
    def approve(ctx, id):
        panel.approve_deployment(ctx.user, int(id), True)
        return {"ok": True}

    @route("POST", "/api/deployments/{id}/reject", "admin")
    def reject(ctx, id):
        panel.approve_deployment(ctx.user, int(id), False)
        return {"ok": True}

    @route("GET", "/api/servers", "viewer")
    def servers(ctx): return panel.servers()

    @route("POST", "/api/servers", "admin")
    def servers_add(ctx):
        b = ctx.body or {}
        return {"id": panel.add_server(ctx.user, str(b.get("name", "")), str(b.get("host", "")), str(b.get("ssh_user", "")), b.get("ssh_port", 22))}

    @route("POST", "/api/servers/{id}/check", "dev")
    def servers_check(ctx, id): return panel.check_server(ctx.user, int(id))

    @route("DELETE", "/api/servers/{id}", "admin")
    def servers_del(ctx, id):
        panel.delete_server(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/proxy", "viewer")
    def proxy_get(ctx): return panel.proxy_status()

    @route("PUT", "/api/proxy", "admin")
    def proxy_put(ctx):
        b = ctx.body or {}
        return panel.proxy_configure(ctx.user, bool(b.get("enabled")), b.get("http_port", 80), b.get("https_port", 443), str(b.get("email", "")))

    @route("GET", "/api/notifications", "admin")
    def notif_get(ctx): return panel.notify_settings(ctx.user)

    @route("PUT", "/api/notifications", "admin")
    def notif_put(ctx):
        panel.notify_configure(ctx.user, ctx.body or {})
        return {"ok": True}

    @route("POST", "/api/notifications/test", "admin")
    def notif_test(ctx):
        panel.notify_test(ctx.user)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/deployments", "viewer")
    def deployments(ctx, id): return panel.deployments(int(id))

    @route("GET", "/api/apps/{id}/history", "viewer")
    def commits_list(ctx, id):
        q = ctx.query
        return panel.history_list(int(id), ctx.user, q=q.get("q", ""), author=q.get("author", ""), deployment=q.get("deployment") or None,
                                  limit=q.get("limit", 50), offset=q.get("offset", 0), since=q.get("since") or None, until=q.get("until") or None)

    @route("GET", "/api/apps/{id}/history/{sha}", "viewer")
    def commits_one(ctx, id, sha): return panel.history_commit(int(id), sha, ctx.user, diff=bool(ctx.query.get("diff")))

    @route("POST", "/api/apps/{id}/history-sync", "dev")
    def commits_sync(ctx, id): return panel.history_sync(ctx.user, int(id), ctx.body.get("limit"))

    @route("GET", "/api/deployments/{id}/history", "viewer")
    def dep_commits(ctx, id): return panel.deployment_history(int(id), ctx.user)

    @route("GET", "/api/deployments/{id}", "viewer")
    def dep(ctx, id): return panel.deployment_view(int(id))

    @route("GET", "/api/apps/{id}/env", "viewer")
    def env_get(ctx, id): return panel.get_env(ctx.user, int(id), reveal=ctx.query.get("reveal") == "1")

    @route("PUT", "/api/apps/{id}/env", "dev")
    def env_put(ctx, id):
        panel.set_env(ctx.user, int(id), ctx.body.get("set", []), ctx.body.get("delete", []))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/logs", "dev")
    def logs(ctx, id):
        a = panel.get_app(int(id))
        return {"logs": panel.engine.logs(f"tb-{a['slug']}", 300)}

    @route("GET", "/api/apps/{id}/commits", "viewer")
    def commits(ctx, id): return panel.commits(int(id))

    @route("GET", "/api/apps/{id}/webhook", "dev")
    def app_hook(ctx, id): return panel.webhook_status(int(id))

    @route("POST", "/api/apps/{id}/webhook", "admin")
    def app_hook_make(ctx, id): return panel.webhook_install(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/webhook/remove", "admin")
    def app_hook_del(ctx, id): return panel.webhook_remove(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/domain-check", "dev")
    def app_domain_check(ctx, id): return panel.domain_check(int(id), str(ctx.query.get("domain", "")))

    @route("GET", "/api/apps/{id}/usage", "viewer")
    def app_usage(ctx, id): return panel.app_usage(int(id), int(ctx.query.get("days", 7) or 7))

    @route("GET", "/api/usage", "viewer")
    def usage_all(ctx): return panel.usage_overview(int(ctx.query.get("days", 7) or 7))

    @route("GET", "/api/build-cache", "dev")
    def build_cache(ctx): return panel.build_cache_get()

    @route("POST", "/api/build-cache", "admin")
    def build_cache_set(ctx): return panel.build_cache_set(ctx.user, ctx.body)

    @route("GET", "/api/security/password-policy", "viewer")
    def pw_policy(ctx): return panel.pw_policy()

    @route("POST", "/api/security/password-policy", "admin")
    def pw_policy_set(ctx): return panel.pw_policy_set(ctx.user, ctx.body)

    @route("GET", "/api/apps/{id}/ci", "viewer")
    def app_ci(ctx, id): return panel.ci_runs(int(id), str(ctx.query.get("sha", "")))

    @route("GET", "/api/apps/{id}/ci/{run}", "viewer")
    def app_ci_run(ctx, id, run): return panel.ci_run(int(id), run)

    @route("GET", "/api/apps/{id}/metrics", "viewer")
    def metrics(ctx, id): return panel.metrics(int(id), float(ctx.query.get("hours", 6)))

    @route("GET", "/api/apps/{id}/databases", "viewer")
    def app_dbs(ctx, id):
        return panel.db.q("SELECT d.id,d.name,d.engine,ad.env_name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (int(id),))

    @route("POST", "/api/apps/{id}/databases", "dev")
    def link_db(ctx, id):
        panel.link_database(ctx.user, int(id), int(ctx.body.get("database_id", 0)), ctx.body.get("env_name"))
        return {"ok": True}

    @route("DELETE", "/api/apps/{id}/databases/{dbid}", "dev")
    def unlink_db(ctx, id, dbid):
        panel.unlink_database(ctx.user, int(id), int(dbid))
        return {"ok": True}

    @route("GET", "/api/databases", "viewer")
    def dbs(ctx): return panel.databases(ctx.user)

    @route("POST", "/api/databases", "dev")
    def dbs_create(ctx): return {"id": panel.create_database(ctx.user, str(ctx.body.get("name", "")), str(ctx.body.get("engine", "")), ctx.body.get("storage_id") or None)}

    @route("POST", "/api/databases/{id}/backup", "dev")
    def dbs_backup(ctx, id):
        r = panel.backup_database(ctx.user, int(id))
        return {"id": r["id"], "file": r["file"], "size": r["size"]}

    @route("GET", "/api/databases/{id}", "viewer")
    def dbs_detail(ctx, id): return panel.database_detail(ctx.user, int(id))

    @route("PUT", "/api/databases/{id}", "admin")
    def dbs_edit(ctx, id): return panel.database_update(ctx.user, int(id), ctx.body)

    @route("POST", "/api/databases/{id}/action", "dev")
    def dbs_action(ctx, id): return panel.database_action(ctx.user, int(id), str(ctx.body.get("action", "")))

    @route("GET", "/api/databases/{id}/logs", "dev")
    def dbs_logs(ctx, id): return panel.database_logs(ctx.user, int(id))

    @route("POST", "/api/databases/{id}/reveal", "admin")
    def dbs_reveal(ctx, id): return panel.database_reveal(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/versions", "viewer")
    def versions_get(ctx, id): return panel.rollback_overview(int(id))

    @route("GET", "/api/apps/{id}/rollback-plan", "viewer")
    def rb_plan(ctx, id): return panel.rollback_plan(int(id), int(ctx.query.get("deployment", 0)))

    @route("POST", "/api/apps/{id}/commit-deploy", "dev")
    def commit_deploy(ctx, id): return {"deployment": panel.start_commit(ctx.user, int(id), ctx.body.get("sha"), bool(ctx.body.get("validate_only")))}

    @route("POST", "/api/apps/{id}/check", "dev")
    def app_check(ctx, id): return {"deployment": panel.start_deploy(ctx.user["username"], int(id), "check")}

    @route("GET", "/api/apps/{id}/pipeline-code", "viewer")
    def pc_get(ctx, id): return panel.pipeline_code_get(int(id))

    @route("POST", "/api/pipeline-code/check", "viewer")
    def pc_check(ctx): return panel.pipeline_code_check(ctx.body.get("code", ""))

    @route("PUT", "/api/apps/{id}/pipeline-code", "dev")
    def pc_put(ctx, id): return panel.pipeline_code_set(ctx.user, int(id), ctx.body.get("code", ""))

    @route("GET", "/api/deployments/{id}/diagnosis", "viewer")
    def diag_get(ctx, id): return {"diagnosis": panel.diagnosis_for(int(id))}

    @route("POST", "/api/deployments/{id}/diagnosis", "dev")
    def diag_ai(ctx, id): return {"diagnosis": panel.ai_explain(ctx.user, int(id))}

    # ---- jobs (cron) e workers
    @route("GET", "/api/apps/{id}/jobs", "viewer")
    def jobs_list(ctx, id): return panel.job_runs(int(id))

    @route("POST", "/api/apps/{id}/jobs/run", "dev")
    def jobs_run(ctx, id):
        return {"run_id": panel.run_job(int(id), "manual", ctx.user)}

    @route("GET", "/api/jobs/runs/{id}", "viewer")
    def jobs_log(ctx, id): return panel.job_run_log(int(id))

    @route("POST", "/api/cron/preview", "viewer")
    def cron_prev(ctx): return panel.cron_preview(str((ctx.body or {}).get("expr", "")))

    # ---- previews por PR
    @route("GET", "/api/apps/{id}/previews", "viewer")
    def prev_list(ctx, id): return {"settings": panel.preview_settings(int(id)), "previews": panel.previews_list(int(id))}

    @route("PUT", "/api/apps/{id}/previews", "dev")
    def prev_cfg(ctx, id): return panel.previews_configure(ctx.user, int(id), ctx.body or {})

    @route("POST", "/api/apps/{id}/previews/sync", "dev")
    def prev_sync(ctx, id): return panel.previews_sync(int(id))

    @route("DELETE", "/api/previews/{id}", "dev")
    def prev_del(ctx, id): return panel.previews_remove(ctx.user, int(id))

    # ---- projetos iniciais (templates de um clique)
    @route("GET", "/api/starters", "viewer")
    def stp_list(ctx): return panel.starters()

    @route("GET", "/api/starters/{id}/files", "viewer")
    def stp_files(ctx, id): return panel.starter_files(id)

    @route("GET", "/api/starters/{id}/zip", "viewer")
    def stp_zip(ctx, id): return (panel.starter_zip(id), "application/zip")

    @route("POST", "/api/starters/{id}/create", "dev")
    def stp_create(ctx, id): return panel.starter_create(ctx.user, id, ctx.body or {})

    # ---- infraestrutura (OpenTofu/Terraform)
    @route("GET", "/api/infra", "dev")
    def infra_l(ctx): return {"status": panel.infra_status(), "workspaces": panel.infra_list(ctx.user), "available": panel.infra_discover(ctx.user)}

    @route("POST", "/api/infra", "admin")
    def infra_c(ctx): return panel.infra_create(ctx.user, ctx.body or {})

    @route("GET", "/api/infra/{id}", "dev")
    def infra_g(ctx, id): return panel.infra_view(int(id))

    @route("DELETE", "/api/infra/{id}", "admin")
    def infra_d(ctx, id): return panel.infra_delete(ctx.user, int(id))

    @route("PUT", "/api/infra/{id}/vars", "admin")
    def infra_v(ctx, id): return panel.infra_set_vars(ctx.user, int(id), ctx.body or {})

    @route("POST", "/api/infra/{id}/action", "dev")
    def infra_a(ctx, id):
        b = ctx.body or {}
        return panel.infra_action(ctx.user, int(id), str(b.get("action", "")), b)

    @route("GET", "/api/infra/{id}/runs", "dev")
    def infra_r(ctx, id): return panel.infra_runs(ctx.user, int(id))

    @route("GET", "/api/infra/runs/{id}", "dev")
    def infra_run(ctx, id): return panel.infra_run(ctx.user, int(id))

    @route("GET", "/api/infra/{id}/file", "dev")
    def infra_f(ctx, id):
        from urllib.parse import unquote
        return panel.infra_file(ctx.user, int(id), unquote(ctx.query.get("name", "")))

    @route("GET", "/api/infra/{id}/resources", "dev")
    def infra_res(ctx, id): return panel.infra_resources(ctx.user, int(id))

    # ---- clientes, status público e uso
    @route("GET", "/api/clients", "dev")
    def cl_list(ctx): return panel.clients(ctx.user)

    @route("POST", "/api/clients", "admin")
    def cl_new(ctx): return panel.client_create(ctx.user, ctx.body or {})

    @route("PUT", "/api/clients/{id}", "admin")
    def cl_put(ctx, id): return panel.client_update(ctx.user, int(id), ctx.body or {})

    @route("DELETE", "/api/clients/{id}", "admin")
    def cl_del(ctx, id): return panel.client_delete(ctx.user, int(id))

    @route("POST", "/api/clients/{id}/rotate", "admin")
    def cl_rot(ctx, id): return panel.client_rotate_token(ctx.user, int(id))

    @route("GET", "/api/clients/{id}/usage", "dev")
    def cl_usage(ctx, id):
        q = ctx.query
        return panel.usage_report(ctx.user, int(id), q.get("start"), q.get("end"))

    @route("GET", "/api/clients/{id}/usage.csv", "dev")
    def cl_usage_csv(ctx, id):
        q = ctx.query
        return (panel.usage_csv(ctx.user, int(id), q.get("start"), q.get("end")), "text/csv")

    @route("GET", "/api/public/status/{key}")
    def pub_status(ctx, key): return panel.public_status(key)

    @route("GET", "/api/ai", "admin")
    def ai_get(ctx): return panel.ai_settings(ctx.user)

    @route("PUT", "/api/ai", "admin")
    def ai_put(ctx): return panel.ai_configure(ctx.user, ctx.body or {})

    @route("POST", "/api/ai/test", "admin")
    def ai_test(ctx): return panel.ai_test(ctx.user)

    @route("GET", "/api/actions/preview", "viewer")
    def act_prev(ctx): return panel.action_preview(ctx.user, ctx.query.get("token", ""))

    @route("POST", "/api/actions/execute", "viewer")
    def act_exec(ctx): return panel.action_execute(ctx.user, (ctx.body or {}).get("token", ""))

    @route("GET", "/api/diagram", "viewer")
    def diagram_get(ctx): return panel.diagram()

    @route("PUT", "/api/diagram", "dev")
    def diagram_put(ctx): return panel.diagram_save(ctx.user, ctx.body.get("positions"))

    @route("DELETE", "/api/diagram", "dev")
    def diagram_del(ctx): return panel.diagram_reset(ctx.user)

    @route("GET", "/api/docker", "viewer")
    def docker_list(ctx): return panel.docker_overview()

    @route("POST", "/api/docker/{name}/action", "dev")
    def docker_act(ctx, name): return panel.docker_action(ctx.user, name, str(ctx.body.get("action", "")))

    @route("GET", "/api/docker/{name}/logs", "dev")
    def docker_lg(ctx, name): return panel.docker_logs(ctx.user, name, ctx.query.get("tail", 300))

    @route("GET", "/api/docker/{name}/limits", "viewer")
    def docker_lim(ctx, name): return panel.docker_limits(ctx.user, name)

    @route("PUT", "/api/docker/{name}/limits", "admin")
    def docker_lim_put(ctx, name): return panel.docker_update(ctx.user, name, ctx.body)

    @route("DELETE", "/api/databases/{id}", "admin")
    def dbs_del(ctx, id):
        panel.delete_database(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}

    # ---- DevSecOps: política, exceções, registries, perfis seccomp, atestados, auditoria
    @route("GET", "/api/secops/overview", "viewer")
    def sec_overview(ctx): return panel.devsecops_overview(ctx.user)

    @route("GET", "/api/secops/policy", "viewer")
    def sec_policy(ctx): return panel.sec_policy_view()

    @route("PUT", "/api/secops/policy", "admin")
    def sec_policy_put(ctx): return panel.set_sec_policy_global(ctx.user, ctx.body)

    @route("GET", "/api/apps/{id}/security-policy", "viewer")
    def sec_policy_app(ctx, id): return panel.sec_policy_view(int(id))

    @route("PUT", "/api/apps/{id}/security-policy", "admin")
    def sec_policy_app_put(ctx, id): return panel.set_sec_policy_app(ctx.user, int(id), ctx.body)

    @route("GET", "/api/secops/waivers", "viewer")
    def sec_waivers(ctx): return panel.waivers_list(ctx.user, ctx.query.get("app_id") or None, ctx.query.get("all") == "1")

    @route("POST", "/api/secops/waivers", "admin")
    def sec_waiver_add(ctx): return panel.waiver_add(ctx.user, ctx.body)

    @route("DELETE", "/api/secops/waivers/{id}", "admin")
    def sec_waiver_del(ctx, id):
        panel.waiver_revoke(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/secops/registries", "admin")
    def sec_regs(ctx): return panel.registries_list(ctx.user)

    @route("POST", "/api/secops/registries", "admin")
    def sec_reg_add(ctx): return panel.registry_add(ctx.user, ctx.body)

    @route("POST", "/api/secops/registries/{id}/test", "admin")
    def sec_reg_test(ctx, id): return panel.registry_test(ctx.user, int(id))

    @route("DELETE", "/api/secops/registries/{id}", "admin")
    def sec_reg_del(ctx, id):
        panel.registry_delete(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/secops/seccomp", "admin")
    def sec_seccomp(ctx): return panel.seccomp_list(ctx.user)

    @route("PUT", "/api/secops/seccomp/{name}", "admin")
    def sec_seccomp_put(ctx, name): return panel.seccomp_put(ctx.user, name, ctx.body.get("content", ""))

    @route("DELETE", "/api/secops/seccomp/{name}", "admin")
    def sec_seccomp_del(ctx, name):
        panel.seccomp_delete(ctx.user, name)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/artifacts", "viewer")
    def sec_artifacts(ctx, id): return panel.artifacts_list(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/artifacts/verify", "dev")
    def sec_artifact_verify(ctx, id): return panel.artifact_verify_now(ctx.user, int(id))

    @route("GET", "/api/deployments/{id}/sbom", "viewer")
    def sec_sbom(ctx, id): return panel.sbom_get(ctx.user, int(id))

    @route("GET", "/api/secops/host", "admin")
    def sec_host(ctx): return panel.host_posture()

    @route("GET", "/api/secops/runtime", "admin")
    def sec_runtime(ctx): return panel.runtime_audit(apply_response=False)

    @route("POST", "/api/secops/rotate-master-key", "admin")
    def sec_rotate(ctx): return panel.rotate_master_key(ctx.user)

    # ---- armazenamento e catálogo
    @route("GET", "/api/storage", "viewer")
    def storage_list(ctx): return panel.storage_locations()

    @route("GET", "/api/storage/discover", "admin")
    def storage_disc(ctx): return panel.storage_discover(ctx.user)

    @route("POST", "/api/storage", "admin")
    def storage_add(ctx): return {"id": panel.storage_add(ctx.user, ctx.body)}

    @route("DELETE", "/api/storage/{id}", "admin")
    def storage_del(ctx, id):
        panel.storage_remove(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/catalog", "viewer")
    def cat_list(ctx): return panel.catalog_search(ctx.query.get("q", ""), ctx.query.get("category", ""), ctx.query.get("db") == "1")

    @route("GET", "/api/catalog/settings", "admin")
    def cat_settings(ctx): return panel.catalog_settings(ctx.user)

    @route("PUT", "/api/catalog/settings", "admin")
    def cat_settings_put(ctx): return panel.catalog_settings(ctx.user, ctx.body)

    @route("GET", "/api/catalog/sources", "admin")
    def cat_sources(ctx): return panel.catalog_sources(ctx.user)

    @route("POST", "/api/catalog/sources", "admin")
    def cat_source_add(ctx): return {"id": panel.catalog_source_add(ctx.user, ctx.body)}

    @route("DELETE", "/api/catalog/sources/{id}", "admin")
    def cat_source_del(ctx, id):
        panel.catalog_source_remove(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/catalog/sources/{id}/refresh", "admin")
    def cat_source_refresh(ctx, id): return panel.catalog_refresh(ctx.user, int(id))

    @route("GET", "/api/catalog/items/{id}", "viewer")
    def cat_item(ctx, id): return panel.catalog_item(int(id))

    @route("POST", "/api/catalog/items/{id}/install", "admin")
    def cat_install(ctx, id): return panel.catalog_install(ctx.user, int(id), ctx.body)

    @route("GET", "/api/services", "viewer")
    def svc_list(ctx): return panel.services_list()

    @route("POST", "/api/services/{id}/action", "admin")
    def svc_action(ctx, id): return panel.service_action(ctx.user, int(id), str(ctx.body.get("action", "")))

    @route("GET", "/api/services/{id}/logs", "admin")
    def svc_logs(ctx, id): return panel.service_logs(ctx.user, int(id))

    @route("POST", "/api/services/{id}/reveal", "admin")
    def svc_reveal(ctx, id): return panel.service_reveal(ctx.user, int(id))

    @route("DELETE", "/api/services/{id}", "admin")
    def svc_del(ctx, id):
        panel.service_remove(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}

    @route("GET", "/api/security", "viewer")
    def sec(ctx): return panel.security_overview()

    @route("GET", "/api/audit", "admin")
    def audit(ctx): return panel.audit_log()

    @route("GET", "/api/users", "admin")
    def users(ctx): return panel.db.q("SELECT username,role,disabled,created_at,totp_enabled,email,email_verified,(google_sub<>'') AS google FROM users ORDER BY username")

    @route("POST", "/api/users", "admin")
    def users_create(ctx):
        panel.create_user(ctx.user, str(ctx.body.get("username", "")), str(ctx.body.get("password", "")), str(ctx.body.get("role", "viewer")), str(ctx.body.get("email", "")))
        return {"ok": True}

    @route("PATCH", "/api/users/{name}", "admin")
    def users_patch(ctx, name):
        b = ctx.body
        panel.set_user(ctx.user, name, b.get("role"), b.get("disabled"), b.get("password"), b.get("email"))
        return {"ok": True}

    @route("POST", "/api/me/password", "viewer")
    def my_pw(ctx):
        panel.change_own_password(ctx.user, str(ctx.body.get("old", "")), str(ctx.body.get("new", "")))
        return {"ok": True}

    @route("POST", "/api/tokens", "dev")
    def tokens(ctx): return {"token": panel.create_api_token(ctx.user, str(ctx.body.get("label", "api")))}

    @route("GET", "/api/settings", "viewer")
    def settings_get(ctx):
        d = {k: panel.db.setting(k) for k in ("grafana_url", "prometheus_url", "alertmanager_url", "github_org")}
        d["engine"] = dict(zip(("ok", "version"), panel.engine.available()))
        return d

    @route("PUT", "/api/settings", "admin")
    def settings_put(ctx):
        for k in ("grafana_url", "prometheus_url", "alertmanager_url", "github_org"):
            if k in ctx.body:
                v = str(ctx.body[k]).strip()
                if v and not re.match(r"^https?://", v):
                    raise PanelError(f"{k}: use http:// ou https://")
                panel.db.set_setting(k, v)
        panel.db.audit(ctx.user["username"], "config.alterada", "", ",".join(ctx.body))
        return {"ok": True}

    @route("GET", "/healthz")
    def healthz(ctx): return {"ok": True}

    @route("GET", "/readyz")
    def readyz(ctx):
        r = panel.ready()
        if not r["ready"]:
            raise PanelError("não está pronto", 503, r)
        return r

    @route("GET", "/metrics")
    def prom(ctx):
        tok = ctx.headers.get("Authorization", "")[7:]
        import hmac
        if not tok or not (hmac.compare_digest(tok, panel.metrics_token()) or panel.auth(tok)):
            raise PanelError("não autenticado (use o token de métricas)", 401)
        return (panel.prometheus_text(), "text/plain; version=0.0.4")

    # ---- monitoramento, alertas
    @route("GET", "/api/monitoring", "viewer")
    def mon(ctx): return panel.monitoring_overview(min(float(ctx.query.get("hours", 6)), 72))

    @route("GET", "/api/alerts", "viewer")
    def alerts_get(ctx): return panel.alerts()

    @route("PUT", "/api/alerts/thresholds", "admin")
    def alerts_put(ctx):
        panel.set_thresholds(ctx.user, ctx.body or {})
        return {"ok": True}

    @route("POST", "/api/alertmanager/webhook")
    def am_hook(ctx):
        import hmac
        tok = ctx.headers.get("Authorization", "")[7:]
        if not tok or not hmac.compare_digest(tok, panel.metrics_token()):
            raise PanelError("token de métricas inválido", 401)
        return panel.alertmanager_webhook(ctx.body)

    # ---- verificações (portas, aplicações, segurança)
    @route("GET", "/api/checks", "viewer")
    def checks_get(ctx): return panel.checks_overview() if ctx.query.get("cached") else panel.run_checks()

    @route("POST", "/api/checks/run", "dev")
    def checks_run(ctx): return panel.run_checks()

    @route("POST", "/api/checks/rescan", "dev")
    def checks_rescan(ctx): return panel.rescan_start(ctx.user)

    @route("PUT", "/api/checks/allowed-ports", "admin")
    def checks_ports(ctx):
        panel.set_allowed_ports(ctx.user, ctx.body.get("ports", ""))
        return {"ok": True}

    # ---- GitHub
    @route("GET", "/api/github", "viewer")
    def gh_get(ctx): return panel.github_overview(bool(ctx.query.get("refresh")))

    @route("PUT", "/api/github", "admin")
    def gh_put(ctx): return panel.github_configure(ctx.user, ctx.body)

    @route("POST", "/api/github/test", "admin")
    def gh_test(ctx): return panel.github_test(ctx.user, ctx.body)

    # ---- Central de notificações (caixa de entrada do painel) e diagnóstico de rede
    @route("GET", "/api/inbox", "viewer")
    def inbox_list(ctx): return panel.inbox_list(ctx.user, ctx.query.get("filter", "all"), ctx.query.get("app") or None, ctx.query.get("q", ""), ctx.query.get("before") or None, ctx.query.get("limit", 40))

    @route("GET", "/api/inbox/count", "viewer")
    def inbox_count(ctx): return panel.inbox_count(ctx.user)

    @route("POST", "/api/inbox/read", "viewer")
    def inbox_read(ctx): return panel.inbox_mark(ctx.user, ctx.body)

    @route("DELETE", "/api/inbox", "admin")
    def inbox_clear(ctx): return panel.inbox_clear(ctx.user)

    @route("POST", "/api/apps/{id}/net-check", "dev")
    def app_net_check(ctx, id): return panel.net_check(ctx.user, int(id))

    # ---- Ansible
    @route("GET", "/api/ansible", "viewer")
    def ans_get(ctx): return panel.ansible_overview()

    @route("POST", "/api/ansible/runs", "dev")
    def ans_post(ctx): return panel.ansible_report(ctx.user, ctx.body)

    # ---- Ansible: configuração gráfica (catálogo, inventário, segredos, execução, versões)
    @route("GET", "/api/ansible/config", "viewer")
    def anc_get(ctx): return panel.ansible_config(ctx.user)

    @route("PUT", "/api/ansible/config", "admin")
    def anc_put(ctx): return panel.ansible_save_config(ctx.user, ctx.body)

    @route("POST", "/api/ansible/config/validate", "viewer")
    def anc_validate(ctx): return panel.ansible_validate(ctx.user, ctx.body)

    @route("POST", "/api/ansible/config/preset", "admin")
    def anc_preset(ctx): return panel.ansible_apply_preset(ctx.user, ctx.body)

    @route("GET", "/api/ansible/preview", "viewer")
    def anc_preview(ctx): return panel.ansible_preview(ctx.user)

    @route("GET", "/api/ansible/versions", "viewer")
    def anc_versions(ctx): return panel.ansible_versions(ctx.user)

    @route("POST", "/api/ansible/versions/{id}/restore", "admin")
    def anc_restore(ctx, id): return panel.ansible_restore_version(ctx.user, int(id))

    @route("POST", "/api/ansible/import-servers", "admin")
    def anc_import(ctx): return panel.ansible_import_servers(ctx.user)

    @route("PUT", "/api/ansible/secrets", "admin")
    def anc_secrets(ctx): return panel.ansible_set_secrets(ctx.user, ctx.body)

    @route("POST", "/api/ansible/secrets/generate", "admin")
    def anc_gen(ctx): return panel.ansible_generate_secret(ctx.user, ctx.body)

    @route("GET", "/api/ansible/secrets/{key}", "admin")
    def anc_reveal(ctx, key): return panel.ansible_reveal_secret(ctx.user, key)

    @route("POST", "/api/ansible/start", "dev")
    def anc_start(ctx): return panel.ansible_start(ctx.user, ctx.body)

    @route("GET", "/api/ansible/jobs", "viewer")
    def anc_jobs(ctx): return panel.ansible_jobs(ctx.user)

    @route("GET", "/api/ansible/jobs/{id}", "viewer")
    def anc_job(ctx, id): return panel.ansible_jobs(ctx.user, int(id), int(ctx.query.get("offset", 0) or 0))

    @route("POST", "/api/ansible/jobs/{id}/cancel", "dev")
    def anc_cancel(ctx, id): return panel.ansible_cancel(ctx.user, int(id))

    # ---- backups
    @route("GET", "/api/backups", "viewer")
    def backups_list(ctx): return {"overview": panel.backup_overview(), "items": panel.backups(ctx.query.get("kind"), int(ctx.query["ref"]) if ctx.query.get("ref") else None, 200)}

    @route("POST", "/api/backups/panel", "admin")
    def backups_panel(ctx): return panel.backup_panel_now(ctx.user)

    @route("PUT", "/api/backups/panel/policy", "admin")
    def backups_panel_pol(ctx):
        panel.set_panel_backup_policy(ctx.user, ctx.body.get("every_h"), ctx.body.get("keep"))
        return {"ok": True}

    @route("PUT", "/api/databases/{id}/backup-policy", "dev")
    def db_policy(ctx, id):
        panel.set_backup_policy(ctx.user, int(id), ctx.body.get("every_h"), ctx.body.get("keep"))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/backup-volumes", "dev")
    def app_vol_backup(ctx, id): return {"items": panel.backup_volumes(ctx.user, int(id))}

    @route("GET", "/api/backups/{id}/download", "admin")
    def backup_dl(ctx, id):
        path, r = panel.backup_file(ctx.user, int(id))
        return (path.read_bytes(), "application/octet-stream")

    @route("POST", "/api/backups/{id}/restore", "admin")
    def backup_restore(ctx, id): return panel.restore_backup(ctx.user, int(id), str((ctx.body or {}).get("confirm", "")))

    @route("DELETE", "/api/backups/{id}", "admin")
    def backup_del(ctx, id):
        panel.delete_backup(ctx.user, int(id))
        return {"ok": True}

    # ---- configuração das aplicações
    @route("GET", "/api/templates", "viewer")
    def templates(ctx): return panel.templates()

    @route("GET", "/api/env-groups", "viewer")
    def groups(ctx): return panel.env_groups(ctx.user, reveal=ctx.query.get("reveal") == "1")

    @route("POST", "/api/env-groups", "dev")
    def groups_create(ctx): return {"id": panel.create_env_group(ctx.user, str(ctx.body.get("name", "")), str(ctx.body.get("description", "")))}

    @route("PUT", "/api/env-groups/{id}", "dev")
    def groups_put(ctx, id):
        panel.set_group_vars(ctx.user, int(id), ctx.body.get("vars", []), ctx.body.get("delete", []))
        return {"ok": True}

    @route("DELETE", "/api/env-groups/{id}", "admin")
    def groups_del(ctx, id):
        panel.delete_env_group(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/env-groups/{gid}", "dev")
    def app_group_add(ctx, id, gid):
        panel.attach_env_group(ctx.user, int(id), int(gid), True)
        return {"ok": True}

    @route("DELETE", "/api/apps/{id}/env-groups/{gid}", "dev")
    def app_group_del(ctx, id, gid):
        panel.attach_env_group(ctx.user, int(id), int(gid), False)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/env-sources", "viewer")
    def env_src(ctx, id): return panel.env_sources(int(id))

    @route("PUT", "/api/apps/{id}/volumes", "dev")
    def vols_put(ctx, id):
        panel.set_volumes(ctx.user, int(id), ctx.body.get("volumes", []))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/export", "dev")
    def app_export(ctx, id): return panel.export_app(ctx.user, int(id))

    @route("POST", "/api/apps/import", "dev")
    def app_import(ctx): return panel.import_app(ctx.user, ctx.body.get("data"), ctx.body.get("repo_url"), ctx.body.get("name"))

    @route("GET", "/api/export", "admin")
    def export_all(ctx): return panel.export_all(ctx.user)

    @route("GET", "/api/brand")
    def brand_get(ctx): return panel.brand()

    @route("PUT", "/api/brand", "admin")
    def brand_put(ctx): return panel.brand_set(ctx.user, ctx.body)

    @route("PUT", "/api/brand/logo", "admin")
    def brand_logo_put(ctx): return panel.brand_logo_set(ctx.user, ctx.body.get("data", ""), str(ctx.body.get("filename", "")))

    @route("DELETE", "/api/brand/logo", "admin")
    def brand_logo_del(ctx): return panel.brand_logo_clear(ctx.user)

    @route("POST", "/api/brand/reset", "admin")
    def brand_reset(ctx): return panel.brand_reset(ctx.user)

    @route("POST", "/api/clusters", "admin")
    def cluster_add(ctx): return {"id": panel.add_cluster(ctx.user, ctx.body)}

    # ---- Docker Hub: login, espelho e reaproveitamento das imagens base (limite de downloads)
    @route("GET", "/api/dockerhub", "admin")
    def dh_get(ctx): return panel.dockerhub_info(ctx.user)

    @route("PUT", "/api/dockerhub", "admin")
    def dh_put(ctx): return panel.dockerhub_set(ctx.user, ctx.body)

    @route("DELETE", "/api/dockerhub/login", "admin")
    def dh_logout(ctx): return panel.dockerhub_logout(ctx.user)

    @route("POST", "/api/dockerhub/test", "admin")
    def dh_test(ctx): return panel.dockerhub_test(ctx.user)

    # ---- terminal web
    @route("GET", "/api/terminal", "admin")
    def term_sessions(ctx): return panel.terminal_sessions(ctx.user)

    @route("PUT", "/api/terminal", "admin")
    def term_policy(ctx): return panel.terminal_policy_set(ctx.user, ctx.body)

    @route("POST", "/api/terminal/sessions/{sid}/kill", "admin")
    def term_kill(ctx, sid): return panel.terminal_kill(ctx.user, sid)

    @route("GET", "/api/terminal/sessions/{sid}/text", "admin")
    def term_text(ctx, sid): return panel.terminal_recording(ctx.user, sid)

    @route("GET", "/api/terminal/sessions/{sid}/cast", "admin")
    def term_cast(ctx, sid):
        data, name = panel.terminal_cast_file(ctx.user, sid)
        return data, "application/x-asciicast"

    @route("GET", "/api/apps/{id}/terminal", "viewer")
    def term_info(ctx, id): return panel.terminal_info(ctx.user, int(id))

    @route("PUT", "/api/apps/{id}/terminal", "admin")
    def term_app(ctx, id): return panel.terminal_app_set(ctx.user, int(id), bool(ctx.body.get("enabled")))

    @route("POST", "/api/apps/{id}/terminal/ticket", "admin")
    def term_ticket(ctx, id): return panel.terminal_ticket(ctx.user, int(id), ctx.body, ctx.ip)

    # ---- migração para a AWS (simulada)
    @route("GET", "/api/migration", "admin")
    def mig_overview(ctx): return {"settings": panel.migration_settings(), "runs": panel.migration_runs(ctx.user)}

    @route("PUT", "/api/migration/settings", "admin")
    def mig_settings(ctx): return panel.migration_settings_set(ctx.user, ctx.body)

    @route("POST", "/api/migration/probe", "admin")
    def mig_probe(ctx): return panel.migration_probe(ctx.user)

    @route("GET", "/api/migration/inventory", "admin")
    def mig_inv(ctx): return panel.migration_inventory(ctx.user)

    @route("GET", "/api/migration/estimate", "admin")
    def mig_estimate(ctx): return panel.migration_estimate(ctx.user)

    @route("POST", "/api/migration/plans", "admin")
    def mig_plan(ctx): return panel.migration_plan(ctx.user, ctx.body)

    @route("GET", "/api/migration/runs/{id}", "admin")
    def mig_view(ctx, id): return panel.migration_view(int(id))

    @route("POST", "/api/migration/runs/{id}/execute", "admin")
    def mig_exec(ctx, id): return panel.migration_execute(ctx.user, int(id), bool(ctx.body.get("dry_run")))

    @route("POST", "/api/migration/runs/{id}/verify", "admin")
    def mig_verify(ctx, id): return panel.migration_verify(ctx.user, int(id))

    @route("POST", "/api/migration/runs/{id}/rollback", "admin")
    def mig_rollback(ctx, id): return panel.migration_rollback(ctx.user, int(id))

    @route("DELETE", "/api/migration/runs/{id}", "admin")
    def mig_del(ctx, id): return panel.migration_delete(ctx.user, int(id))

    @route("GET", "/api/migration/runs/{id}/report", "admin")
    def mig_report(ctx, id): return panel.migration_report(ctx.user, int(id)), "text/markdown"

    @route("POST", "/api/webhooks/github/{id}")
    def gh(ctx, id): return panel.webhook(int(id), ctx.headers, ctx.raw)

    @route("POST", "/api/webhooks/gitlab/{id}")
    def gl(ctx, id): return panel.webhook(int(id), ctx.headers, ctx.raw, provider="gitlab")

    # ------------------------------------------------------------------ handler
    class Ctx:  # contexto da requisição
        pass

    class H(BaseHTTPRequestHandler):
        server_version = "TerabitsPanel"
        sys_version = ""

        def log_message(self, *a):
            pass

        def send_response(self, code, message=None):
            self._status = code
            super().send_response(code, message)

        def end_headers(self):
            if getattr(self, "_secure", False):
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            super().end_headers()

        def _send(self, code, payload, ctype="application/json"):
            if isinstance(payload, tuple):
                payload, ctype = payload
            data = payload.encode() if isinstance(payload, str) else (payload if isinstance(payload, bytes) else json.dumps(payload, default=str).encode())
            gz = None
            if len(data) > 1200 and "gzip" in self.headers.get("Accept-Encoding", "") and (ctype.startswith("text/") or ctype in COMPRESSIBLE):
                gz = _gzip(data, cache=bool(getattr(self, "_cache_hdrs", None)))
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype == "application/json" else ""))
            if gz is not None:
                data = gz
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            for k, v in (getattr(self, "_cache_hdrs", None) or {}).items():
                self.send_header(k, v)
            self._cache_hdrs = None
            for ck in (getattr(self, "_set_cookies", None) or []):
                self.send_header("Set-Cookie", ck)
            self._set_cookies = []
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src http: https:; connect-src 'self'")
            if self.path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, where):
            self.send_response(302)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def _cookie(self, value, clear=False):
            """Cookie de sessão do navegador: HttpOnly (JavaScript não lê), SameSite=Strict, Secure quando o acesso é por HTTPS; sem Max-Age (some ao fechar o navegador)."""
            parts = [f"{security.SESSION_COOKIE}={'' if clear else value}", "Path=/", "HttpOnly", "SameSite=Strict"]
            if clear:
                parts.append("Max-Age=0")
            if self._secure:
                parts.append("Secure")
            return "; ".join(parts)

        def _token(self, method):
            """Token da requisição: cabeçalho Authorization (API/CLI) ou, no navegador, o cookie HttpOnly. Pelo cookie, pedidos que alteram algo exigem o
            cabeçalho anti-CSRF e origem igual à do painel. Devolve (token, erro | None)."""
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:], None
            tok = security.cookie_value(self.headers.get("Cookie", ""))
            if not tok:
                return "", None
            if method not in ("GET", "HEAD", "OPTIONS"):
                got = self.headers.get("X-TB-CSRF", "")
                site = self.headers.get("Sec-Fetch-Site", "")
                origin = self.headers.get("Origin", "")
                same = (not origin or origin.split("://", 1)[-1].rstrip("/") == self.headers.get("Host", "")) and site in ("", "same-origin", "none")
                if not got or not hmac.compare_digest(got, security.csrf_for(tok)) or not same:
                    return "", "pedido bloqueado pela proteção contra CSRF; recarregue a página"
            return tok, None

        def _session_reply(self, res):
            """Navegador do painel (cabeçalho X-TB-Client: web): o token vai num cookie HttpOnly e o corpo traz só o token anti-CSRF. API/CLI continuam recebendo o token."""
            if self.headers.get("X-TB-Client") == "web" and isinstance(res, dict) and res.get("token") and isinstance(res.get("user"), dict):
                tok = res["token"]
                self._set_cookies = [self._cookie(tok)]
                return {"user": res["user"], "csrf": security.csrf_for(tok)}
            return res

        def _handle(self, method):
            t0 = time.time()
            self._status, self._uid = 0, "-"
            peer = self.client_address[0]
            self._ip = security.real_ip(peer, self.headers.get("X-Forwarded-For", ""), nets)
            trusted = any(_in(peer, n) for n in nets)
            self._secure = bool(getattr(self.server, "is_tls", False) or (trusted and self.headers.get("X-Forwarded-Proto", "").lower() == "https"))
            try:
                self._handle_inner(method)
            finally:
                try:
                    access.info("%s %s %s %s %s %dms", self._ip, self._uid, method, self.path.partition("?")[0], self._status, (time.time() - t0) * 1000)
                except Exception:  # noqa: BLE001
                    pass

        def _handle_inner(self, method):
            path, _, qs = self.path.partition("?")
            if method == "GET" and path == "/ws/terminal":
                return self._terminal_ws(qs)
            if method == "GET" and not path.startswith("/api/") and not path.startswith("/status/") and path not in ("/healthz", "/readyz", "/metrics") and path != "/brand/logo":
                return self._static(path)
            if method == "GET" and path == "/brand/logo":
                return self._logo()
            sess_tok, csrf_err = self._token(method)
            auth_h = ("Bearer " + sess_tok) if sess_tok else ""
            if csrf_err and path.startswith("/api/") and not path.startswith(("/api/webhooks/", "/api/login", "/api/auth/")):
                return self._send(403, {"error": csrf_err})
            if auth_h and path.startswith("/api/") and not path.startswith("/api/webhooks/"):
                panel.touch()          # alguém está usando o painel: sai do modo econômico
            if path.startswith(("/api/", "/status/")) or path == "/brand/logo":
                if path.startswith("/api/webhooks/"):
                    ok = rl_hook.hit(self._ip)
                elif auth_h:
                    ok = rl_auth.hit(security.token_hash(auth_h[7:]))
                else:
                    ok = rl_pub.hit(self._ip)
                if not ok:
                    self.send_response(429)
                    body = b'{"error": "muitas requisi\xc3\xa7\xc3\xb5es; aguarde alguns segundos"}'
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Retry-After", "10")
                    self.end_headers()
                    return self.wfile.write(body)
            ctx = Ctx()
            ctx.ip = self._ip
            ctx.query = dict(p.split("=", 1) for p in qs.split("&") if "=" in p)
            ctx.headers = {k: v for k, v in self.headers.items()}
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "corpo grande demais"})
            ctx.raw = self.rfile.read(n) if n else b""
            ctx.body = {}
            if ctx.raw and not path.startswith("/api/webhooks/"):
                try:
                    ctx.body = json.loads(ctx.raw)
                except ValueError:
                    return self._send(400, {"error": "JSON inválido"})
            try:
                if method == "GET" and path.startswith("/status/"):
                    try:
                        return self._send(200, (panel.public_status_html(path[len("/status/"):].strip("/")), "text/html"))
                    except PanelError:
                        return self._send(404, ("<!doctype html><meta charset=utf-8><title>Não encontrado</title><p style='font-family:system-ui;margin:48px'>Página de status não encontrada.</p>", "text/html"))
                if method == "POST" and path == "/api/login":
                    tok, u = panel.login(str(ctx.body.get("username", "")), str(ctx.body.get("password", "")), self._ip, str(ctx.body.get("code", "")), self.headers.get("User-Agent", ""), ctx.body.get("captcha"))
                    return self._send(200, self._session_reply({"token": tok, "user": u}))
                if method == "POST" and path == "/api/logout":
                    if csrf_err:
                        return self._send(403, {"error": csrf_err})
                    panel.logout(sess_tok)
                    self._set_cookies = [self._cookie("", clear=True)]
                    return self._send(200, {"ok": True})
                for m, rx, role, fn in routes:
                    mt = rx.match(path)
                    if m != method or not mt:
                        continue
                    ctx.user = None
                    if role:
                        ctx.user = panel.auth(sess_tok)
                        if not ctx.user:
                            return self._send(401, {"error": "não autenticado"})
                        self._uid = ctx.user["username"]
                        if ctx.user.get("must_2fa") and not path.startswith(("/api/me", "/api/brand")):
                            return self._send(403, {"error": "a política exige verificação em duas etapas: ative em Configurações → Minha conta", "must_2fa": True})
                        panel.require(ctx.user, role)
                    res = fn(ctx, **mt.groupdict()) if mt.groupdict() else fn(ctx)
                    if isinstance(res, Redirect):
                        return self._redirect(str(res))
                    return self._send(200, self._session_reply(res) if path in SESSION_PATHS else res)
                return self._send(404, {"error": "rota não encontrada"})
            except PanelError as e:
                return self._send(e.status, {"error": str(e), **e.extra})
            except (ValueError, KeyError, TypeError) as e:
                return self._send(400, {"error": f"requisição inválida: {e}"})
            except Exception as e:  # noqa: BLE001
                ref = uuid.uuid4().hex[:8]
                errlog.error("ref=%s %s %s usuario=%s", ref, method, path, self._uid, exc_info=True)
                return self._send(500, {"error": f"erro interno (ref {ref}); detalhes em data/logs/panel.log"})

        def _terminal_ws(self, qs):
            """Upgrade para WebSocket; a autenticação é o ticket de uso único (navegadores não enviam cabeçalhos no WebSocket)."""
            def refuse(code, msg):
                return self._send(code, {"error": msg})
            if not rl_pub.hit(self._ip):
                return refuse(429, "muitas requisições")
            key = self.headers.get("Sec-WebSocket-Key", "")
            if "websocket" not in self.headers.get("Upgrade", "").lower() or not key or self.headers.get("Sec-WebSocket-Version") != "13":
                return refuse(400, "requisição WebSocket inválida")
            origin = self.headers.get("Origin", "")
            if origin and origin.split("://", 1)[-1].rstrip("/") != self.headers.get("Host", ""):
                return refuse(403, "origem não permitida")
            ticket = dict(p.split("=", 1) for p in qs.split("&") if "=" in p).get("ticket", "")
            try:
                sess = panel.terminal_session(ticket, self._ip)
            except PanelError as e:
                return refuse(e.status, str(e))
            self._uid = sess.user
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", websocket.accept_key(key))
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            ws = websocket.WebSocket(self.rfile, self.wfile)

            def abort():
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            try:
                panel.terminal_run(sess, ws, abort)
            except Exception:  # noqa: BLE001
                errlog.error("terminal sessão=%s", sess.id, exc_info=True)

        def _logo(self):
            r = panel.brand_logo_file()
            if not r:
                return self._send(404, {"error": "sem logo"})
            data, ct = r
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
            self.end_headers()
            self.wfile.write(data)

        def _static(self, path):
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / rel).resolve()
            if not str(f).startswith(str(STATIC.resolve())) or not f.is_file():
                f = STATIC / "index.html"
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            body = f.read_bytes()
            if f.name == "index.html":
                body = body.decode().replace("<!--BRAND-->", panel.brand_head()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", panel.csp())
                self.end_headers()
                return self.wfile.write(body)
            etag = '"' + hashlib.sha1(body, usedforsecurity=False).hexdigest()[:16] + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=60, must-revalidate")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self._cache_hdrs = {"ETag": etag, "Cache-Control": "public, max-age=60, must-revalidate"}
            self._send(200, body, ctype)

        def do_GET(self): self._handle("GET")
        def do_POST(self): self._handle("POST")
        def do_PUT(self): self._handle("PUT")
        def do_PATCH(self): self._handle("PATCH")
        def do_DELETE(self): self._handle("DELETE")

    return H


def make_metrics_handler(panel: Panel):
    """Listener separado que só serve /metrics e /healthz (para o Prometheus em container alcançar o painel sem expor a interface)."""
    import hmac

    class M(BaseHTTPRequestHandler):
        server_version = "TerabitsMetrics"
        sys_version = ""

        def log_message(self, *a):
            pass

        def _out(self, code, body, ctype="text/plain"):
            data = body.encode()
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            if self.path == "/healthz":
                return self._out(200, "ok")
            if self.path.split("?")[0] != "/metrics":
                return self._out(404, "not found")
            tok = self.headers.get("Authorization", "")[7:]
            if not tok or not hmac.compare_digest(tok, panel.metrics_token()):
                return self._out(401, "token de métricas inválido")
            self._out(200, panel.prometheus_text(), "text/plain; version=0.0.4")

        def do_POST(self):
            if self.path.split("?")[0] != "/alertmanager/webhook":
                return self._out(404, "not found")
            tok = self.headers.get("Authorization", "")[7:]
            if not tok or not hmac.compare_digest(tok, panel.metrics_token()):
                return self._out(401, "token de métricas inválido")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._out(413, "corpo grande demais")
            try:
                res = panel.alertmanager_webhook(json.loads(self.rfile.read(n) or b"{}"))
            except PanelError as e:
                return self._out(e.status, str(e))
            except ValueError:
                return self._out(400, "JSON inválido")
            self._out(200, json.dumps(res), "application/json")
    return M


def serve_metrics(panel: Panel):
    if not (panel.cfg.metrics_bind and panel.cfg.metrics_port):
        return None
    srv = ThreadingHTTPServer((panel.cfg.metrics_bind, panel.cfg.metrics_port), make_metrics_handler(panel))
    srv.daemon_threads = True
    return srv


def _in(ip, net):
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in net
    except ValueError:
        return False


SESSION_PATHS = {"/api/login/mfa", "/api/login/otp", "/api/auth/google/finish"}


def serve(panel: Panel, bind=None, port=None):
    srv = ThreadingHTTPServer((bind or panel.cfg.bind, port if port is not None else panel.cfg.port), make_handler(panel))
    srv.daemon_threads = True
    srv.is_tls = False
    if panel.cfg.tls_cert and panel.cfg.tls_key:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(panel.cfg.tls_cert, panel.cfg.tls_key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        srv.is_tls = True
    return srv
