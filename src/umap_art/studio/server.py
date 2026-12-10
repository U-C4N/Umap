"""Single-owner loopback HTTP adapter over the existing Umap application service."""
from __future__ import annotations

import json
import mimetypes
import secrets
import socket
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import __version__
from ..errors import UmapError
from ..workspace import Workspace
from .imports import csv_places, demo_project, import_project
from .storage import UPLOAD_LIMITS, MiB, StudioStore

_COOKIE = "umap_studio"
_LABELS = {"poster": ("Şehir posteri", "City poster"),
           "guide": ("Semt rehberi", "Neighborhood guide"),
           "atlas": ("Mimari atlas", "Architectural atlas"),
           "pocket": ("Cep rehberi", "Pocket guide"),
           "field-cards": ("Aynı Kadraj", "Repeat photography")}


def _status(code: str) -> int:
    if code in {"REVISION_CONFLICT", "REQUEST_ID_CONFLICT", "DRAFT_CONFLICT", "WORKSPACE_BUSY"}:
        return 409
    if code.endswith("NOT_FOUND") or code in {"ARTIFACT_MISSING"}:
        return 404
    if code in {"UPLOAD_TOO_LARGE", "PROJECT_TOO_LARGE"}:
        return 413
    return 422


def _error(exc) -> JSONResponse:
    if isinstance(exc, UmapError):
        value, status = exc.to_dict(), _status(exc.code)
    elif isinstance(exc, ValidationError):
        value, status = {"code": "INVALID_SPEC", "message": "Check the indicated recipe fields",
                         "details": {"issues": exc.errors(include_context=False, include_url=False)}}, 422
    else:
        value, status = {"code": "INVALID_INPUT", "message": str(exc), "details": {}}, 422
    return JSONResponse({"error": value}, status_code=status)


class LocalSession:
    """No remote hosts, cross-origin API access, or unauthenticated file reads."""
    def __init__(self, app, token: str):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        host = request.headers.get("host", "")
        try:
            parsed = urlsplit("//" + host)
            valid_host = parsed.hostname == "127.0.0.1" and parsed.username is None
            parsed.port
        except ValueError:
            valid_host = False
        origin = request.headers.get("origin")
        expected = f"{scope.get('scheme', 'http')}://{host}"
        api = scope["path"].startswith("/api/")
        mutation = request.method not in {"GET", "HEAD"}
        header = request.headers.get("x-studio-token", "")
        cookie = request.cookies.get(_COOKIE, "")
        header_ok = secrets.compare_digest(header.encode("utf-8"), self.token.encode("utf-8"))
        cookie_ok = secrets.compare_digest(cookie.encode("utf-8"), self.token.encode("utf-8"))
        # A browser/desktop link may legitimately navigate to the public shell
        # from another site. The shell contains no user data or session secret.
        # Keep the origin/fetch-site boundary on authenticated API operations.
        forbidden = not valid_host
        if api:
            forbidden |= ((origin is not None and origin != expected)
                          or request.headers.get("sec-fetch-site") == "cross-site")
            forbidden |= not (header_ok or cookie_ok)
            if mutation:
                forbidden |= not header_ok or origin != expected
        if forbidden:
            response = JSONResponse({"error": {"code": "STUDIO_FORBIDDEN",
                "message": "Open Studio using the local session URL", "details": {}}}, status_code=403)
            return await response(scope, receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", b"no-store"),
                    (b"content-security-policy", b"default-src 'none'; script-src 'self'; "
                     b"style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
                     b"font-src 'self'; connect-src 'self'; base-uri 'none'; "
                     b"form-action 'self'; frame-ancestors 'none'; object-src 'none'")])
                message["headers"] = headers
            await send(message)
        await self.app(scope, receive, secure_send)


async def _body(request: Request) -> dict:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MiB:
            raise UmapError("UPLOAD_TOO_LARGE", "API requests are limited to one MiB")
    value = json.loads(data) if data else {}
    if not isinstance(value, dict):
        raise UmapError("INVALID_INPUT", "Expected a JSON object")
    return value


def _revision(body: dict) -> int:
    value = body.get("base_revision")
    if type(value) is not int or value < 1:
        raise UmapError("INVALID_INPUT", "Supply the current base_revision")
    return value


def _preview_options(body: dict) -> dict:
    page = body.get("page_id")
    if page is not None and (not isinstance(page, str) or not 1 <= len(page) <= 200):
        raise UmapError("INVALID_INPUT", "Invalid preview page identifier")
    return {"profile": "preview", "page_id": page, "owner": "studio"}


class StudioAPI:
    def __init__(self, workspace: Workspace, store: StudioStore, token: str):
        self.workspace, self.store, self.token = workspace, store, token

    async def session(self, request):
        response = JSONResponse({"token": self.token, "version": __version__})
        response.set_cookie(_COOKIE, self.token, httponly=True, samesite="strict", path="/")
        return response

    async def config(self, request):
        from ..styles import THEMES
        presets = []
        for preset, labels in _LABELS.items():
            page = {"size": "A4", "orientation": "portrait", "layout": preset}
            theme, views = "vintage", ["general"]
            if preset == "atlas":
                page["layout"], theme = "classic", "architectural"
                views = ["figure_ground", "roads", "green", "water"]
            elif preset in {"pocket", "field-cards"}:
                page["size"], theme = "A5", "minimal"
                page["layout"] = "field_cards" if preset == "field-cards" else "pocket"
            elif preset == "guide":
                theme = "blueprint"
            raw = {"schema_version": "1", "area": {"center": [29.025, 40.985],
                    "scale_denominator": 5000}, "page": page, "style": {"theme": theme},
                   "views": views, "title": "Umap", "language": "en", "places": [],
                   "formats": ["png", "svg", "pdf"], "bundle": True}
            # field_cards is intentionally an incomplete wizard draft, never a
            # canonical recipe until its first station/photo/bearing is supplied.
            presets.append({"id": preset, "label_tr": labels[0], "label_en": labels[1], "spec": raw})
        return JSONResponse({"version": __version__, "presets": presets,
            "themes": list(THEMES), "languages": ["tr", "en"],
            "can_shutdown": callable(request.app.state.shutdown_callback),
            "limits": {"places": 12, "photo_bytes": 20*MiB, "photo_pixels": 40_000_000}})

    async def shutdown(self, request):
        callback = request.app.state.shutdown_callback
        if not callable(callback):
            raise UmapError("SERVER_CONTROL_UNAVAILABLE", "This embedded Studio does not own a server process")
        return JSONResponse({"stopped": True}, background=BackgroundTask(callback))

    async def locations(self, request):
        from ..sources.photon import find_locations
        query = request.query_params.get("q", "").strip()
        if not 1 <= len(query) <= 300:
            raise UmapError("INVALID_INPUT", "Enter a location name of 1–300 characters")
        values = await run_in_threadpool(find_locations, query,
            country_code=request.query_params.get("country_code"),
            cache_dir=self.workspace._safe(self.workspace.root / "cache"),
            endpoint=self.workspace._providers["photon_url"])
        candidates = self.workspace.remember_candidates(values)
        for value in candidates:
            value.setdefault("label", value.get("name", query))
        return JSONResponse({"candidates": candidates})

    def _job(self, identity: str) -> dict:
        value = self.workspace.get_job(identity)
        value["preview"] = None
        if value["state"] == "succeeded":
            metadata = next((a for a in value["artifacts"]
                             if Path(a["path"]).name == "preview.json"), None)
            if metadata:
                path = self.workspace._safe(metadata["path"])
                if path.is_file() and path.stat().st_size <= MiB:
                    preview = json.loads(path.read_text(encoding="utf-8"))
                    page = preview.get("page", {})
                    image = next((a for a in value["artifacts"]
                                  if Path(a["path"]).name == page.get("image_name")
                                  and a["mime_type"] == "image/png"), None)
                    if image:
                        page.update(image_artifact_id=image["artifact_id"], map_id=value["map_id"],
                                    revision=value["revision"], job_id=identity)
                        value["preview"] = preview
        return value

    def _map(self, identity: str) -> dict:
        value = self.workspace.inspect_map(identity)
        value["spec"] = self.store.public_spec(value["spec"])
        value["previews"], value["last_preview"] = [], None
        value["last_error"], value["last_job"] = None, None
        if value["jobs"]:
            latest = self.workspace.get_job(value["jobs"][-1]["id"])
            value["last_job"] = {key: latest[key] for key in
                                  ("job_id", "kind", "state", "revision", "progress")}
            if latest["state"] in {"failed", "interrupted"} and latest.get("error"):
                value["last_error"] = {**latest["error"], "job_id": latest["job_id"],
                                       "kind": latest["kind"]}
        seen = set()
        for job in reversed(value["jobs"][-256:]):
            if job["state"] != "succeeded":
                continue
            result = self._job(job["id"])
            preview = result.get("preview")
            if not preview:
                continue
            if value["last_preview"] is None:
                value["last_preview"] = preview
            page_id = preview["page"]["page_id"]
            if job["revision"] == value["revision"] and page_id not in seen:
                value["previews"].append(preview)
                seen.add(page_id)
        return value

    async def regions(self, request):
        return JSONResponse({"regions": await run_in_threadpool(self.workspace.list_regions)})

    async def maps(self, request):
        if request.method == "GET":
            return JSONResponse({"maps": self.workspace.list_maps(), "drafts": self.store.list_drafts()})
        body = await _body(request)
        if "dataset_id" in body and (not body["dataset_id"] or body.get("demo") or body.get("candidate_id")):
            raise UmapError("INVALID_REGION", "Select one saved region as the project source")
        if body.get("demo"):
            result = await run_in_threadpool(demo_project, self.store, body["demo"], body.get("request_id"))
        else:
            spec = self.store.resolve_spec(body.get("spec", {}))
            if body.get("candidate_id"):
                area = spec.setdefault("area", {})
                if area.get("center") or area.get("bbox"):
                    raise UmapError("INVALID_LOCATION", "Use a selected candidate or explicit coordinates")
                area.update(center=self.workspace.resolve_candidate(body["candidate_id"])["center"], place=None)
            elif spec.get("area", {}).get("place"):
                raise UmapError("LOCATION_SELECTION_REQUIRED", "Select a location candidate first")
            result = await run_in_threadpool(self.workspace.create_map, spec,
                request_id=body.get("request_id"), render_options=_preview_options(body),
                dataset_id=body.get("dataset_id"))
        return JSONResponse(result, status_code=201)

    async def map_detail(self, request):
        identity = request.path_params["map_id"]
        if request.method == "GET":
            return JSONResponse(await run_in_threadpool(self._map, identity))
        body = await _body(request)
        changes = self.store.resolve_changes(body["changes"]) if "changes" in body else None
        result = await run_in_threadpool(self.workspace.edit_map, identity, _revision(body),
            changes=changes, restore_revision=body.get("restore_revision"),
            request_id=body.get("request_id"), render_options=_preview_options(body))
        return JSONResponse(result)

    async def history(self, request):
        return JSONResponse({"history": self.workspace.history(request.path_params["map_id"])})

    async def refresh(self, request):
        body = await _body(request)
        changes = self.store.resolve_changes(body["changes"]) if "changes" in body else None
        result = await run_in_threadpool(self.workspace.refresh_map_data,
            request.path_params["map_id"], _revision(body), changes=changes,
            request_id=body.get("request_id"), render_options=_preview_options(body))
        return JSONResponse(result)

    async def preview(self, request):
        body = await _body(request)
        result = await run_in_threadpool(self.workspace.render_map, request.path_params["map_id"],
            revision=body.get("revision"), request_id=body.get("request_id"),
            render_options=_preview_options(body))
        return JSONResponse(result)

    async def export(self, request):
        body = await _body(request)
        bundle = body.get("bundle", True)
        if type(bundle) is not bool:
            raise UmapError("INVALID_INPUT", "bundle must be true or false")
        result = await run_in_threadpool(self.workspace.render_map, request.path_params["map_id"],
            revision=body.get("revision"), formats=body.get("formats"), request_id=body.get("request_id"),
            render_options={"profile": "full", "bundle": bundle, "owner": "studio"})
        return JSONResponse(result)

    async def validate(self, request):
        from ..service import validate_project
        body = await _body(request)
        current = self.workspace.inspect_map(request.path_params["map_id"])
        raw = self.store.resolve_spec(body["spec"]) if "spec" in body else current["spec"]
        # All paths/provider choices pass the exact same containment checks used
        # by canonical map creation. The validation itself never acquires data.
        checked = self.workspace._input(raw)
        report = await run_in_threadpool(validate_project, checked)
        return JSONResponse(report)

    async def coordinates(self, request):
        from ..preview import page_coordinates
        body = await _body(request)
        identity = request.path_params["map_id"]
        current = self.workspace.inspect_map(identity)
        job = self._job(body["job_id"])
        if job["map_id"] != identity or job["revision"] != current["revision"]:
            raise UmapError("REVISION_CONFLICT", "Wait for the current revision's preview")
        preview = job.get("preview")
        if not preview or body.get("page_id") != preview["active_page_id"]:
            raise UmapError("INVALID_PREVIEW", "Select a completed current preview page")
        value = page_coordinates(preview["page"], body["u"], body["v"], origin=body.get("origin"))
        return JSONResponse(value)

    async def job(self, request):
        return JSONResponse(await run_in_threadpool(self._job, request.path_params["job_id"]))

    async def cancel(self, request):
        return JSONResponse(self.workspace.cancel_job(request.path_params["job_id"]))

    async def artifact(self, request):
        value = self.workspace.get_artifact(request.path_params["artifact_id"])
        path = self.workspace._safe(value["path"])
        inline = value["mime_type"] == "image/png" and request.query_params.get("download") != "1"
        return FileResponse(path, media_type=value["mime_type"], filename=path.name,
                            content_disposition_type="inline" if inline else "attachment")

    async def drafts(self, request):
        body = await _body(request)
        if body.get("map_id"):
            self.workspace.inspect_map(body["map_id"])
        return JSONResponse(self.store.save_draft(body), status_code=201)

    async def draft(self, request):
        identity = request.path_params["draft_id"]
        if request.method == "GET":
            return JSONResponse(self.store.draft(identity))
        if request.method == "DELETE":
            self.store.delete_draft(identity)
            return JSONResponse({"deleted": True})
        body = await _body(request)
        return JSONResponse(self.store.save_draft(body, identity))

    async def upload(self, request):
        kind, name = request.query_params.get("kind", "file"), request.query_params.get("name", "upload")
        path = self.store.begin_upload(kind, name)
        try:
            size = 0
            length = request.headers.get("content-length")
            if length and (int(length) < 0 or int(length) > UPLOAD_LIMITS[kind]):
                raise UmapError("UPLOAD_TOO_LARGE", "Upload exceeds the documented size limit")
            with path.open("xb") as target:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > UPLOAD_LIMITS[kind]:
                        raise UmapError("UPLOAD_TOO_LARGE", "Upload exceeds the documented size limit")
                    target.write(chunk)
            value = await run_in_threadpool(self.store.finish_upload, path, kind, name)
            return JSONResponse(value, status_code=201)
        finally:
            path.unlink(missing_ok=True)

    async def photo(self, request):
        value = self.store.asset(request.path_params["asset_id"], kinds=("photo",))
        media = "image/jpeg" if value["local_path"].suffix == ".jpg" else "image/png"
        return FileResponse(value["local_path"], media_type=media)

    async def imports(self, request):
        result = await run_in_threadpool(import_project, self.store, await _body(request))
        return JSONResponse(result, status_code=201)

    async def places_csv(self, request):
        result = await run_in_threadpool(csv_places, self.store, await _body(request))
        return JSONResponse(result)


def create_app(workspace_root: Path | str, *, token: str | None = None,
               provider_urls: dict[str, str] | None = None, start_worker: bool = True) -> Starlette:
    """Create the sole owner of a Studio workspace; lifespan always closes it."""
    token = token or secrets.token_urlsafe(32)
    workspace = Workspace(workspace_root, provider_urls=provider_urls, start_worker=start_worker)
    store = StudioStore(workspace)
    api = StudioAPI(workspace, store, token)
    static = Path(__file__).with_name("static")
    mimetypes.add_type("text/javascript", ".js")

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await run_in_threadpool(workspace.close)

    async def index(request):
        return FileResponse(static / "index.html", media_type="text/html")

    async def handle_error(request, exc):
        return _error(exc)

    routes = [
        Route("/", index),
        Route("/api/session", api.session, methods=["GET", "POST"]),
        Route("/api/config", api.config),
        Route("/api/shutdown", api.shutdown, methods=["POST"]),
        Route("/api/locations", api.locations),
        Route("/api/regions", api.regions),
        Route("/api/maps", api.maps, methods=["GET", "POST"]),
        Route("/api/maps/{map_id}", api.map_detail, methods=["GET", "PATCH"]),
        Route("/api/maps/{map_id}/history", api.history),
        Route("/api/maps/{map_id}/refresh", api.refresh, methods=["POST"]),
        Route("/api/maps/{map_id}/preview", api.preview, methods=["POST"]),
        Route("/api/maps/{map_id}/export", api.export, methods=["POST"]),
        Route("/api/maps/{map_id}/validate", api.validate, methods=["POST"]),
        Route("/api/maps/{map_id}/coordinates", api.coordinates, methods=["POST"]),
        Route("/api/jobs/{job_id}", api.job),
        Route("/api/jobs/{job_id}/cancel", api.cancel, methods=["POST"]),
        Route("/api/artifacts/{artifact_id}/content", api.artifact),
        Route("/api/drafts", api.drafts, methods=["POST"]),
        Route("/api/drafts/{draft_id}", api.draft, methods=["GET", "PUT", "DELETE"]),
        Route("/api/uploads", api.upload, methods=["POST"]),
        Route("/api/uploads/{asset_id}/content", api.photo),
        Route("/api/imports", api.imports, methods=["POST"]),
        Route("/api/places-csv", api.places_csv, methods=["POST"]),
        Mount("/static", app=StaticFiles(directory=static, check_dir=False), name="static"),
    ]
    app = Starlette(routes=routes, lifespan=lifespan,
        exception_handlers={UmapError: handle_error, ValidationError: handle_error,
                            ValueError: handle_error, KeyError: handle_error, TypeError: handle_error})
    app.add_middleware(LocalSession, token=token)
    app.state.workspace, app.state.store, app.state.token = workspace, store, token
    app.state.shutdown_callback = None
    return app


def run_studio(root: Path | str | None = None, *, port: int = 0, open_browser: bool = True,
               provider_urls: dict[str, str] | None = None):
    import uvicorn
    from platformdirs import user_data_path

    if type(port) is not int or not 0 <= port <= 65535:
        raise UmapError("INVALID_PORT", "Choose a port between zero and 65535")
    root = Path(root) if root is not None else user_data_path("umap-art") / "studio"
    app = create_app(root, provider_urls=provider_urls)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        sock.setblocking(False)
        chosen = sock.getsockname()[1]
        url = f"http://127.0.0.1:{chosen}/#token={app.state.token}"

        class StudioServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(f"Studio: {url}", flush=True)
                    if open_browser:
                        webbrowser.open(url, new=2)

        config = uvicorn.Config(app, host="127.0.0.1", port=chosen, workers=1,
            access_log=False, log_level="warning", proxy_headers=False,
            server_header=False, limit_concurrency=32)
        server = StudioServer(config)
        app.state.shutdown_callback = lambda: setattr(server, "should_exit", True)
        server.run(sockets=[sock])
    finally:
        sock.close()
        app.state.workspace.close()
