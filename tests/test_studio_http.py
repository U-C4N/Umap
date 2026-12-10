"""HTTP boundary acceptance: authenticated local sessions, inert drafts and imports."""
from __future__ import annotations

import io
import json
import os
import runpy
import struct
import time
import warnings
import zipfile
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("starlette")
from starlette.testclient import TestClient

from umap_art.errors import UmapError
from umap_art.studio.server import create_app
from umap_art.workspace import Workspace

ORIGIN = "http://127.0.0.1:8000"
TOKEN = "http-acceptance-token"
HEADERS = {"Origin": ORIGIN, "X-Studio-Token": TOKEN}


def authenticate(client):
    response = client.post("/api/session", headers=HEADERS)
    assert response.status_code == 200, response.text
    return response


@pytest.fixture
def studio(tmp_path):
    app = create_app(tmp_path / "workspace", token=TOKEN, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        authenticate(client)
        yield client, app


def test_local_session_rejects_other_origins_hosts_and_tokens(tmp_path):
    app = create_app(tmp_path, token=TOKEN, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get("/api/config").status_code in (401, 403)
        assert client.post("/api/session", headers={
            "Origin": "https://outside.invalid", "X-Studio-Token": TOKEN}).status_code == 403
        assert client.post("/api/session", headers={
            "Origin": ORIGIN, "X-Studio-Token": "wrong"}).status_code == 403
        response = authenticate(client)
        cookie = response.headers.get("set-cookie", "").lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/api/session").json()["token"] == TOKEN
        assert client.get("/api/config", headers={"Host": "outside.invalid"}).status_code in (400, 403)
        assert client.post("/api/drafts", json={"spec": {}},
                           headers={"Origin": ORIGIN}).status_code == 403


def test_external_navigation_can_open_public_shell_but_never_authenticated_api(studio):
    client, _ = studio
    external = {"Origin": "https://outside.invalid", "Sec-Fetch-Site": "cross-site",
                "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    home = client.get("/", headers=external)
    assert home.status_code == 200 and "html" in home.headers["content-type"]
    assert TOKEN not in home.text
    script = client.get("/static/app.js", headers=external)
    assert script.status_code == 200 and TOKEN not in script.text
    # Cookies and even the correct token must not bypass the API origin boundary.
    headers = {**external, "X-Studio-Token": TOKEN}
    assert client.get("/api/config", headers=headers).status_code == 403
    assert client.post("/api/drafts", headers=headers, json={"spec": {}}).status_code == 403


def test_raw_incomplete_drafts_are_inert_versioned_and_survive_restart(tmp_path):
    root = tmp_path / "workspace"
    app = create_app(root, token=TOKEN, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        authenticate(client)
        incomplete = {"title": "<script>window.bad=true</script>", "page": {"layout": "field_cards"}}
        response = client.post("/api/drafts", json={"spec": incomplete}, headers=HEADERS)
        assert response.status_code in (200, 201), response.text
        draft = response.json()
        assert draft["draft_version"] == 1
        assert client.get("/api/maps").json()["maps"] == []
        changed = client.put(f"/api/drafts/{draft['draft_id']}", headers=HEADERS,
                             json={"draft_version": 1, "spec": {"title": "Çığ / Iİıi"}})
        assert changed.status_code == 200 and changed.json()["draft_version"] == 2
        stale = client.put(f"/api/drafts/{draft['draft_id']}", headers=HEADERS,
                           json={"draft_version": 1, "spec": {"title": "Stale overwrite"}})
        assert stale.status_code == 409
    reopened = create_app(root, token=TOKEN, start_worker=False)
    with TestClient(reopened, base_url=ORIGIN) as client:
        authenticate(client)
        saved = client.get(f"/api/drafts/{draft['draft_id']}").json()
        assert saved["draft_version"] == 2 and saved["spec"]["title"] == "Çığ / Iİıi"
        assert client.get("/api/maps").json()["maps"] == []


def test_workspace_single_owner_is_shared_with_mcp(studio):
    _, app = studio
    with pytest.raises(UmapError) as error:
        Workspace(app.state.workspace.root, start_worker=False)
    assert error.value.code == "WORKSPACE_BUSY"


def upload(client, content, kind, name):
    return client.post("/api/uploads", params={"kind": kind, "name": name},
                       content=content, headers={**HEADERS, "Content-Type": "application/octet-stream"})


def test_uploads_validate_actual_content_and_do_not_serve_svg(studio):
    client, _ = studio
    data = io.BytesIO()
    Image.new("RGB", (30, 20), "#305784").save(data, format="PNG")
    response = upload(client, data.getvalue(), "photo", "köşe.png")
    assert response.status_code in (200, 201), response.text
    asset = response.json()
    served = client.get(f"/api/uploads/{asset['asset_id']}/content")
    assert served.status_code == 200 and served.headers["content-type"].startswith("image/png")
    assert served.content == data.getvalue()
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    assert upload(client, svg, "photo", "looks-like.png").status_code in (400, 415, 422)
    assert upload(client, b"x"*(128*1024+1), "csv", "large.csv").status_code == 413


@pytest.mark.parametrize("path", ["../escape.txt", "/absolute.txt", "C:/escape.txt",
                                 "folder/../../escape.txt", "folder\\..\\escape.txt"])
def test_project_import_rejects_zip_traversal_before_creating_a_map(studio, tmp_path, path):
    client, _ = studio
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("recipe.json", '{"area":{"center":[29.025,40.985]}}')
        archive.writestr(path, "not extracted")
    uploaded = upload(client, content.getvalue(), "zip", "project.zip")
    if uploaded.status_code in (400, 422):
        return
    assert uploaded.status_code in (200, 201), uploaded.text
    imported = client.post("/api/imports", headers=HEADERS, json={
        "zip_asset_id": uploaded.json()["asset_id"], "request_id": "unsafe-import"})
    assert imported.status_code in (400, 422), imported.text
    assert client.get("/api/maps").json()["maps"] == []
    assert not (tmp_path / "escape.txt").exists()


def test_zip_symlink_and_external_recipe_reference_are_rejected(studio):
    client, _ = studio
    for symlink in (True, False):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("recipe.json", '{"area":{"center":[29.025,40.985]},'
                             '"source":{"snapshot":"../../outside.json","offline":true}}')
            if symlink:
                entry = zipfile.ZipInfo("photos/link.png")
                entry.create_system = 3
                entry.external_attr = 0o120777 << 16
                archive.writestr(entry, "../../outside.png")
        uploaded = upload(client, content.getvalue(), "zip", "external.zip")
        assert uploaded.status_code in (200, 201), uploaded.text
        imported = client.post("/api/imports", headers=HEADERS, json={
            "zip_asset_id": uploaded.json()["asset_id"], "request_id": f"external-{symlink}"})
        assert imported.status_code in (400, 422), imported.text
    assert client.get("/api/maps").json()["maps"] == []


@pytest.mark.parametrize("kind", ["duplicate", "oversized"])
def test_zip_member_budgets_and_duplicate_names_are_checked_before_extraction(studio, kind):
    client, _ = studio
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("recipe.json", '{"area":{"center":[29.025,40.985]}}')
        if kind == "duplicate":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr("recipe.json", "{}")
    payload = content.getvalue()
    if kind == "oversized":
        # Only alter the advertised expanded length; never allocate a bomb payload.
        payload = bytearray(payload)
        central = payload.index(b"PK\x01\x02")
        struct.pack_into("<I", payload, central+24, 2*1024**3)
    uploaded = upload(client, bytes(payload), "zip", f"{kind}.zip")
    if uploaded.status_code in (400, 413, 422):
        return
    assert uploaded.status_code in (200, 201), uploaded.text
    response = client.post("/api/imports", headers=HEADERS, json={
        "zip_asset_id": uploaded.json()["asset_id"], "request_id": kind})
    assert response.status_code in (400, 413, 422), response.text
    assert client.get("/api/maps").json()["maps"] == []


def create_offline_map(client, app):
    from test_workspace import recipe

    spec = recipe(app.state.workspace.root)
    spec["page"].update(dpi=300, png_resolution="print")
    spec.update(formats=["svg", "pdf"], bundle=True)
    snapshot = Path(spec["source"]["snapshot"])
    uploaded = upload(client, snapshot.read_bytes(), "snapshot", "snapshot.json")
    assert uploaded.status_code == 201, uploaded.text
    spec["source"]["snapshot"] = "asset:" + uploaded.json()["asset_id"]
    created = client.post("/api/maps", json={"spec": spec, "request_id": "offline-create"},
                          headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json(), spec


def test_covered_reframe_commits_once_uncovered_keeps_revision_and_history(studio):
    client, app = studio
    created, _ = create_offline_map(client, app)
    identity = created["map_id"]
    covered = {"center": [28.99005, 41.00005], "bbox": None, "place": None,
               "scale_denominator": 5000}
    payload = {"base_revision": 1, "changes": {"area": covered}, "request_id": "covered-edit"}
    edited = client.patch(f"/api/maps/{identity}", json=payload, headers=HEADERS)
    assert edited.status_code == 200 and edited.json()["revision"] == 2
    assert client.patch(f"/api/maps/{identity}", json=payload, headers=HEADERS).json() == edited.json()
    outside = {**covered, "center": [35, 41]}
    rejected = client.patch(f"/api/maps/{identity}", json={"base_revision": 2,
        "changes": {"area": outside}, "request_id": "uncovered-edit"}, headers=HEADERS)
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "SNAPSHOT_COVERAGE"
    current = client.get(f"/api/maps/{identity}").json()
    assert current["revision"] == 2 and current["spec"]["area"]["center"] == covered["center"]
    restored = client.patch(f"/api/maps/{identity}", json={"base_revision": 2,
        "restore_revision": 1, "request_id": "restore-one"}, headers=HEADERS)
    assert restored.status_code == 200 and restored.json()["revision"] == 3
    history = client.get(f"/api/maps/{identity}/history").json()["history"]
    assert [item["revision"] for item in history] == [3, 2, 1]


def test_incomplete_camera_draft_preflight_reports_fields_without_committing(studio):
    client, app = studio
    created, _ = create_offline_map(client, app)
    identity = created["map_id"]
    raw = client.get(f"/api/maps/{identity}").json()["spec"]
    raw["page"].update(layout="field_cards", size="A5", orientation="portrait")
    raw["places"] = [{"id": "camera", "label": "Camera", "coordinates": [28.99, 41]}]
    response = client.post(f"/api/maps/{identity}/validate", headers=HEADERS, json={"spec": raw})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["valid"] is False
    fields = {issue.get("field_path") for issue in report["issues"]}
    assert {"places.0.bearing", "places.0.reference_photo"} <= fields
    assert client.get(f"/api/maps/{identity}").json()["revision"] == 1


def wait_http_job(client, identity):
    stop = time.monotonic()+60
    while time.monotonic() < stop:
        response = client.get(f"/api/jobs/{identity}")
        assert response.status_code == 200, response.text
        result = response.json()
        if result["state"] in {"succeeded", "failed", "cancelled", "interrupted"}:
            assert result["state"] == "succeeded", result
            return result
        time.sleep(0.025)
    pytest.fail(f"Studio job did not finish: {identity}")


def test_saved_region_legacy_import_validation_and_request_replay(tmp_path_factory):
    from test_workspace import recipe

    root = tmp_path_factory.mktemp("region")
    spec = recipe(root)
    snapshot = Path(spec["source"]["snapshot"])
    envelope = json.loads(snapshot.read_bytes())
    identity = envelope["dataset_id"]
    spec["source"].update(snapshot="snapshot.json", include_ocean=False)
    zip_data = io.BytesIO()
    with zipfile.ZipFile(zip_data, "w") as archive:
        archive.writestr("recipe.json", json.dumps(spec))
        archive.writestr("snapshot.json", snapshot.read_bytes())
    app = create_app(root / "workspace", token=TOKEN)
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get("/api/regions").status_code == 403
        authenticate(client)
        uploaded = upload(client, zip_data.getvalue(), "zip", "legacy.zip").json()
        imported = client.post("/api/imports", headers=HEADERS,
                               json={"zip_asset_id": uploaded["asset_id"]}).json()
        wait_http_job(client, imported["job_id"])
        region, = client.get("/api/regions").json()["regions"]
        assert region["dataset_id"] == identity
        assert region["osm_timestamp"] is None and region["overture_release"] is None
        assert region["include_ocean"] is False and region["bbox"] == envelope["dataset"]["bbox"]
        new_spec = {"area": spec["area"], "page": spec["page"], "title": "Second map"}

        def post_region(changes=None, **options):
            return client.post("/api/maps", headers=HEADERS, json={
                "dataset_id": identity, "spec": {**new_spec, **(changes or {})}, **options})

        assert post_region(dataset_id="unknown").json()["error"]["code"] == "REGION_NOT_FOUND"
        assert post_region({"source": {"include_ocean": True}}).json()["error"]["code"] == "SNAPSHOT_SOURCES"
        assert post_region({"area": {"center": [32, 40]}}).json()["error"]["code"] == "SNAPSHOT_EXTENT"
        assert len(client.get("/api/maps").json()["maps"]) == 1
        saved = post_region(request_id="use-region")
        assert saved.status_code == 201, saved.text
        wait_http_job(client, saved.json()["job_id"])
        assert post_region(request_id="use-region").json() == saved.json()
        assert post_region({"title": "Changed"}, request_id="use-region").status_code == 409
        assert client.get("/api/regions").json()["regions"] == [region]

        # A damaged first copy must not hide another valid copy of the same data.
        for project in (imported, saved.json()):
            stored = app.state.workspace.inspect_map(project["map_id"])["spec"]["source"]["snapshot"]
            Path(stored).write_text('{"schema_version":"1","dataset_id":"wrong","dataset":'
                                    + json.dumps(envelope["dataset"]) + "}", encoding="utf-8")
            if project is imported:
                assert client.get("/api/regions").json()["regions"][0]["map_id"] == saved.json()["map_id"]
        assert client.get("/api/regions").json()["regions"] == []
        assert post_region().json()["error"]["code"] == "SNAPSHOT_INTEGRITY"
        assert len(client.get("/api/maps").json()["maps"]) == 2


def test_real_preview_export_and_reimport_keep_canonical_settings_and_data(tmp_path_factory, monkeypatch):
    # Keep native Windows output paths below MAX_PATH even in nested worktrees.
    tmp_path = tmp_path_factory.mktemp("io")
    guard = tmp_path / "guard"
    guard.mkdir()
    script = Path(__file__).resolve().parents[1] / "scripts/wheel_smoke.py"
    (guard / "sitecustomize.py").write_text(runpy.run_path(str(script))["NETWORK_GUARD"],
                                           encoding="utf-8")
    log = tmp_path / "guard.jsonl"
    monkeypatch.setenv("PYTHONPATH", str(guard)+os.pathsep+os.environ.get("PYTHONPATH", ""))
    monkeypatch.setenv("UMAP_SMOKE_GUARD_LOG", str(log))
    app = create_app(tmp_path / "workspace", token=TOKEN)
    with TestClient(app, base_url=ORIGIN) as client:
        authenticate(client)
        created, spec = create_offline_map(client, app)
        first = wait_http_job(client, created["job_id"])
        assert first["preview"]["page"]["revision"] == 1
        assert {item["mime_type"] for item in first["artifacts"]} >= {"image/png", "application/json"}
        identity = created["map_id"]
        current = client.get(f"/api/maps/{identity}").json()
        assert current["spec"]["page"]["dpi"] == spec["page"]["dpi"] == 300
        assert current["spec"]["formats"] == ["svg", "pdf"] and current["spec"]["bundle"]
        exported = client.post(f"/api/maps/{identity}/export", headers=HEADERS,
            json={"revision": 1, "formats": ["svg"], "bundle": True, "request_id": "export-one"})
        assert exported.status_code == 200, exported.text
        complete = wait_http_job(client, exported.json()["job_id"])
        svg = next(item for item in complete["artifacts"] if item["mime_type"] == "image/svg+xml")
        served = client.get(f"/api/artifacts/{svg['artifact_id']}/content")
        assert served.headers["content-disposition"].startswith("attachment")
        bundle = next(item for item in complete["artifacts"] if item["mime_type"] == "application/zip")
        body = client.get(f"/api/artifacts/{bundle['artifact_id']}/content").content
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            saved = json.loads(archive.read("recipe.json"))
            assert saved["page"]["dpi"] == 300 and saved["source"]["offline"]
        after = client.get(f"/api/maps/{identity}").json()
        assert after["revision"] == 1 and after["spec"]["formats"] == ["svg", "pdf"]
        uploaded = upload(client, body, "zip", "moved.zip")
        payload = {"zip_asset_id": uploaded.json()["asset_id"], "request_id": "reimport-one"}
        imported = client.post("/api/imports", json=payload, headers=HEADERS)
        assert imported.status_code == 201, imported.text
        repeated = client.post("/api/imports", json=payload, headers=HEADERS)
        assert repeated.status_code == 201 and repeated.json() == imported.json()
        reproduced = wait_http_job(client, imported.json()["job_id"])
        assert reproduced["result"]["dataset_id"] == complete["result"]["dataset_id"]
        assert reproduced["result"]["scene_hashes"] == first["result"]["scene_hashes"]
    guarded = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    assert len({item["pid"] for item in guarded}) >= 3


def test_failed_creation_error_survives_reopen_and_retry_publishes_one_new_revision(tmp_path_factory):
    from test_workspace import recipe

    from umap_art.service import render

    root = tmp_path_factory.mktemp("failure") / "w"
    error = UmapError("source_unavailable", "Provider returned HTTP 502", {
        "status": 502, "url": "https://overpass-api.de/api/interpreter"}).to_dict()
    app = create_app(root, token=TOKEN, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        authenticate(client)
        response = client.post("/api/maps", headers=HEADERS, json={
            "spec": {"area": {"center": [28.99, 41]}, "title": "Own Kadıköy",
                     "page": {"size": "A4", "dpi": 72}, "source": {"include_ocean": False}},
            "request_id": "failed-acquisition"})
        assert response.status_code == 201, response.text
        created = response.json()
        workspace = app.state.workspace
        with workspace._guard, workspace._db:
            workspace._db.execute("UPDATE jobs SET state='failed',finished=?,error=? WHERE id=?",
                                  (time.time(), json.dumps(error), created["job_id"]))
    app = create_app(root, token=TOKEN, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        authenticate(client)
        identity = created["map_id"]
        reopened = client.get(f"/api/maps/{identity}").json()
        assert reopened["dataset_id"] is None and reopened["revision"] == 1
        assert reopened["last_error"]["code"] == error["code"]
        assert reopened["last_error"]["details"] == error["details"]
        assert reopened["last_job"]["job_id"] == created["job_id"]
        assert reopened["last_job"]["state"] == "failed"
        retry = client.post(f"/api/maps/{identity}/refresh", headers=HEADERS, json={
            "base_revision": 1, "request_id": "retry-acquisition"})
        assert retry.status_code == 200, retry.text
        repeated = client.post(f"/api/maps/{identity}/refresh", headers=HEADERS, json={
            "base_revision": 1, "request_id": "retry-acquisition"})
        assert repeated.json() == retry.json()
        queued = client.get(f"/api/jobs/{retry.json()['job_id']}").json()
        assert queued["kind"] == "refresh" and queued["revision"] == 2 and queued["state"] == "queued"
        assert client.get(f"/api/maps/{identity}").json()["revision"] == 1
        retry_error = UmapError("source_timeout", "The data acquisition time budget was exceeded", {
            "url": "https://overpass-api.de/api/interpreter", "seconds": 30}).to_dict()
        workspace = app.state.workspace
        first_retry_id = queued["job_id"]
        with workspace._guard, workspace._db:
            workspace._db.execute("UPDATE jobs SET state='failed',finished=?,error=? WHERE id=?",
                                  (time.time(), json.dumps(retry_error), first_retry_id))
        timed_out = client.get(f"/api/maps/{identity}").json()
        assert timed_out["revision"] == 1 and timed_out["dataset_id"] is None
        assert timed_out["last_error"]["code"] == "source_timeout"
        assert timed_out["last_error"]["details"] == retry_error["details"]
        assert timed_out["last_job"]["revision"] == 2 and timed_out["last_job"]["state"] == "failed"
        second_retry = client.post(f"/api/maps/{identity}/refresh", headers=HEADERS, json={
            "base_revision": 1, "request_id": "retry-after-timeout"})
        assert second_retry.status_code == 200
        queued = client.get(f"/api/jobs/{second_retry.json()['job_id']}").json()
        assert queued["job_id"] != first_retry_id and queued["revision"] == 2
        # Model a successful provider response with real offline rendering, then
        # exercise the production atomic publication transaction (no network).
        workspace = app.state.workspace
        fixture = recipe(root)
        with workspace._guard, workspace._db:
            workspace._db.execute("UPDATE jobs SET state='running',started=? WHERE id=?",
                                  (time.time(), queued["job_id"]))
        job = workspace._db.execute("SELECT * FROM jobs WHERE id=?", (queued["job_id"],)).fetchone()
        raw = json.loads(job["spec"])
        raw["source"].update(snapshot=fixture["source"]["snapshot"], offline=True)
        output = root / "jobs" / queued["job_id"] / "output"
        output.parent.mkdir(parents=True, exist_ok=True)
        result = render(raw, output_dir=output, render_options={"profile": "preview", "page_id": "general"})
        workspace._publish(job, result, output)
        recovered = client.get(f"/api/maps/{identity}").json()
        assert recovered["revision"] == 2 and recovered["dataset_id"] == result.dataset_id
        assert recovered["last_error"] is None and recovered["last_job"]["state"] == "succeeded"
        assert recovered["previews"]
        history = client.get(f"/api/maps/{identity}/history").json()["history"]
        assert [item["revision"] for item in history] == [2, 1]
        failed = client.get(f"/api/jobs/{created['job_id']}").json()
        assert failed["state"] == "failed" and failed["error"] == error
        assert client.get(f"/api/jobs/{first_retry_id}").json()["error"] == retry_error
