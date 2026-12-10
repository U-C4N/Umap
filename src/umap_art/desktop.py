"""Portable desktop entry point; frozen workers keep the existing stdin protocol."""
from __future__ import annotations

import argparse
import ctypes
import http.client
import io
import json
import logging
import logging.handlers
import math
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

_SESSION_URL = re.compile(r"Studio:\s+(http://127\.0\.0\.1:\d+/#token=[^\s]+)")
_SECRET = re.compile(r"((?:#|[?&])token=|X-Studio-Token[\s:'\"]+)[^\s&'\"]+", re.I)


def redact(value: str) -> str:
    return _SECRET.sub(lambda match: match.group(1) + "[redacted]", value)


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))


class DesktopOutput(io.TextIOBase):
    """Line-buffered logs, with startup URL captured before its secret is removed."""

    def __init__(self, logger, level, on_started=None):
        self.logger, self.level, self.on_started = logger, level, on_started
        self.pending = ""
        self.lock = threading.RLock()

    @property
    def encoding(self):
        return "utf-8"

    def writable(self):
        return True

    def isatty(self):
        return False

    def write(self, value):
        with self.lock:
            self.pending += str(value)
            while "\n" in self.pending:
                line, self.pending = self.pending.split("\n", 1)
                match = _SESSION_URL.search(line)
                if match and self.on_started:
                    self.on_started(match.group(1))
                if line.strip():
                    self.logger.log(self.level, line)
        return len(value)

    def flush(self):
        with self.lock:
            if self.pending:
                self.logger.log(self.level, self.pending)
                self.pending = ""
            for handler in self.logger.handlers:
                handler.flush()


def default_workspace() -> Path:
    from platformdirs import user_data_path

    return user_data_path("umap-art") / "studio"


def make_logger(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "studio.log"
    logger = logging.getLogger("umap.desktop")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=2 * 1024**2, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger, path


def native_error(message: str):
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, "Umap Studio", 0x10)
    elif sys.__stderr__ is not None:
        print(message, file=sys.__stderr__)


def open_browser(url: str) -> bool:
    # PyInstaller changes the DLL search path. Do not pass the bundled path to
    # an external browser; restore it immediately for our own native libraries.
    frozen_windows = os.name == "nt" and getattr(sys, "frozen", False)
    if frozen_windows:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return bool(webbrowser.open(url, new=2))
    finally:
        if frozen_windows:
            ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))


def existing_session(path: Path, workspace: Path) -> str | None:
    """Only reuse an authenticated loopback instance for this exact workspace."""
    try:
        if path.stat().st_size > 8192:
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if Path(record["workspace"]).resolve() != workspace.resolve():
            return None
        url = record["url"]
        parsed = urlsplit(url)
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
            return None
        if not parsed.fragment.startswith("token=") or not parsed.port:
            return None
        connection = http.client.HTTPConnection("127.0.0.1", parsed.port, timeout=1)
        try:
            connection.request("GET", "/api/session", headers={
                "X-Studio-Token": parsed.fragment.removeprefix("token=")})
            response = connection.getresponse()
            body = response.read(8193)
            if response.status == 200 and len(body) <= 8192 and "version" in json.loads(body):
                return url
        finally:
            connection.close()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    return None


def write_session(path: Path, workspace: Path, url: str):
    from .storage import atomic_json

    atomic_json(path, {"pid": os.getpid(), "workspace": str(workspace),
                       "url": url, "created": time.time()})
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _resource_check():
    import importlib.metadata

    import osmium
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyproj
    import shapely
    from PIL import ImageFont

    package = Path(__file__).parent
    required = ["studio/static/index.html", "studio/static/app.js", "studio/static/style.css",
                "assets/fonts/SpaceGrotesk-Regular.ttf", "assets/fonts/SpaceGrotesk-Bold.ttf",
                "examples/kadikoy/snapshot.json", "schemas/v1/map-spec.schema.json",
                "service.py", "renderer.py", "scene.py", "styles.py", "geometry.py", "layout.py"]
    missing = [name for name in required if not (package / name).is_file()]
    if missing:
        raise RuntimeError("Missing bundled resources: " + ", ".join(missing))
    ImageFont.truetype(str(package / "assets/fonts/SpaceGrotesk-Regular.ttf"), 16)
    if not (Path(pyproj.datadir.get_data_dir()) / "proj.db").is_file():
        raise RuntimeError("Bundled PROJ database is missing")
    xy = pyproj.Transformer.from_crs(4326, 32635, always_xy=True).transform(29.025, 40.985)
    if not all(math.isfinite(v) for v in xy) or shapely.Point(0, 0).buffer(1).area < 3:
        raise RuntimeError("Native geometry initialization failed")
    sink = pa.BufferOutputStream()
    pq.write_table(pa.table({"value": [1, 2]}), sink)
    if pq.read_table(pa.BufferReader(sink.getvalue())).num_rows != 2:
        raise RuntimeError("Arrow/Parquet round trip failed")

    class CountNodes(osmium.SimpleHandler):
        count = 0

        def node(self, node):
            self.count += 1

    handler = CountNodes()
    handler.apply_buffer(b'<osm version="0.6"><node id="1" lat="41" lon="29"/></osm>', "osm")
    if handler.count != 1:
        raise RuntimeError("Native OSM parser failed")
    distributions = ["umap-art", "pydantic", "httpx", "shapely", "pyproj", "matplotlib",
                     "osmium", "pyarrow", "platformdirs", "filelock", "pillow", "starlette",
                     "uvicorn"]
    return {name: importlib.metadata.version(name) for name in distributions}


def self_test(output: Path) -> dict:
    """Real offline frozen-worker acceptance; no model or public provider calls."""
    from . import __version__
    from .studio.imports import demo_project
    from .studio.storage import StudioStore
    from .workspace import Workspace

    output.mkdir(parents=True, exist_ok=True)
    versions = _resource_check()
    checks = []

    def wait(workspace, job_id):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            job = workspace.get_job(job_id)
            if job["state"] not in {"queued", "running", "cancelling"}:
                if job["state"] != "succeeded":
                    raise RuntimeError(f"Frozen worker failed: {job['state']}: {job.get('error')}")
                for artifact in job["artifacts"]:
                    if not Path(artifact["path"]).is_file():
                        raise RuntimeError("Frozen worker did not publish its artifact")
                return job
            time.sleep(0.1)
        workspace.cancel_job(job_id)
        raise RuntimeError("Frozen worker self-test timed out")

    with Workspace(output / "workspace") as workspace:
        store = StudioStore(workspace)
        maps = {}
        for preset in ("poster", "guide", "atlas", "pocket", "field-cards"):
            created = demo_project(store, preset, None)
            maps[preset] = created["map_id"]
            job = wait(workspace, created["job_id"])
            checks.append({"preset": preset, "state": job["state"],
                           "artifacts": [Path(a["path"]).name for a in job["artifacts"]]})
        reverse = workspace.render_map(maps["pocket"], render_options={
            "profile": "preview", "page_id": "pocket-back", "owner": "studio"})
        wait(workspace, reverse["job_id"])
        exported = workspace.render_map(maps["poster"], formats=["png", "svg", "pdf"],
            render_options={"profile": "full", "owner": "studio", "bundle": True})
        job = wait(workspace, exported["job_id"])
        names = [Path(a["path"]).name for a in job["artifacts"]]
        if not all(name in names for name in ("general.png", "general.svg", "general.pdf", "project.zip")):
            raise RuntimeError("Full PNG/SVG/PDF/ZIP export did not complete")
        from PIL import Image

        png = next(a for a in job["artifacts"] if Path(a["path"]).name == "general.png")
        with Image.open(png["path"]) as image:
            if max(image.size) < 3840:
                raise RuntimeError("Full PNG was accidentally exported as a small preview")
        checks.append({"preset": "pocket-back", "state": "succeeded"})
        checks.append({"preset": "full-poster", "state": "succeeded", "artifacts": names})
    return {"passed": True, "version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
            "executable": sys.executable, "versions": versions, "checks": checks}


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # Workspace's unchanged subprocess command re-enters the console-mode
    # bootloader. Do this before logging, browser setup or any stdin wrapping.
    if args[:2] == ["-m", "umap_art.worker"]:
        from .worker import main as worker_main

        worker_main()
        return 0

    parser = argparse.ArgumentParser(prog="UmapStudio", description="Umap Studio portable desktop")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--session-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--version", action="store_true")
    parsed = parser.parse_args(args)
    from . import __version__

    if parsed.version:
        print(__version__)
        return 0
    if parsed.self_test:
        if parsed.output is None:
            parser.error("--self-test requires --output")
        report = {"passed": False}
        try:
            report = self_test(parsed.output.resolve())
        except Exception as exc:
            import traceback

            report.update(error=redact(str(exc)), traceback=redact(traceback.format_exc()))
        parsed.output.mkdir(parents=True, exist_ok=True)
        (parsed.output / "self-test.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["passed"] else 1

    workspace = (parsed.workspace or default_workspace()).resolve()
    session_path = (parsed.session_file or workspace / ".desktop-session.json").resolve()
    try:
        logger, log_path = make_logger(workspace / "logs")
    except OSError as exc:
        native_error("Umap Studio cannot write to the project folder.\n\n" + str(workspace)
                     + "\n\n" + redact(str(exc))[:500])
        return 1
    original_stdout, original_stderr = sys.stdout, sys.stderr
    started = False

    def reuse():
        url = existing_session(session_path, workspace)
        if url and not parsed.no_browser:
            open_browser(url)
        return bool(url)

    def on_started(url):
        nonlocal started
        write_session(session_path, workspace, url)
        started = True
        if not parsed.no_browser and not open_browser(url):
            native_error("Open this link in your browser to start Umap Studio.\n\n" + url)

    try:
        if reuse():
            return 0
        os.environ.setdefault("MPLBACKEND", "Agg")
        os.environ.setdefault("MPLCONFIGDIR", str(workspace / "cache" / "matplotlib"))
        sys.stdout = DesktopOutput(logger, logging.INFO, on_started)
        sys.stderr = DesktopOutput(logger, logging.ERROR)
        logger.info("Starting Umap Studio %s; frozen=%s", __version__, getattr(sys, "frozen", False))
        from .studio.server import run_studio

        run_studio(workspace, port=parsed.port, open_browser=False)
        return 0 if started else 1
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        if getattr(exc, "code", None) == "WORKSPACE_BUSY":
            for _ in range(20):
                if reuse():
                    return 0
                time.sleep(0.25)
        logger.exception("Studio could not start")
        native_error("Umap Studio could not start.\n\n" + redact(str(exc))[:500]
                     + "\n\nLog file:\n" + str(log_path))
        return 1
    finally:
        if sys.stdout is not original_stdout:
            sys.stdout.flush()
        if sys.stderr is not original_stderr:
            sys.stderr.flush()
        sys.stdout, sys.stderr = original_stdout, original_stderr
        try:
            if session_path.is_file():
                record = json.loads(session_path.read_text(encoding="utf-8"))
                if record.get("pid") == os.getpid():
                    session_path.unlink()
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    raise SystemExit(main())
