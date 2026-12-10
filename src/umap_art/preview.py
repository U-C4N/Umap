"""Logical print pages and coordinate transforms shared by local interfaces.

The browser sends normalized positions on the complete page, measured from its
top-left. Projection and physical layout always remain the renderer's concern.
"""
from __future__ import annotations

import math

from pyproj import Geod, Transformer

from .errors import UmapError
from .models import MapSpec
from .scene import place_anchors, place_marker_positions


def page_descriptors(spec: MapSpec | dict) -> list[dict]:
    """List stable logical IDs while retaining the established output filenames."""
    if not isinstance(spec, MapSpec):
        spec = MapSpec.model_validate(spec)
    if spec.page.layout == "pocket":
        labels = ("Ön yüz", "Arka yüz") if spec.language == "tr" else ("Front", "Back")
        return [{"page_id": view, "view": view, "place_id": None, "label": label}
                for view, label in zip(("pocket-front", "pocket-back"), labels)]
    if spec.page.layout == "field_cards":
        return [{"page_id": f"field-card:{place.id}", "view": f"field-card-{n:02}",
                 "place_id": place.id, "label": place.label}
                for n, place in enumerate(spec.places, 1)]
    return [{"page_id": view, "view": view, "place_id": None, "label": view}
            for view in spec.views]


def selected_pages(spec: MapSpec, render_options: dict | None = None) -> tuple[dict, list[dict]]:
    """Validate internal delivery options without extending the recipe schema."""
    if render_options is None:
        options = {}
    elif isinstance(render_options, dict):
        options = dict(render_options)
    else:
        raise UmapError("INVALID_RENDER_OPTIONS", "Render options must be an object")
    if set(options) - {"profile", "page_id", "owner", "formats", "bundle", "all_pages"}:
        raise UmapError("INVALID_RENDER_OPTIONS", "Unknown render option")
    profile = options.get("profile", "full")
    if profile not in ("full", "preview"):
        raise UmapError("INVALID_RENDER_OPTIONS", "Profile must be full or preview")
    page_id = options.get("page_id")
    if page_id is not None and not isinstance(page_id, str):
        raise UmapError("INVALID_RENDER_OPTIONS", "page_id must be a string or null")
    if "bundle" in options and not isinstance(options["bundle"], bool):
        raise UmapError("INVALID_RENDER_OPTIONS", "bundle must be a boolean")
    if "all_pages" in options and not isinstance(options["all_pages"], bool):
        raise UmapError("INVALID_RENDER_OPTIONS", "all_pages must be a boolean")
    if "formats" in options:
        formats = options["formats"]
        if (not isinstance(formats, list) or not formats
                or any(not isinstance(fmt, str) or fmt not in ("png", "svg", "pdf")
                       for fmt in formats) or len(formats) != len(set(formats))):
            raise UmapError("INVALID_RENDER_OPTIONS", "formats must be unique PNG, SVG or PDF formats")
    descriptors = page_descriptors(spec)
    if profile == "full":
        if page_id is not None or options.get("all_pages"):
            raise UmapError("INVALID_RENDER_OPTIONS", "Full export includes every page")
        return options | {"profile": profile}, descriptors
    if options.get("all_pages"):
        if page_id is not None:
            raise UmapError("INVALID_RENDER_OPTIONS", "Use page_id or all_pages, exclusively")
        return options | {"profile": profile}, descriptors
    chosen = next((page for page in descriptors if page["page_id"] == page_id), None)
    if page_id is None:
        chosen = descriptors[0]
    if chosen is None:
        raise UmapError("PAGE_NOT_FOUND", "Unknown logical page", {"page_id": page_id})
    return options | {"profile": profile, "page_id": chosen["page_id"]}, [chosen]


def delivery_spec(spec: MapSpec, options: dict) -> MapSpec:
    """Make a disposable render specification; callers retain the canonical one."""
    result = spec.model_copy(deep=True)
    if options["profile"] == "preview":
        result.page.dpi = 72
        result.page.png_resolution = "print"
        result.formats = ["png"]
        result.bundle = False
    else:
        if "formats" in options:
            result.formats = options["formats"].copy()
        if "bundle" in options:
            result.bundle = options["bundle"]
    return result


def page_metadata(descriptor: dict, scene, prepared, spec: MapSpec) -> dict:
    """Describe the exact rendered map and the marker placement algorithm it used."""
    frame = None if descriptor["page_id"] == "pocket-back" else list(scene.frame)
    anchors, markers = {}, {}
    if frame is not None and spec.places:
        if spec.page.layout == "field_cards":
            places = [place for place in spec.places if place.id == descriptor["place_id"]]
            anchors = place_anchors(prepared, spec, places=places)
            markers = anchors
        elif spec.page.layout != "classic":
            anchors, markers = place_marker_positions(prepared, spec)
    north_vectors = {}
    if anchors:
        project = Transformer.from_crs("EPSG:4326", prepared.crs, always_xy=True)
        geod = Geod(ellps="WGS84")
        xmin, ymin, xmax, ymax = prepared.bounds
        sx, sy = frame[2]/(xmax-xmin), frame[3]/(ymax-ymin)
        for place in spec.places:
            if place.id in anchors:
                x, y = project.transform(*place.coordinates)
                north_x, north_y = project.transform(*geod.fwd(*place.coordinates, 0, 10)[:2])
                north_vectors[place.id] = [(north_x-x)*sx, (north_y-y)*sy]
    return {
        "page_id": descriptor["page_id"], "view": scene.view,
        "place_id": descriptor["place_id"],
        "page_width_pt": scene.width_pt, "page_height_pt": scene.height_pt,
        "map_frame_pt": frame, "projected_bounds": list(prepared.bounds),
        "crs": prepared.crs, "scale_denominator": scene.scale_denominator,
        "anchors": [{"place_id": place.id, "anchor_pt": list(anchors[place.id]),
                     "marker_pt": list(markers[place.id]),
                     "north_vector_pt": north_vectors[place.id]}
                    for place in spec.places if place.id in anchors],
        "image_name": f"{scene.view}.png",
    }


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def page_coordinates(page: dict, u, v, origin=None) -> dict:
    """Convert a normalized page point to lon/lat and an optional true bearing."""
    if not _number(u) or not _number(v) or not 0 <= u <= 1 or not 0 <= v <= 1:
        raise UmapError("INVALID_COORDINATES", "Page coordinates must be finite values in [0, 1]")
    frame = page.get("map_frame_pt")
    if frame is None:
        raise UmapError("PAGE_HAS_NO_MAP", "This page does not contain an interactive map")
    try:
        width, height = page["page_width_pt"], page["page_height_pt"]
        bounds = page["projected_bounds"]
        if (len(frame) != 4 or len(bounds) != 4
                or not all(_number(number) for number in (*frame, *bounds, width, height))):
            raise ValueError("Invalid physical page metadata")
        fx, fy, fw, fh = frame
        xmin, ymin, xmax, ymax = bounds
        if min(width, height, fw, fh) <= 0 or xmax <= xmin or ymax <= ymin:
            raise ValueError("Invalid physical page bounds")
        x, y = u*width, (1-v)*height
        # A tiny physical tolerance covers the normalized representation of an edge.
        eps = 1e-7
        if not fx-eps <= x <= fx+fw+eps or not fy-eps <= y <= fy+fh+eps:
            raise UmapError("POINT_OUTSIDE_MAP", "Choose a point inside the map frame")
        x, y = min(max(x, fx), fx+fw), min(max(y, fy), fy+fh)
        projected = (xmin+(x-fx)/fw*(xmax-xmin), ymin+(y-fy)/fh*(ymax-ymin))
        inverse = Transformer.from_crs(page["crs"], "EPSG:4326", always_xy=True)
        lon, lat = inverse.transform(*projected, errcheck=True)
        if not _number(lon) or not _number(lat) or not -180 <= lon <= 180 or not -80 <= lat <= 84:
            raise ValueError("Coordinate lies outside supported coverage")
    except UmapError:
        raise
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        raise UmapError("INVALID_PREVIEW", "Preview coordinate metadata is invalid") from exc
    result = {"coordinates": [lon, lat]}
    if origin is not None:
        if (not isinstance(origin, (list, tuple)) or len(origin) != 2
                or not all(_number(number) for number in origin)
                or not -180 <= origin[0] <= 180 or not -80 <= origin[1] <= 84):
            raise UmapError("INVALID_COORDINATES", "Bearing origin must be longitude/latitude")
        azimuth, _, distance = Geod(ellps="WGS84").inv(*origin, lon, lat)
        if distance < 1e-6:
            raise UmapError("BEARING_UNDEFINED", "Choose a direction away from the camera position")
        result["bearing"] = azimuth % 360
    return result
