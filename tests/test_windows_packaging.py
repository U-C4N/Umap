"""Regression checks for portable entry-point streams and local session secrets."""
from __future__ import annotations

import io
import json
import logging
from pathlib import Path

from umap_art import desktop


def test_frozen_worker_dispatch_does_not_replace_piped_stdin(monkeypatch):
    from umap_art import worker

    stream = io.TextIOWrapper(io.BytesIO(b'{"spec":{}}\n'))
    monkeypatch.setattr(desktop.sys, "stdin", stream)
    called = []
    monkeypatch.setattr(worker, "main", lambda: called.append(desktop.sys.stdin.buffer.readline()))
    monkeypatch.setattr(desktop, "make_logger", lambda *_: (_ for _ in ()).throw(
        AssertionError("Workers must dispatch before GUI logging")))
    assert desktop.main(["-m", "umap_art.worker"]) == 0
    assert called == [b'{"spec":{}}\n']


def test_startup_url_is_captured_but_not_logged_even_across_writes(tmp_path):
    logger, path = desktop.make_logger(tmp_path)
    captured = []
    output = desktop.DesktopOutput(logger, logging.INFO, captured.append)
    output.write("Studio: http://127.0.0.1:32123/#to")
    output.write("ken=private-test-key\n")
    output.flush()
    assert captured == ["http://127.0.0.1:32123/#token=private-test-key"]
    text = path.read_text(encoding="utf-8")
    assert "private-test-key" not in text
    assert "[redacted]" in text


def test_existing_session_never_probes_non_loopback_or_other_workspace(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    monkeypatch.setattr(desktop.http.client, "HTTPConnection", lambda *_args, **_kwargs: (
        _ for _ in ()).throw(AssertionError("Must not connect")))
    path.write_text(json.dumps({"workspace": str(tmp_path),
        "url": "http://example.invalid:80/#token=key"}), encoding="utf-8")
    assert desktop.existing_session(path, tmp_path) is None
    path.write_text(json.dumps({"workspace": str(tmp_path / "other"),
        "url": "http://127.0.0.1:32123/#token=key"}), encoding="utf-8")
    assert desktop.existing_session(path, tmp_path) is None


def test_traceback_secrets_are_also_redacted():
    formatter = desktop.RedactingFormatter("%(message)s")
    try:
        raise ValueError("failed at http://127.0.0.1:32123/#token=private-key")
    except ValueError:
        import sys

        record = logging.LogRecord("test", logging.ERROR, str(Path(__file__)), 1,
            "Startup failed", (), sys.exc_info())
    assert "private-key" not in formatter.format(record)
