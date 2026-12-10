"""A hidden portable server has an authenticated, explicit quit action."""
import pytest

pytest.importorskip("starlette")
from starlette.testclient import TestClient

from umap_art.studio.server import create_app


def test_quit_only_controls_the_owned_server_after_origin_and_token_checks(tmp_path):
    token = "desktop-exit-session"
    origin = "http://127.0.0.1:8000"
    headers = {"Origin": origin, "X-Studio-Token": token}
    app = create_app(tmp_path, token=token, start_worker=False)
    calls = []
    with TestClient(app, base_url=origin) as client:
        assert client.post("/api/session", headers=headers).status_code == 200
        assert client.get("/api/config").json()["can_shutdown"] is False
        app.state.shutdown_callback = lambda: calls.append("quit")
        assert client.get("/api/config").json()["can_shutdown"] is True
        assert client.post("/api/shutdown", headers={
            **headers, "Origin": "https://outside.invalid"}).status_code == 403
        assert client.post("/api/shutdown", headers={"Origin": origin}).status_code == 403
        assert calls == []
        assert client.post("/api/shutdown", headers=headers).json() == {"stopped": True}
        assert calls == ["quit"]
