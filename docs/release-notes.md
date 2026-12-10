# 0.5.0 — Umap Studio for Windows

The portable Windows x64 ZIP is available on the [GitHub release page](https://github.com/U-C4N/Umap/releases/tag/v0.5.0).

Studio can start an independent project with the geographic data from a saved
region. Select a region in the new-project wizard to use its center and scale,
choose a layout, and export offline. Source dates and bounds are shown before
creation. Earlier v1 projects enter the region list after import.

Studio opens in English and offers 13 interface languages. Switching the
interface preserves the current draft and the map's printed label language.
All language files are included in the application for offline use.

# 0.4.0 — local Studio candidate

- Portable Windows 10/11 x64 application: extract the whole application ZIP and
  open `UmapStudio.exe` (`dist\UmapStudio\UmapStudio.exe` in a built checkout).
  Bundled Python, native libraries, browser assets and fonts require no user
  Python installation, terminal activation or Node runtime. Keep `_internal`
  beside the EXE. Header quit stops the owned server; projects stay in user data.
- Optional `studio` extra and local browser editor; packaged JavaScript/CSS/fonts,
  with no Node runtime or build step for installation.
- Five existing output presets, map anchors and camera bearing controls, CSV/photo
  imports, themes and page settings through the shared rendering service.
- Persistent incomplete drafts and explicit Apply; one saved revision per apply,
  conflict handling, cancellation and active-page previews.
- Open portable ZIPs or selected project folders; export the selected saved
  revision at full quality with its pinned data and reference photos.
- Preserve the recipe/draft and a retry action after failed initial acquisition;
  failed refresh retains the earlier saved snapshot and outputs. The built-in
  Overpass profile has one bounded trusted replica for transport failures and
  HTTP 502/503/504; custom endpoints do not switch to public replicas.
- Reproducible Windows build script with pinned PyInstaller 6.22.3 and hooks
  2026.9, frozen-worker self-test and a bundled file-hash manifest. Automated
  checks cover five offline presets, the pocket reverse and full 4K/vector/ZIP
  output with Python removed from PATH.
- Required offline browser jobs on Ubuntu and Windows, expanded A5/4K fieldwork
  benchmarks, and strict schema-1 manual evidence for stable 0.4.0.

Stable publication is pending actual SVG editing acceptance, the three-user pilot
and physical reference-device benchmarks. None of those checks is claimed passed
by implementing the feature or running local automated tests. The final-version
candidate wheel/sdist are tested unpublished and promoted without rebuilding.
See the [Studio guide](studio.md) and [acceptance protocol](release-acceptance.md).

Live-service observation on 7 November 2026: the original primary Overpass job
returned HTTP 502, and later primary/replica requests timed out before HTTP
headers. A subsequent retry from the frozen Windows application's original
Kadıköy project successfully completed the normal live acquisition/worker/render
pipeline in **172.7 seconds**, advancing **revision 1 → 2** with **2,874 features**
and no diagnostics. That job used the primary Overpass endpoint (OSM timestamp
`2026-11-07T13:27:21Z`) plus Overture `2026-10-21.0` with ocean data enabled;
the separately prepared manual recovery ZIP was not used. The development receipt
is `.cache/desktop-live-retry.json`. This live result and the offline checks do not
replace manual release acceptance. [Download/recovery details](studio.md#online-downloads-and-recovery)
describe the transient failures, successful retry and exact failover scope.

# 0.3.0 — pocket guides and repeat photography

- Import up to twelve places from UTF-8 CSV, with row-specific validation.
- Crowded map numbers separate automatically. Leader lines mark the original locations.
- Posters, guides and atlas pages gain series identification, stronger type and
  map frames. All print layouts use Space Grotesk on a solid white background
  by default. Short directories use a horizontal index, and the architectural
  atlas has higher-contrast analytical layers. Standard PNGs export at 4K or larger.
- The A5 pocket guide pairs a map with a reverse-side directory and notes in one PDF.
- Aynı Kadraj produces one A5 field card per camera station. Cards carry a true
  bearing, mapped direction, coordinates, reference photograph and optional note.
  Referenced photographs travel with the portable project.

On 2 November 2026 the release owner chose to publish v0.3.0 without waiting for
manual acceptance results. The Inkscape edit/save/reopen check, three-user pilot
and physical 4-core, 16 GB benchmark checks are recorded as `waived`.

See the [earlier version comparison and examples](../README.md#earlier-changes-v020-to-v030).

# 0.2.0 — personal map posters

**Bir semt. Üç anlatım. Düzenlemeye devam edebileceğin tek proje.**

Release acceptance scope: on 23 October 2026 the owner waived the Inkscape
edit/save/reopen acceptance, the three-user pilot and the physical 4-core/16-GB
reference-device acceptance for this version. These are recorded as `waived`,
not `passed`. Inkscape was opened, but the editing acceptance was not completed;
the user pilot and physical reference-device test were not performed.
Automated CI, installed-package checks and exact artifact hash verification
remain required. Three additional development-machine benchmark runs produced
two passes and one failure; no reference-device timing guarantee is made.
See the [validation record](validation.md) for the measurements and candidate scope.

- `umap-art demo` creates a real Kadıköy poster and editable project after
  installation, without a repository checkout or network connection.
- `--preset guide` uses the same three example markers in a numbered guide;
  `--preset atlas` creates four separate architectural analysis pages. All use
  A4 portrait, 1:5000, 300 DPI, PNG/SVG/PDF and a portable project ZIP.
- Six themes, `--output`, machine-readable `--json`, and the equivalent
  `python -m umap_art demo` entry point. Each invocation preserves earlier output.
- Bundled, hash-verified source data includes acquisition dates and attribution.
  Example markers are illustrative, not verified venue recommendations.
- Four additional themes: minimal, blueprint, vintage and vector-only neon.
- Poster and guide layouts with fixed physical bands, adjustable title/subtitle
  sizes, text colour and marker accent colour.
- Up to twelve user-selected places, numbered in recipe order with editable SVG
  paths/text and a two-column directory. Stable IDs survive reordering.
- Explicit errors for out-of-frame points, text overflow and missing glyphs;
  diagnostics for overlapping or clipped markers. No automatic location search.
- Offline place/design edits reuse the source snapshot and projected geometry.
  Recipes, manifests and portable ZIPs carry the user selections.
- MCP place-list replacement, preview and undo; optional editable changes on
  `refresh_map_data`, committed only after successful acquisition without conflicts.
- Two runnable poster recipes, an offline gallery generator, six-theme gallery,
  output-level acceptance tests and installed-wheel poster verification.
- Reproducible real-data gallery, offline revision and moved-ZIP demonstrations.
- Fresh core installations, real installed MCP lifecycle tests with networking
  blocked in the server and workers, and source-distribution round-trip checks.
- `scripts/benchmark.py --check` writes its report and exits unsuccessfully if
  any measured performance target fails.
- Release evidence ties automated results and the owner's explicit manual-gate
  waivers to one successful main-branch CI run and its exact wheel/sdist hashes.
  Publishing transfers those tested files instead of rebuilding them, and rejects
  missing or expired artifacts.

Existing v1 recipes keep their classic default appearance. The additive fields
retain schema version `1`, but new recipes require Umap 0.2 or newer. Snapshot
format and the public `MapSpec` / `RenderResult` / `render` entry points are unchanged.
Poster/guide layouts require the general view. Analytical views use classic.

See [posters](posters.md), [API](api.md), [MCP](mcp.md),
[release acceptance](release-acceptance.md) and [validation](validation.md).
Final-candidate CI is pending at the time of this record. Local verification
does not claim that the final CI or public publication has completed; the manual
checks listed above were waived rather than passed.

# 0.1.0 — local release candidate

Umap creates editable, physically scaled city maps using keyless Photon,
OpenStreetMap/Overpass and Overture sources.

- Shared Python API, terminal commands and optional local MCP server.
- Architectural and city-poster themes, a general map and four aligned analytical
  pages, A3/A4 layouts, PNG, editable SVG and embedded-font vector PDF.
- Declarative style filters, stable feature IDs, UTM projection, courtyard holes,
  bridges/tunnels, explicit invalid-geometry repair and bounded data acquisition.
- Hash-verified snapshots, offline revisions, independent source/geometry/output
  caches, source manifests, font notices and portable reproduction archives.
- Ten MCP tools, persisted revisions, conflict/idempotence checks, one worker and
  four queued jobs, cancellation, restart recovery and bounded artifact resources.
- MIT code, packaged DejaVu Sans, English API documentation, Turkish quickstart,
  versioned schemas, binary-install checks and a nine-configuration CI matrix.

See [validation](validation.md) for measured results and outstanding publication
gates. Public data coverage and service availability are outside Umap's control.
The first release is RGB and local; remote MCP, a web editor, CMYK/PDF-X, routing,
3D and free-layout multi-map boards are deferred.
