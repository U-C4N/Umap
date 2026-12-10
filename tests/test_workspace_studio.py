"""Canonical revisions, legacy migration and selected Studio job transactions."""
from __future__ import annotations

import json
import sqlite3

import pytest
from test_workspace import recipe

from umap_art.errors import UmapError
from umap_art.workspace import Workspace


def test_invalid_preview_options_roll_back_create_and_edit(tmp_path):
    spec = recipe(tmp_path)
    with Workspace(tmp_path, start_worker=False) as workspace:
        for options in ({"profile": "preview", "page_id": "missing"},
                        {"profile": "full", "formats": ["svg", "svg"]}):
            with pytest.raises(UmapError):
                workspace.create_map(spec, request_id="invalid", render_options=options)
            assert workspace.list_maps() == []
        created = workspace.create_map(spec)
        workspace.cancel_job(created["job_id"])
        with pytest.raises(UmapError, match="Unknown logical page"):
            workspace.edit_map(created["map_id"], 1, {"title": "Must roll back"},
                render_options={"profile": "preview", "page_id": "missing", "owner": "studio"})
        assert workspace.inspect_map(created["map_id"])["revision"] == 1
        assert workspace.inspect_map(created["map_id"])["spec"]["title"] == spec["title"]


def test_only_studio_previews_are_superseded_and_canonical_spec_is_full(tmp_path):
    spec = recipe(tmp_path)
    spec["page"]["dpi"], spec["bundle"] = 300, True
    options = {"profile": "preview", "page_id": "general", "owner": "studio"}
    with Workspace(tmp_path, start_worker=False) as workspace:
        created = workspace.create_map(spec, render_options=options)
        workspace.cancel_job(created["job_id"])
        first = workspace.edit_map(created["map_id"], 1, {"title": "First"}, render_options=options)
        export = workspace.render_map(created["map_id"], formats=["pdf"],
                                      render_options={"profile": "full", "bundle": True})
        second = workspace.edit_map(created["map_id"], 2, {"title": "Second"}, render_options=options)
        assert workspace.get_job(first["job_id"])["state"] == "cancelled"
        assert workspace.get_job(export["job_id"])["state"] == "queued"
        assert workspace.get_job(second["job_id"])["state"] == "queued"
        rows = workspace._db.execute("SELECT spec,render_options FROM jobs").fetchall()
        for row in rows:
            saved = json.loads(row["spec"])
            assert saved["page"]["dpi"] == 300 and saved["bundle"] is True
            assert saved["formats"] == ["svg"]
        export_row = workspace._db.execute("SELECT render_options FROM jobs WHERE id=?",
                                          (export["job_id"],)).fetchone()
        assert json.loads(export_row[0])["formats"] == ["pdf"]
        assert len(workspace.history(created["map_id"])) == 3


def test_old_workspace_database_migration_keeps_revisions_and_jobs(tmp_path):
    with Workspace(tmp_path, start_worker=False) as workspace:
        created = workspace.create_map(recipe(tmp_path))
        before = workspace.inspect_map(created["map_id"])["spec"]
    with sqlite3.connect(tmp_path / "workspace.sqlite3") as database:
        database.execute("ALTER TABLE jobs DROP COLUMN render_options")
        database.execute("PRAGMA user_version=0")
    with Workspace(tmp_path, start_worker=False) as workspace:
        assert workspace.inspect_map(created["map_id"])["spec"] == before
        assert workspace.get_job(created["job_id"])["state"] == "interrupted"
        assert workspace._db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert workspace._db.execute("SELECT render_options FROM jobs").fetchone()[0] is None


def test_incomplete_field_card_preflight_returns_correctable_issues(tmp_path):
    pytest.importorskip("starlette")
    from starlette.testclient import TestClient

    from umap_art.studio.server import create_app

    origin, token = "http://127.0.0.1:8000", "preflight-session"
    headers = {"Origin": origin, "X-Studio-Token": token}
    app = create_app(tmp_path, token=token, start_worker=False)
    with TestClient(app, base_url=origin) as client:
        client.post("/api/session", headers=headers)
        created = client.post("/api/maps", json={"demo": "poster"}, headers=headers).json()
        current = client.get(f"/api/maps/{created['map_id']}").json()
        raw = current["spec"]
        raw["page"].update(size="A5", orientation="portrait", layout="field_cards")
        raw["places"] = [{"id": "incomplete", "label": "Çekim noktası", "coordinates": [29.025, 40.985]}]
        response = client.post(f"/api/maps/{created['map_id']}/validate", json={"spec": raw}, headers=headers)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["valid"] is False
        fields = {issue.get("field_path") for issue in report["issues"]}
        assert {"places.0.bearing", "places.0.reference_photo"} <= fields
        assert client.get(f"/api/maps/{created['map_id']}").json()["revision"] == 1
