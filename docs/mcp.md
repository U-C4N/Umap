# Local MCP workflow

Install `.[mcp]` and launch `umap-art mcp --workspace <absolute-directory>` from
the installed Python environment. The official SDK v2 runs the stdio transport.
This server has no LLM provider dependency and needs no model API key.
Studio is an independent optional adapter. A workspace has one active owner;
stop Studio before opening that workspace in MCP, or choose a separate workspace.

| Tool | Contract |
|---|---|
| `find_map_location` | Query and optional country code → up to five persisted candidates |
| `list_styles` | Six themes, paint/style fields, layouts, poster fields and the twelve-place limit |
| `create_map` | Recipe plus optional candidate ID, request ID and `places_csv` workspace path → map/revision/job IDs |
| `inspect_map` | Current recipe, history, pinned data, jobs, artifacts and diagnostics |
| `edit_map` | `map_id`, `base_revision`, targeted `changes` or `restore_revision` |
| `refresh_map_data` | Optional editable `changes`; fetch the resulting extent and commit only if the base revision still matches |
| `render_map` | Render a chosen revision; optional formats or small preview |
| `get_job` | State, error, results and artifact identities |
| `cancel_job` | Cancel queued/running work without removing older outputs |
| `get_artifact` | Metadata, local path and optional native PNG preview |

## Typical interaction

For an A5 guide or camera cards, set `page.size="A5"`, `page.orientation="portrait"`
and `page.layout="pocket"` or `"field_cards"`. CSV and reference photographs must
be inside the workspace. Imported places and photographs are pinned for later edits.

1. Find a location and choose the correct context. A raw `area.place` is not accepted
   by `create_map`; select a returned `candidate_id` or provide coordinates/bbox.
2. Create the map. Poll `get_job` until a terminal state.
3. Inspect it and note `revision`.
4. Edit `{"style":{"layers":{"roads":{"stroke":"#B34A44"}}}}`, passing that
   `base_revision`. The response includes a structural before/after diff and a
   preview job.
5. Restore an earlier revision using `restore_revision`, or export the current
   revision with `render_map`.

Updates commit a new revision immediately; preview is not an extra user-approval
gate. A failed preview leaves the revision and previous outputs inspectable. Source
data refresh is a separate operation. Conflicts return `REVISION_CONFLICT` instead
of silently overwriting another edit. Optional `request_id` values deduplicate
repeated mutation requests; reusing an ID with different arguments is an error.

## Personalize a poster

Set `page.layout` to `poster` or `guide`, and use `views: ["general"]`. Add up to
twelve `places`, each with a stable `id`, `label` and `[longitude, latitude]`
`coordinates`. Choose coordinates yourself or use an explicitly selected
`find_map_location` candidate's `center`. Rendering never resolves place names.

`edit_map` accepts `places` in addition to title/subtitle/language/page/style/views.
Nested objects merge; arrays replace the entire array. To remove all places, send
`changes={"places": []}`. To reorder or remove one, send the complete desired list.
`inspect_map` exposes the saved list and diagnostics. A failed render keeps the
new revision inspectable and leaves previously delivered files intact.

The fixed directory band means changes to places, colours or text reuse pinned
data without network calls. If a new page or layout extends beyond the snapshot,
`edit_map` returns `SNAPSHOT_COVERAGE` without creating a revision. Explicitly call
`refresh_map_data` with the current `base_revision` and the intended changes, e.g.:

```json
{"page": {"size": "A3", "layout": "guide"}, "title": "Yeni Kadıköy rehberim"}
```

This is the `changes` argument, not a full tool call. The refresh accepts the same
editable fields as `edit_map`; arbitrary provider URLs and snapshot paths remain
forbidden. The refresh job commits exactly one revision after success. Failure,
cancellation or a conflicting edit retains the existing recipe and dataset.
Omitting `changes` preserves the previous refresh behavior. Request deduplication
includes supplied changes.

## Jobs and files

There is one active worker and at most four queued jobs per workspace. State:
`queued → running → succeeded/failed/cancelled/interrupted`, with `cancelling`
while cancellation is requested. Runtime is bounded to 300 seconds. Each job owns
an isolated process. Parent-pipe EOF, cancellation and shutdown terminate owned
work; a reopened workspace marks unfinished jobs interrupted. One server process
owns a workspace at a time.

All model-supplied snapshot paths and output artifacts must remain within the
workspace after symlink/junction resolution. Provider endpoints are trusted startup
configuration (`--photon-url`, `--overpass-url`, `--overture-catalog-url`), not arbitrary
tool-selected URLs. Writes publish complete artifacts atomically; normal operations
never overwrite user files.

`get_artifact(include_preview=true)` returns a PNG preview at most 1024 pixels on
its long edge and below 1 MiB. Full files up to 16 MiB can be read at
`umap://artifacts/{artifact_id}`. Larger files remain available at their registered
local path with size/hash metadata; a resource read returns `ARTIFACT_TOO_LARGE`.
Larger files can also be read at `umap://artifact-chunks/{artifact_id}/{offset}`
with a byte offset starting at zero, advancing by the returned byte count until
the advertised size is reached. Each response is at most 1 MiB; concatenate the
decoded bytes and verify the artifact SHA-256. Metadata includes the URI template.
Clients differ in how they display local files. Saved maps and final artifacts
are not automatically deleted.

Remote HTTP, authentication, multiple tenants and standard MCP Tasks extension
support are outside this local server. The job IDs above belong to the application.
