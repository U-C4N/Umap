"""Real installed-server browser tests, with external requests disabled."""
from __future__ import annotations

import importlib
import json
import os
import re
import runpy
import socketserver
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest


def pytest_addoption(parser):
    parser.addoption("--studio-exe", type=Path, help="Run Studio browser acceptance on a portable EXE")


@pytest.fixture
def studio_factory(tmp_path_factory, pytestconfig):
    executable = pytestconfig.getoption("--studio-exe")
    origins = set()
    with ExitStack() as stack:
        def start(failure_mode=False):
            server = stack.enter_context(_studio_server(tmp_path_factory.mktemp("web"),
                                                        executable, failure_mode))
            origins.add(server["origin"])
            return {**server, "origins": origins}
        yield start


@pytest.fixture
def studio_server(studio_factory, request):
    return studio_factory(failure_mode=getattr(request, "param", None) == "source-fails-once")


@contextmanager
def _studio_server(tmp_path, executable, failure_mode):
    root = Path(__file__).resolve().parents[2]
    guard = tmp_path / "network-guard"
    guard.mkdir()
    source = runpy.run_path(str(root / "scripts/wheel_smoke.py"))["NETWORK_GUARD"]
    guard_path = guard / "sitecustomize.py"
    guard_path.write_text(source, encoding="utf-8")
    environment = dict(os.environ)
    environment.update(UMAP_SMOKE_GUARD=str(guard_path),
                       UMAP_SMOKE_GUARD_LOG=str(tmp_path / "network-guard.jsonl"),
                       UMAP_TEST_DENIED_LOG=str(tmp_path / "external-attempts"),
                       PYTHONUTF8="1", MPLBACKEND="Agg")
    environment["PYTHONPATH"] = str(guard) + os.pathsep + environment.get("PYTHONPATH", "")
    for key in list(environment):
        if key.lower() in {"http_proxy", "https_proxy", "all_proxy"}:
            environment.pop(key)
    logs = tmp_path / "server.log"
    workspace = tmp_path / "workspace"
    worker = root / "tests/source_failure_worker.py"
    if failure_mode:
        environment["UMAP_TEST_FAILURE_WORKER"] = str(worker)
        environment["UMAP_TEST_FAILURE_MARKER"] = str(tmp_path / "acquisition.json")
    startup = "import os,runpy; runpy.run_path(os.environ['UMAP_SMOKE_GUARD']); "
    if failure_mode:
        startup += (
            "import sys; from umap_art.workspace import Workspace; "
            "original=Workspace.__init__; "
            "Workspace.__init__=lambda self,*a,**k: original(self,*a,**{**k,"
            "'worker_command':[sys.executable,os.environ['UMAP_TEST_FAILURE_WORKER'],"
            "os.environ['UMAP_TEST_FAILURE_MARKER']]}); ")
    startup += "runpy.run_module('umap_art',run_name='__main__')"
    arguments = [sys.executable, "-c", startup,
                 "studio", "--workspace", str(workspace), "--port", "0", "--no-browser"]
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    with ExitStack() as resources:
        output = resources.enter_context(logs.open("wb"))
        if executable:
            # The frozen app ignores PYTHONPATH. Deny provider HTTP at a local proxy
            # and count connection attempts from the app and its child workers.
            class RejectProvider(socketserver.BaseRequestHandler):
                def handle(self):
                    with (tmp_path / "external-attempts").open("a") as log:
                        log.write("proxy connection\n")

            proxy = resources.enter_context(socketserver.TCPServer(("127.0.0.1", 0), RejectProvider))
            thread = threading.Thread(target=proxy.serve_forever, daemon=True)
            thread.start()
            resources.callback(proxy.shutdown)
            address = f"http://127.0.0.1:{proxy.server_address[1]}"
            environment.update(HTTP_PROXY=address, HTTPS_PROXY=address, ALL_PROXY=address,
                               NO_PROXY="127.0.0.1,localhost", PYTHONPATH="", PYTHONHOME="",
                               PATH=os.pathsep.join([os.environ["SystemRoot"],
                                                    str(Path(os.environ["SystemRoot"]) / "System32")]))
            session = tmp_path / "session.json"
            arguments = [str(executable.resolve()), "--workspace", str(workspace), "--no-browser",
                         "--session-file", str(session)]
        process = subprocess.Popen(arguments, cwd=tmp_path, env=environment,
                                   stdout=output, stderr=subprocess.STDOUT, **kwargs)
        try:
            deadline = time.monotonic()+30
            url = None
            while time.monotonic() < deadline:
                text = logs.read_text("utf-8", errors="replace")
                if executable and session.exists():
                    url = json.loads(session.read_text("utf-8"))["url"]
                elif match := re.search(r"Studio:\s+(http://127\.0\.0\.1:\d+/#[^\s]+)", text):
                    url = match[1]
                if url:
                    break
                if process.poll() is not None:
                    pytest.fail(f"Studio exited before readiness:\n{text}")
                time.sleep(0.05)
            assert url, f"Studio did not become ready:\n{logs.read_text('utf-8')}"
            token = parse_qs(urlsplit(url).fragment)["token"][0]
            yield {"url": url, "origin": url.split("/#", 1)[0], "token": token,
                   "workspace": workspace, "logs": logs,
                   "acquisition_marker": tmp_path / "acquisition.json"}
            if not executable:
                assert (tmp_path / "network-guard.jsonl").is_file()
            assert not (tmp_path / "external-attempts").exists(), "Studio attempted an external request"
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@pytest.fixture
def browser_page(studio_server, request):
    try:
        playwright = importlib.import_module("playwright.sync_api")
    except ModuleNotFoundError:
        pytest.fail("Browser acceptance requires the locked browser development group")
    evidence = Path(__file__).resolve().parents[2] / ".cache/browser-evidence"
    if request.config.getoption("--studio-exe"):
        evidence /= "portable"
    evidence /= request.node.name
    evidence.mkdir(parents=True, exist_ok=True)
    external = []
    errors = []
    with playwright.sync_playwright() as manager:
        browser = manager.chromium.launch(headless=True,
                                         args=["--disable-background-networking"])
        context = browser.new_context(service_workers="block", viewport={"width": 1440, "height": 1000})

        def route_request(route):
            url = route.request.url
            if any(url.startswith(origin+"/") for origin in studio_server["origins"]):
                route.continue_()
            else:
                external.append(url)
                route.abort()

        context.route("**/*", route_request)
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(30_000)
        try:
            yield page
        finally:
            page.screenshot(path=str(evidence / "last-page.png"), full_page=True)
            context.tracing.stop(path=str(evidence / "trace.zip"))
            (evidence / "network.json").write_text(json.dumps({
                "external_requests": external, "page_errors": errors}, indent=2), encoding="utf-8")
            context.close()
            browser.close()
            assert not external, f"Studio attempted external browser requests: {external}"
            assert not errors, f"Studio browser errors: {errors}"
