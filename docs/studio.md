# Local Studio

Studio is the local browser interface to the same map service used by Python,
the command line and MCP. Download the portable Windows application from the
[Studio v0.5.0 release](https://github.com/U-C4N/Umap/releases/tag/v0.5.0).

## Windows portable application

On Windows 10/11 x64, extract the **whole**
`UmapStudio-0.5.0-windows-x64.zip` application archive, open its `UmapStudio`
folder and double-click **`UmapStudio.exe`**. In a built source checkout its path
is **`dist\v0.5.0\UmapStudio\UmapStudio.exe`** with the build command below. The EXE includes its Python runtime,
native map libraries, browser assets and fonts. Users do not need to install
Python, activate a terminal environment or install Node.

Keep `_internal` and the other supplied files alongside the EXE. Move or copy the
whole `UmapStudio` folder. The application ZIP is separate from a map's
`project.zip`, which is opened inside Studio.

The default desktop workspace is
`%LOCALAPPDATA%\umap-art\umap-art\studio`. Projects, drafts and history remain
there when the application folder is replaced. Startup errors show a Windows
message with the log location; bounded rotating logs are in the workspace's
`logs\studio.log`. Session secrets are redacted from those logs.

Studio opens in the default browser at `127.0.0.1`. To exit, use the header's
**⏻ Quit Studio** / **Studio’yu kapat** action: it saves the draft and stops the
owned local server without deleting projects. Closing the browser tab alone
leaves the server running. Double-clicking the application again reopens an
already running desktop instance.

## Python alternative

Python 3.12–3.14 users can install the optional extra from the repository with
`python -m pip install ".[studio]"`, or install the candidate wheel with
`[studio]`. Start:

```sh
umap-art studio --workspace ./studio-workspace
```

The package supplies the browser assets and fonts; Node and a frontend build are
unnecessary. `--no-browser` prints the local session URL without opening a window;
`--port 0` selects an available port. The header quit action stops a server launched
by the CLI as well. Studio and MCP cannot own the same workspace simultaneously;
stop one before opening the other.

## First map

For a second design using data you already have, choose **Saved region** under
**Map data** in the new-project wizard. Each dataset appears once, with its source
project, geographic bounds and source dates. The new design starts at the source
center and scale with the selected layout. Its title, places and history are
independent. Adjust the frame or explicitly select **Download new data** when
the requested page extends beyond the saved area.

1. Choose poster, guide, atlas, pocket guide or camera field cards. The bundled
   Kadıköy examples need no map service requests.
2. Edit the title, language, theme, page and selected places. For a new area,
   choose a location candidate explicitly or enter coordinates/extent.
3. Use **Apply** to save one revision and generate its active-page preview.
4. Open **Export**, choose PNG/SVG/PDF and the portable ZIP, then download.

Studio starts in English. The language menu offers English, Turkish, Portuguese,
Polish, Ukrainian, Russian, Spanish, German, French, Italian, Japanese, Korean and
Simplified Chinese. The choice is saved in the browser for that Studio address.
Map labels have a separate English or Turkish setting in the editor. On narrow screens the
editor, map and project panels become tabs. Place coordinates, ordering and camera
bearing can be changed through fields as well as map interactions.

## Drafts, revisions and output

Draft changes save after 500 ms without creating canonical revisions. A partially
completed camera card is a valid draft; it cannot be applied until its required
position, bearing and reference image are present. **Apply** validates the draft
and creates exactly one revision. History restores an older design as a new
revision. Concurrent edits report a conflict and preserve saved work.

The preview represents a saved revision and the currently selected page. A stale
preview keeps its revision label; placement interactions are disabled until the
displayed map frame matches the saved map and pending area/page settings. Marker
dragging moves the geographic anchor, not the displaced number. Camera direction
uses true north. Numbered places remain limited to twelve; atlas/classic analytical
views do not accept a place list.

Previews use 72 DPI PNG without a project ZIP. These temporary settings do not
change the recipe's full output settings. Export always names the saved revision;
apply or discard unfinished draft changes when the UI asks which design to export.
Selecting a pocket reverse or another card changes the preview, not the revision.
Pocket guides produce two A5 faces; print actual size, duplex, flipping on the
long edge. Field-card exports contain all stations even when one is previewed.

## Open and move projects

Open a Umap `project.zip`, or select the folder containing `recipe.json`, its
snapshot and reference images. The browser uploads the selected files and relative
names; it does not send unrestricted paths from the computer. A standalone recipe
can open only when it does not depend on missing sidecars. Existing v1 recipes
remain supported.

CSV imports accept UTF-8, English/Turkish column names and at most twelve places.
Photo paths are relative to the selected CSV/folder; choose the referenced files
alongside it. JPEG/PNG reference images are validated and pinned into the project.
The current photo limit is 20 MiB / 40 megapixels and the CSV limit is 128 KiB.
ZIP uploads are limited to 512 MiB; expansion and member counts are bounded before
any project is published. A failed import leaves the existing map untouched.

Exported ZIPs include the snapshot, recipe, photographs, notices and fonts needed
for offline reproduction. A design/style edit reuses its pinned map data. A
covered area change can reuse that snapshot; an expanded uncovered frame requires
explicit data refresh. Public source availability is relevant only to acquisition
and refresh, not later offline design edits.

## Online downloads and recovery

The bundled Kadıköy examples already contain verified map data. Your own new area
first requires a successful online acquisition. If it fails, Studio keeps the
recipe and unfinished draft, shows **Map data could not be downloaded** and offers
**Retry map data download**. Reopening the project preserves that missing-data
state and retry action. A preview appears only after data is available; selecting
a place-search result alone does not establish that the map was downloaded.
Retrying an initially failed acquisition uses the preserved recipe. A failed
refresh leaves the earlier saved revision, snapshot and exports intact.

The built-in Overpass profile starts with
`https://overpass-api.de/api/interpreter`. On transport unavailability or HTTP
502/503/504 it can make one attempt against
`https://overpass.private.coffee/api/interpreter`, within the same acquisition
deadline and byte budget. The actual successful endpoint and failed attempts are
recorded in source provenance. Incomplete, invalid or oversized map data is
rejected rather than replaced by another response. An explicitly configured custom
Overpass endpoint keeps its own retry policy and never switches to this public
replica. This failover applies to the built-in Overpass pair; Photon location
search and Overture ocean acquisition remain separate. OSM API is not an
automatic acquisition fallback in the product.

**Development observation, 7 November 2026:** the original live job failed with
HTTP 502 from the primary Overpass endpoint. Later primary and trusted-replica
requests timed out before receiving HTTP headers. Photon and OSM API HTTPS checks
returned 200, so these observations do not describe a complete loss of internet
connectivity.

Later that day, **Retry map data download** in the frozen Windows application
successfully ran the normal acquisition/worker/render pipeline for the original
Kadıköy project. Job `job_49d0380dd1644277a86f2532278ebe9b` took **172.7 seconds**
and advanced revision **1 → 2**, producing **2,874 features** with no diagnostics.
The successful source was the primary
`https://overpass-api.de/api/interpreter`; no replica was needed for that job.
OSM's recorded data timestamp is `2026-11-07T13:27:21Z`, and the requested Overture
ocean source used release `2026-10-21.0` with `include_ocean=true`. This was a fresh
product acquisition, independent of the separately prepared manual recovery ZIP.
The development receipt is `.cache/desktop-live-retry.json`. This records one
successful live run after transient failures; it is separate from offline tests
and the still-pending manual release acceptance.

## Local session and files

The URL fragment initializes a private local session and is cleared after login.
Mutations require the session token and same-origin request. Host checks and a
SameSite/HttpOnly cookie protect local file operations. Keep the server on its
loopback binding. The package does not provide remote hosting or shared workspaces.

Only authenticated artifact IDs can be downloaded. PNG is used for preview;
exported SVG is downloaded as a file. Uploaded SVG is never executed in the page.
ZIP member paths, duplicate names, symlinks and external recipe references are
validated; a project cannot import arbitrary files outside its upload area.

## Reproduce the Windows build

From a matching source checkout on 64-bit Windows:

```powershell
uv sync --frozen --extra studio --dev
uv pip install --python .venv\Scripts\python.exe -r packaging\windows\requirements-build.txt
uv run --no-sync python scripts\build_windows.py --dist-dir dist\v0.5.0
```

`requirements-build.txt` pins PyInstaller 6.22.3 and
pyinstaller-hooks-contrib 2026.9. The output is the portable directory
`dist\v0.5.0\UmapStudio` and the versioned Windows ZIP. The build includes Python and
native dependencies, package metadata, source files required by implementation
hashes, map examples, fonts and Studio assets.

The default build checks the frozen EXE with Python removed from `PATH`: all five
example previews, the pocket reverse and full 4K PNG/SVG/PDF/project-ZIP export.
The bundle contains `self-test.json` and a SHA-256 `build-manifest.json`.
The executable is built with a console-capable bootloader hidden on desktop
startup so its isolated render workers retain their piped stdin. No machine-wide
Python installation, registry change or frontend build is required to run it.

## Acceptance

To check the saved-region flow in a delivered Windows ZIP, extract it, then run
this test from a checkout with the browser development group and its Chromium
installed. Supply the actual path to the extracted executable.

```powershell
uv run --no-sync pytest tests/browser -m browser -k saved_region --studio-exe "C:\maps\UmapStudio\UmapStudio.exe"
```

The test runs two fresh workspaces with Python removed from the app's PATH,
rejects provider HTTP through a local proxy, checks the two-page A5 PDF and
opens the exported ZIP in the second workspace. In source mode the same test
also blocks and records external socket and DNS attempts in the server and its
workers. Chromium permits only requests to the local test workspaces.

Core, HTTP and installed-package checks run on the existing nine OS/Python
configurations. Ubuntu and Windows Chromium acceptance runs against the same
canonical wheel. Real Inkscape editing, three new users and three benchmark runs
on a physical 4-core/16-GB device are required for stable 0.4.0. See
[acceptance](release-acceptance.md), [validation](validation.md) and
[publishing](publishing.md) for actual status and exact-package promotion.
