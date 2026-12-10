"""The single map production pipeline used by Python, CLI and MCP."""

from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock
from pydantic import ValidationError

from .errors import UmapError
from .geometry import PreparedGeometry, compute_extent, prepare_geometry
from .models import (
    AreaSpec,
    Artifact,
    Dataset,
    Diagnostic,
    Feature,
    MapSpec,
    RenderResult,
    validate_spec,
)
from .places import read_places_csv, store_photo
from .storage import atomic_json, cache_root, digest, file_hash

_RENDER_LOCK = threading.RLock()


def _snapshot_id(dataset: Dataset) -> str:
    return digest(dataset.model_dump(mode="json"))


def _source_profile(spec: MapSpec) -> dict:
    return {
        k: getattr(spec.source, k)
        for k in ("overpass_url", "overture_catalog_url", "include_ocean")
    }


def _check_snapshot_sources(path: Path, data: Dataset, spec: MapSpec):
    envelope = json.loads(path.read_text(encoding="utf-8"))
    profile = envelope.get("source_profile")
    if profile is not None and not isinstance(profile, dict):
        raise UmapError("SNAPSHOT_INVALID", "Invalid snapshot source profile")
    if profile is None and any(s.get("provider") == "overpass" for s in data.sources):
        profile = {"include_ocean": any(s.get("provider") == "overture" for s in data.sources)}
        for source in data.sources:
            key = {"overpass": "overpass_url", "overture": "overture_catalog_url"}.get(
                source.get("provider")
            )
            if key and source.get("endpoint"):
                profile[key] = source["endpoint"]
    if profile and any(
        getattr(spec.source, key) != value
        for key, value in profile.items()
        if key in _source_profile(spec)
    ):
        raise UmapError(
            "SNAPSHOT_SOURCES",
            "The requested providers differ from the pinned snapshot; refresh data explicitly",
        )


def load_snapshot(path: Path) -> tuple[Dataset, str]:
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(envelope, dict) or envelope.get("schema_version") != "1":
            raise UmapError("SNAPSHOT_VERSION", "Unsupported snapshot schema")
        data = Dataset.model_validate(envelope["dataset"])
        identity = _snapshot_id(data)
        if envelope.get("dataset_id") != identity:
            raise UmapError("SNAPSHOT_INTEGRITY", "Snapshot content hash does not match")
        return data, identity
    except UmapError:
        raise
    except (OSError, ValueError, KeyError) as exc:
        raise UmapError(
            "SNAPSHOT_INVALID",
            "Unable to read dataset snapshot",
            {"path": str(path), "reason": str(exc)},
        ) from exc


def check_snapshot_frame(path: Path, data: Dataset, spec: MapSpec, bbox):
    _check_snapshot_sources(path, data, spec)
    w, s, e, n = data.bbox
    qw, qs, qe, qn = bbox
    eps = 1e-7
    if qw < w - eps or qs < s - eps or qe > e + eps or qn > n + eps:
        raise UmapError("SNAPSHOT_EXTENT", "Snapshot does not cover the requested map extent")


def _get_data(spec: MapSpec, bbox, cache: Path, refresh: bool) -> tuple[Dataset, str]:
    if spec.source.snapshot and not refresh:
        data, identity = load_snapshot(Path(spec.source.snapshot))
        check_snapshot_frame(Path(spec.source.snapshot), data, spec, bbox)
        return data, identity
    key = digest(
        {
            "bbox": [round(x, 9) for x in bbox],
            "overpass": spec.source.overpass_url,
            "overture": spec.source.overture_catalog_url,
            "ocean": spec.source.include_ocean,
            "normalizer": "1",
        }
    )
    index = cache / "queries" / f"{key}.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(index) + ".lock", timeout=spec.limits.acquisition_seconds):
        if not refresh and index.exists():
            entry = json.loads(index.read_text(encoding="utf-8"))
            saved = cache / "snapshots" / f"{entry['dataset_id']}.json"
            if saved.exists() and (spec.source.offline or time.time() - entry["saved_at"] < 86400):
                return load_snapshot(saved)
        if spec.source.offline:
            raise UmapError("OFFLINE_DATA_MISSING", "No saved data covers this map")
        from .sources import acquire

        data = acquire(spec, bbox, cache_dir=cache)
        if len(data.features) > spec.limits.max_features:
            raise UmapError("FEATURE_LIMIT", "The source contains too many features")
        ids = [(f.layer, f.id) for f in data.features]
        if len(set(ids)) != len(ids):
            raise UmapError("DUPLICATE_FEATURE_ID", "Source returned duplicate feature identities")
        data = data.model_copy(
            update={"features": sorted(data.features, key=lambda f: (f.layer, f.id))}
        )
        identity = _snapshot_id(data)
        atomic_json(
            cache / "snapshots" / f"{identity}.json",
            {
                "schema_version": "1",
                "dataset_id": identity,
                "source_profile": _source_profile(spec),
                "dataset": data.model_dump(mode="json"),
            },
        )
        atomic_json(index, {"dataset_id": identity, "saved_at": time.time()})
        return data, identity


def _prepared(data: Dataset, identity: str, spec: MapSpec, extent, cache: Path):
    key = digest(
        {
            "dataset": identity,
            "crs": extent.crs,
            "bounds": extent.bounds,
            "policy": spec.geometry_policy,
            "geometry_version": file_hash(Path(__file__).with_name("geometry.py")),
            "shapely": importlib.metadata.version("shapely"),
            "pyproj": importlib.metadata.version("pyproj"),
        }
    )
    target = cache / "geometry" / f"{key}.json"
    if target.exists():
        try:
            value = json.loads(target.read_text(encoding="utf-8"))
            return PreparedGeometry(
                [Feature.model_validate(f) for f in value["features"]],
                extent.crs,
                extent.bounds,
                extent.scale_denominator,
                [Diagnostic.model_validate(d) for d in value["diagnostics"]],
                extent.projection_distortion,
            )
        except (ValueError, KeyError, OSError):
            pass  # Derived cache is disposable; the verified snapshot is authoritative.
    result = prepare_geometry(data, spec, extent)
    atomic_json(
        target,
        {
            "features": [f.model_dump(mode="json") for f in result.features],
            "diagnostics": [d.model_dump(mode="json") for d in result.diagnostics],
        },
    )
    return result


def _artifact(path: Path, mime: str, view=None) -> Artifact:
    return Artifact(
        path=str(path.resolve()),
        mime_type=mime,
        sha256=file_hash(path),
        size_bytes=path.stat().st_size,
        view=view,
    )


def _resolve(spec: MapSpec, cache: Path) -> MapSpec:
    if spec.area.place:
        if spec.source.offline:
            raise UmapError("OFFLINE_LOCATION", "Use a saved recipe or coordinates when offline")
        from .sources import find_locations

        candidates = find_locations(
            spec.area.place, cache_dir=cache, endpoint=spec.source.photon_url
        )
        if not candidates:
            raise UmapError("LOCATION_NOT_FOUND", "No place matched the query")
        if len(candidates) != 1:
            raise UmapError(
                "AMBIGUOUS_LOCATION",
                "Choose a location candidate and use its coordinates",
                {"candidates": candidates},
            )
        spec = spec.model_copy(
            update={
                "area": AreaSpec(
                    center=candidates[0]["center"], scale_denominator=spec.area.scale_denominator
                )
            }
        )
    return spec


def _input_spec(spec, places_csv=None) -> MapSpec:
    """Resolve local recipe assets once, without mutating the caller's model."""
    base = Path(spec).resolve().parent if isinstance(spec, (str, Path)) else Path.cwd()
    if places_csv is not None:
        if isinstance(spec, (str, Path)):
            spec = json.loads(Path(spec).read_text(encoding="utf-8"))
        elif isinstance(spec, MapSpec):
            spec = spec.model_dump()
        spec = {**spec, "places": read_places_csv(places_csv)}
    checked = validate_spec(spec)
    if checked.source.snapshot:
        checked.source.snapshot = str((base / checked.source.snapshot).resolve())
    for place in checked.places:
        if place.reference_photo:
            place.reference_photo = str((base / place.reference_photo).resolve())
    return checked


def _progress(callback, stage, current=0, total=1):
    if callback is not None:
        callback({"stage": stage, "current": current, "total": total})


def _compose_pages(prepared, spec, descriptors):
    """Select a logical page before composing any of its sibling pages."""
    from .scene import compile_scene

    if spec.page.layout not in ("pocket", "field_cards"):
        return [(descriptor, compile_scene(prepared, spec, descriptor["view"]))
                for descriptor in descriptors]
    from .fieldwork import print_pages
    from .preview import page_descriptors

    selected = descriptors[0]["page_id"] if len(descriptors) == 1 else None
    base = compile_scene(prepared, spec, "general", page_only=selected == "pocket-back")
    pages = print_pages(base, prepared, spec, page_id=selected)
    by_view = {descriptor["view"]: descriptor for descriptor in page_descriptors(spec)}
    return [(by_view[page.view], page) for page in pages]


def _cached_render(pages, spec, output, cache, versions, engine, font_hash, *,
                   print_name=None, page_ids=None, progress_callback=None):
    """Hash-verified delivery cache shared by ordinary and multi-page layouts."""
    from .renderer import render_print_pages, render_scene

    photos = {page.image.path: file_hash(output / page.image.path)
              for page in pages if page.image}
    render_key = digest({
        "pages": [(page.view, page.semantic_hash()) for page in pages],
        "page_ids": page_ids, "print_name": print_name, "photos": photos,
        "formats": spec.formats, "dpi": spec.page.dpi, "png_dpi": spec.page.png_dpi,
        "text_mode": spec.page.text_mode, "versions": versions,
        "font": font_hash, "engine": engine,
    })
    if print_name:
        expected = {f"{page.view}.{fmt}" for page in pages for fmt in spec.formats if fmt != "pdf"}
        if "pdf" in spec.formats:
            expected.add(f"{print_name}.pdf")
    else:
        expected = {f"{pages[0].view}.{fmt}" for fmt in spec.formats}
    cached = cache / "renders" / render_key
    cached.parent.mkdir(parents=True, exist_ok=True)
    index = cached / "artifacts.json"
    with FileLock(str(cached) + ".lock"):
        if index.is_file():
            try:
                entries = json.loads(index.read_text(encoding="utf-8"))
                if (len(entries) == len(expected)
                        and {entry["name"] for entry in entries} == expected
                        and all((cached / entry["name"]).is_file()
                                and file_hash(cached / entry["name"]) == entry["sha256"]
                                for entry in entries)):
                    artifacts = []
                    for entry in entries:
                        path = output / entry["name"]
                        shutil.copyfile(cached / entry["name"], path)
                        artifacts.append(_artifact(path, entry["mime_type"], entry.get("view")))
                    _progress(progress_callback, "rendering", len(pages), len(pages))
                    return artifacts
            except (OSError, TypeError, ValueError, KeyError):
                pass  # Derived cache is disposable; never trust an incomplete entry.
        _progress(progress_callback, "rendering", 0, len(pages))
        if print_name:
            artifacts = render_print_pages(pages, spec, output, print_name,
                                           progress_callback=progress_callback)
        else:
            artifacts = render_scene(pages[0], spec, output)
            _progress(progress_callback, "rendering", 1, 1)
        cached.mkdir(parents=True, exist_ok=True)
        entries = []
        for artifact in artifacts:
            path = Path(artifact.path)
            shutil.copyfile(path, cached / path.name)
            entries.append({"name": path.name, "sha256": artifact.sha256,
                            "mime_type": artifact.mime_type, "view": artifact.view})
        atomic_json(index, entries)
        return artifacts


def _validation_issue(exc, spec=None, field_path=None):
    issue = {"code": exc.code, "message": exc.message, "severity": "error"}
    identifier = exc.details.get("id", "")
    place_id = exc.details.get("place_id")
    if spec is not None and not place_id:
        from .scene import stable_id

        place_id = next((place.id for place in spec.places
                         if identifier == stable_id(place.id, "place-label")), None)
        parts = str(identifier).split("-")
        if (place_id is None and len(parts) >= 3 and parts[0] in ("place", "note")
                and parts[1].isdigit() and 1 <= int(parts[1]) <= len(spec.places)):
            place_id = spec.places[int(parts[1])-1].id
    if place_id:
        issue["place_id"] = place_id
        index = next((i for i, place in enumerate(spec.places) if place.id == place_id), None)
        if index is not None:
            field = ("coordinates" if exc.code == "PLACE_OUTSIDE_MAP" else
                     "note" if str(identifier).startswith("note-") or "note" in exc.message.lower()
                     else "label")
            field_path = f"places.{index}.{field}"
    elif identifier in ("title", "subtitle"):
        field_path = identifier
    elif exc.code in ("SNAPSHOT_EXTENT", "SNAPSHOT_COVERAGE", "AREA_LIMIT", "UNSUPPORTED_EXTENT"):
        field_path = "area"
    elif exc.code == "TEXT_OVERFLOW" and field_path is None:
        field_path = "places" if spec is not None and spec.places else "page"
    if field_path is not None:
        issue["field_path"] = field_path
    return issue


def validate_project(spec, *, places_csv=None) -> dict:
    """Preflight local inputs and the shared scenes without acquisition or publication."""
    from PIL import Image

    from .preview import page_descriptors
    from .styles import validate_style

    issues = []
    pages = []
    needs_data = False
    try:
        checked = _input_spec(spec, places_csv)
    except ValidationError as exc:
        for error in exc.errors():
            raw = error.get("input")
            if (not error["loc"] and "Field cards require" in error["msg"]
                    and isinstance(raw, dict)):
                places = raw.get("places", [])
                if not places:
                    issues.append({"code": "INVALID_INPUT", "message": error["msg"],
                                   "severity": "error", "field_path": "places"})
                    continue
                for index, place in enumerate(places):
                    if not isinstance(place, dict):
                        continue
                    for field in ("bearing", "reference_photo"):
                        if place.get(field) is None or place.get(field) == "":
                            issues.append({"code": "INVALID_INPUT",
                                           "message": f"Camera station requires {field}",
                                           "severity": "error",
                                           "field_path": f"places.{index}.{field}",
                                           "place_id": place.get("id", "")})
                continue
            issue = {"code": "INVALID_INPUT", "message": error["msg"], "severity": "error"}
            if error["loc"]:
                issue["field_path"] = ".".join(map(str, error["loc"]))
            issues.append(issue)
        return {"valid": False, "issues": issues, "needs_data": False, "pages": []}
    except (UmapError, OSError, ValueError) as exc:
        error = exc if isinstance(exc, UmapError) else UmapError("INVALID_INPUT", str(exc))
        return {"valid": False, "issues": [_validation_issue(error)],
                "needs_data": False, "pages": []}
    pages = page_descriptors(checked)
    try:
        validate_style(checked.style)
    except UmapError as exc:
        issues.append(_validation_issue(exc, checked, "style"))
        return {"valid": False, "issues": issues, "needs_data": False, "pages": pages}
    for index, place in enumerate(checked.places):
        if not place.reference_photo:
            continue
        try:
            source = Path(place.reference_photo)
            if not source.is_file() or source.stat().st_size > 20 * 1024**2:
                raise ValueError("Expected a local image of at most 20 MiB")
            with Image.open(source, formats=("JPEG", "PNG")) as photo:
                if photo.width * photo.height > 40_000_000:
                    raise ValueError("Reference photograph exceeds 40 megapixels")
                photo.load()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            issues.append({"code": "INVALID_REFERENCE_PHOTO", "message": str(exc),
                           "severity": "error", "field_path": f"places.{index}.reference_photo",
                           "place_id": place.id})
    needs_data = not bool(checked.source.snapshot)
    if checked.area.place:
        issues.append({"code": "LOCATION_SELECTION_REQUIRED", "severity": "error",
                       "message": "Choose location coordinates before validating the map",
                       "field_path": "area"})
        return {"valid": False, "issues": issues, "needs_data": needs_data, "pages": pages}
    try:
        extent = compute_extent(checked)
        if checked.source.snapshot:
            data, _ = load_snapshot(Path(checked.source.snapshot))
            _check_snapshot_sources(Path(checked.source.snapshot), data, checked)
            w, s, e, n = data.bbox
            qw, qs, qe, qn = extent.bbox
            if qw < w-1e-7 or qs < s-1e-7 or qe > e+1e-7 or qn > n+1e-7:
                raise UmapError("SNAPSHOT_COVERAGE", "Saved data does not cover this map extent")
            if len(data.features) > checked.limits.max_features:
                raise UmapError("FEATURE_LIMIT", "The dataset exceeds the requested feature budget")
            identities = [(feature.layer, feature.id) for feature in data.features]
            if len(set(identities)) != len(identities):
                raise UmapError("DUPLICATE_FEATURE_ID", "Dataset contains duplicate feature identities")
            prepared = prepare_geometry(data, checked, extent)
        else:
            prepared = PreparedGeometry([], extent.crs, extent.bounds, extent.scale_denominator,
                                        [], extent.projection_distortion)
            issues.append({"code": "DATA_REQUIRED", "message": "Map data is needed before export",
                           "severity": "error" if checked.source.offline else "info",
                           "field_path": "source"})
        issues.extend({"code": item.code, "message": item.message, "severity": item.severity}
                      for item in prepared.diagnostics)
        for descriptor in pages:
            try:
                composed = _compose_pages(prepared, checked, [descriptor])
                for _, page in composed:
                    issues.extend({"code": item.code, "message": item.message,
                                   "severity": item.severity} for item in page.diagnostics)
            except UmapError as exc:
                issues.append(_validation_issue(exc, checked))
    except UmapError as exc:
        issues.append(_validation_issue(exc, checked))
    issues = list({digest(issue): issue for issue in issues}.values())
    return {"valid": not any(issue["severity"] == "error" for issue in issues),
            "issues": issues, "needs_data": needs_data, "pages": pages}


def _render_impl(
    spec: MapSpec | dict | str | Path, *, output_dir="outputs", refresh=False, places_csv=None,
    render_options=None, progress_callback=None,
) -> RenderResult:
    """Render a recipe to a new atomic output directory; refreshing is an explicit service action."""
    started = time.perf_counter()
    _progress(progress_callback, "validation")
    spec = _input_spec(spec, places_csv)
    from .preview import delivery_spec, page_descriptors, page_metadata, selected_pages
    from .styles import validate_style

    validate_style(spec.style)
    options, descriptors = selected_pages(spec, render_options)
    output_spec = delivery_spec(spec, options)
    if refresh:
        spec = spec.model_copy(
            update={"source": spec.source.model_copy(update={"snapshot": None, "offline": False})}
        )
    cache = cache_root()
    spec = _resolve(spec, cache)
    extent = compute_extent(spec)
    _progress(progress_callback, "acquisition")
    data, identity = _get_data(spec, extent.bbox, cache, refresh)
    if len(data.features) > spec.limits.max_features:
        raise UmapError("FEATURE_LIMIT", "The dataset exceeds the requested feature budget")
    ids = [(f.layer, f.id) for f in data.features]
    if len(set(ids)) != len(ids):
        raise UmapError("DUPLICATE_FEATURE_ID", "Dataset contains duplicate feature identities")
    _progress(progress_callback, "geometry")
    prepared = _prepared(data, identity, spec, extent, cache)
    if any(d.severity == "error" for d in prepared.diagnostics):
        raise UmapError(
            "INCOMPLETE_DATA",
            "Cannot export a dataset with unresolved errors",
            {"diagnostics": [d.model_dump() for d in prepared.diagnostics]},
        )
    from .scene import FONT_PATH

    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    render_id = uuid.uuid4().hex
    staging = output / f".{render_id}.tmp"
    destination = output / render_id
    staging.mkdir()
    diagnostics = list(prepared.diagnostics)
    artifacts = []
    hashes = {}
    versions = {
        name: importlib.metadata.version(name)
        for name in ["umap-art", "shapely", "pyproj", "matplotlib", "osmium", "pyarrow",
                     "pydantic", "pillow", "numpy"]
    }
    engine = digest(
        {
            name: file_hash(Path(__file__).with_name(name))
            for name in ("renderer.py", "scene.py", "styles.py", "layout.py", "fieldwork.py",
                         "preview.py", "places.py")
        }
    )
    font_hash = digest({path.name: file_hash(path) for path in FONT_PATH.parent.glob("*.ttf")})
    try:
        pinned_photos = {}
        for place in spec.places:
            if place.reference_photo:
                source = place.reference_photo
                if source not in pinned_photos:
                    photo = store_photo(Path(source), staging / "photos")
                    pinned_photos[source] = photo.relative_to(staging).as_posix()
                place.reference_photo = pinned_photos[source]
        # Delivery settings and portable asset names belong to different layers:
        # the saved recipe always retains the canonical page and export defaults.
        output_spec.places = [place.model_copy(deep=True) for place in spec.places]
        output_spec.area = spec.area.model_copy(deep=True)
        _progress(progress_callback, "composition", 0, len(descriptors))
        composed = _compose_pages(prepared, output_spec, descriptors)
        for _, page in composed:
            hashes[page.view] = page.semantic_hash()
            diagnostics.extend(page.diagnostics)
        _progress(progress_callback, "composition", len(composed), len(composed))
        if spec.page.layout in ("pocket", "field_cards"):
            name = "pocket-guide" if spec.page.layout == "pocket" else "field-cards"
            artifacts.extend(_cached_render(
                [page for _, page in composed], output_spec, staging, cache, versions, engine,
                font_hash, print_name=name,
                page_ids=[descriptor["page_id"] for descriptor, _ in composed],
                progress_callback=progress_callback,
            ))
        else:
            for descriptor, page in composed:
                artifacts.extend(_cached_render(
                    [page], output_spec, staging, cache, versions, engine, font_hash,
                    page_ids=[descriptor["page_id"]], progress_callback=progress_callback,
                ))
        if options["profile"] == "preview":
            descriptor, page = composed[0]
            atomic_json(staging / "preview.json", {
                "schema_version": "1", "pages": page_descriptors(spec),
                "active_page_id": descriptor["page_id"],
                "page": page_metadata(descriptor, page, prepared, output_spec),
            })
            artifacts.append(_artifact(staging / "preview.json", "application/json"))
        _progress(progress_callback, "packaging")
        diagnostics = list({digest(d.model_dump()): d for d in diagnostics}.values())
        if options["profile"] == "preview" and spec.source.snapshot and not refresh:
            # The input has already passed load_snapshot's integrity check. Avoid
            # repeatedly serializing a large pinned dataset for tiny previews.
            shutil.copyfile(spec.source.snapshot, staging / "snapshot.json")
        else:
            atomic_json(staging / "snapshot.json", {
                "schema_version": "1", "dataset_id": identity,
                "source_profile": _source_profile(spec), "dataset": data.model_dump(mode="json"),
            })
        recipe = spec.model_dump(mode="json")
        recipe["source"]["snapshot"] = "snapshot.json"
        recipe["source"]["offline"] = True
        atomic_json(staging / "recipe.json", recipe)
        assets = Path(__file__).parent / "assets"
        if assets.exists():
            shutil.copytree(assets, staging / "assets")
        notices = "Umap code: MIT. Geographic data retains its original license.\nOpenStreetMap contributors: https://www.openstreetmap.org/copyright\nOverture Maps: https://docs.overturemaps.org/attribution/\nSee snapshot.json for per-source provenance and assets/ for font licenses.\n"
        (staging / "DATA-LICENSES.txt").write_text(notices, encoding="utf-8")
        artifacts.extend(
            [
                _artifact(staging / "snapshot.json", "application/json"),
                _artifact(staging / "recipe.json", "application/json"),
            ]
        )
        manifest = {
            "schema_version": "1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dataset_id": identity,
            "scene_hashes": hashes,
            "sources": data.sources,
            "coverage": data.coverage,
            "crs": extent.crs,
            "bounds": extent.bounds,
            "scale_denominator": extent.scale_denominator,
            "projection_distortion": extent.projection_distortion,
            "page": output_spec.page.model_dump(),
            "style": spec.style.model_dump(mode="json"),
            "places": [place.model_dump(mode="json") for place in spec.places],
            "title": spec.title,
            "subtitle": spec.subtitle,
            "versions": versions,
            "elapsed_seconds": time.perf_counter() - started,
            "diagnostics": [d.model_dump() for d in diagnostics],
            "artifacts": [{**a.model_dump(), "path": Path(a.path).name} for a in artifacts],
            "fonts": [
                {"path": str(p.relative_to(staging)).replace("\\", "/"), "sha256": file_hash(p)}
                for p in sorted((staging / "assets").rglob("*.ttf"))
            ]
            if (staging / "assets").exists()
            else [],
        }
        atomic_json(staging / "manifest.json", manifest)
        artifacts.append(_artifact(staging / "manifest.json", "application/json"))
        if output_spec.bundle:
            with zipfile.ZipFile(
                staging / "project.zip", "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                for p in sorted(staging.rglob("*")):
                    if p.is_file() and p.name != "project.zip":
                        archive.write(p, p.relative_to(staging))
            artifacts.append(_artifact(staging / "project.zip", "application/zip"))
        os.replace(staging, destination)
        _progress(progress_callback, "complete", 1, 1)
        return RenderResult(
            artifacts=[
                a.model_copy(update={"path": str(destination / Path(a.path).name)})
                for a in artifacts
            ],
            manifest_path=str(destination / "manifest.json"),
            recipe_path=str(destination / "recipe.json"),
            snapshot_path=str(destination / "snapshot.json"),
            dataset_id=identity,
            scene_hashes=hashes,
            diagnostics=diagnostics,
        )
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def render(
    spec: MapSpec | dict | str | Path, *, output_dir="outputs", refresh=False, places_csv=None,
    render_options=None, progress_callback=None,
) -> RenderResult:
    """Render atomically, serializing Matplotlib's process-global state.

    MCP runs each job in a separate owned process. Python callers may use their own
    processes; simultaneous calls within one process are deliberately serialized.
    """
    with _RENDER_LOCK:
        return _render_impl(spec, output_dir=output_dir, refresh=refresh, places_csv=places_csv,
                            render_options=render_options, progress_callback=progress_callback)
