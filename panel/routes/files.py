"""Arquivos das pastas guardadas."""
from . import Attachment


def register(route, panel) -> None:
    @route("GET", "/api/files/{kind}/{id}", "admin")
    def files_roots(ctx, kind, id): return panel.machines.files_roots(ctx.user, kind, int(id))

    @route("GET", "/api/files/{kind}/{id}/list", "admin")
    def files_list(ctx, kind, id): return panel.machines.files_list(ctx.user, kind, int(id), ctx.query.get("root", ""), ctx.query.get("path", ""))

    @route("GET", "/api/files/{kind}/{id}/text", "admin")
    def files_text(ctx, kind, id): return panel.machines.files_text(ctx.user, kind, int(id), ctx.query.get("root", ""), ctx.query.get("path", ""))

    @route("GET", "/api/files/{kind}/{id}/download", "admin")
    def files_download(ctx, kind, id): return Attachment(panel.machines.files_download(ctx.user, kind, int(id), ctx.query.get("root", ""), ctx.query.get("path", "")))

    @route("POST", "/api/files/{kind}/{id}/upload", "admin", upload=True)
    def files_upload(ctx, kind, id):
        q = ctx.query
        return panel.machines.files_upload(ctx.user, kind, int(id), q.get("root", ""), q.get("path", ""), q.get("name", ""), ctx.file, q.get("replace") == "1")
