"""GitHub, GitLab, webhooks, histórico de commits e CI."""
from typing import Any

from . import Redirect


def register(route, panel) -> None:
    @route("GET", "/api/apps/{id}/history", "viewer", client="app")
    def commits_list(ctx, id):
        q = ctx.query
        return panel.deploys.history_list(int(id), ctx.user, q=q.get("q", ""), author=q.get("author", ""), deployment=q.get("deployment") or None,
                                  limit=q.get("limit", 50), offset=q.get("offset", 0), since=q.get("since") or None, until=q.get("until") or None)

    @route("GET", "/api/apps/{id}/history/{sha}", "viewer", client="app")
    def commits_one(ctx, id, sha) -> dict[str, Any]: return panel.deploys.history_commit(int(id), sha, ctx.user, diff=bool(ctx.query.get("diff")))

    @route("POST", "/api/apps/{id}/history-sync", "dev", client="app")
    def commits_sync(ctx, id) -> dict[str, Any]: return panel.deploys.history_sync(ctx.user, int(id), ctx.body.get("limit"))

    @route("GET", "/api/apps/{id}/commits", "viewer", client="app")
    def commits(ctx, id): return panel.system.commits(int(id))

    @route("GET", "/api/apps/{id}/webhook", "dev")
    def app_hook(ctx, id) -> dict[str, Any]: return panel.git.webhook_status(int(id))

    @route("POST", "/api/apps/{id}/webhook", "admin")
    def app_hook_make(ctx, id) -> dict[str, Any]: return panel.git.webhook_install(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/webhook/remove", "admin")
    def app_hook_del(ctx, id) -> dict[str, Any]: return panel.git.webhook_remove(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/ci", "viewer", client="app")
    def app_ci(ctx, id) -> dict[str, Any]: return panel.git.ci_runs(int(id), str(ctx.query.get("sha", "")))

    @route("GET", "/api/apps/{id}/ci/{run}", "viewer", client="app")
    def app_ci_run(ctx, id, run): return panel.git.ci_run(int(id), run)

    @route("GET", "/api/apps/{id}/ci-log/{job}", "viewer", client="app")
    def app_ci_log(ctx, id, job) -> dict[str, Any]: return panel.git.ci_job_log(int(id), job)

    @route("GET", "/api/github", "viewer")
    def gh_get(ctx) -> dict[str, Any]:
        d = panel.git.github_overview(bool(ctx.query.get("refresh")))
        if ctx.user["role"] != "admin":     # o histórico de testes e os últimos caracteres do token são só de quem administra
            for part in (d["settings"], d["settings"]["gitlab"]):
                part.pop("credential", None)
                part["token_hint"] = ""
        return d

    @route("PUT", "/api/github", "admin")
    def gh_put(ctx) -> dict[str, Any]: return panel.git.github_configure(ctx.user, ctx.body)

    @route("GET", "/api/languages", "dev")
    def languages(ctx): return panel.system.languages(ctx.user)

    @route("POST", "/api/languages", "admin")
    def language_add(ctx) -> dict[str, Any]: return panel.system.recipe_save(ctx.user, ctx.body)

    @route("PUT", "/api/languages/{id}", "admin")
    def language_put(ctx, id) -> dict[str, Any]: return panel.system.recipe_save(ctx.user, ctx.body, id)

    @route("DELETE", "/api/languages/{id}", "admin")
    def language_del(ctx, id) -> dict[str, Any]: return panel.system.recipe_remove(ctx.user, id)

    @route("GET", "/api/git/repos", "dev")
    def git_repos(ctx): return panel.git.git_repos(ctx.user)

    @route("PUT", "/api/git/account", "admin")
    def git_account(ctx) -> dict[str, Any]: return panel.git.git_account_share(ctx.user, bool(ctx.body.get("devs")))

    @route("GET", "/api/github/app", "admin")
    def gh_app(ctx) -> dict[str, Any]: return panel.git.github_app_state(ctx.user)

    @route("POST", "/api/github/app", "admin")
    def gh_app_start(ctx) -> dict[str, Any]: return panel.git.github_app_start(ctx.user, ctx.body.get("owner"), ctx.headers.get("origin", ""))

    @route("DELETE", "/api/github/app", "admin")
    def gh_app_del(ctx) -> dict[str, Any]: return panel.git.github_app_remove(ctx.user)

    @route("GET", "/api/github/app/created")
    def gh_app_created(ctx): return Redirect(panel.git.github_app_created(ctx.query.get("code", ""), ctx.query.get("state", "")))

    @route("GET", "/api/github/app/installed")
    def gh_app_installed(ctx): return Redirect("/#/integrations/codigo")        # a tela pergunta ao GitHub quais repositórios foram escolhidos

    @route("POST", "/api/github/test", "admin")
    def gh_test(ctx) -> dict[str, Any]: return panel.git.github_test(ctx.user, ctx.body)

    @route("POST", "/api/webhooks/github/{id}")
    def gh(ctx, id) -> dict[str, Any]: return panel.system.webhook(int(id), ctx.headers, ctx.raw)

    @route("POST", "/api/webhooks/gitlab/{id}")
    def gl(ctx, id) -> dict[str, Any]: return panel.system.webhook(int(id), ctx.headers, ctx.raw, provider="gitlab")
