"""Real output checks for Studio delivery, coordinate picking and local preflight."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from PIL import Image
from pyproj import Geod, Transformer
from shapely.geometry import LineString, Polygon, mapping

from umap_art.errors import UmapError
from umap_art.geometry import compute_extent, prepare_geometry
from umap_art.models import Dataset, Feature, MapSpec
from umap_art.preview import page_coordinates, page_descriptors
from umap_art.scene import compile_scene, stable_id
from umap_art.service import load_snapshot, render, validate_project
from umap_art.storage import atomic_json, digest


def local_project(tmp_path, layout="poster", *, count=2):
    photo = tmp_path / "reference.png"
    Image.new("RGB", (80, 60), "#216079").save(photo)
    page = {"size": "A5" if layout in ("pocket", "field_cards") else "A4",
            "orientation": "portrait", "layout": layout}
    places = [] if layout == "classic" else [
        {"id": f"station-{i}", "label": f"Durak {i+1}",
         "coordinates": [29.025, 40.985], "note": "Kısa not.",
         **({"bearing": 75, "reference_photo": str(photo)} if layout == "field_cards" else {})}
        for i in range(count)
    ]
    spec = MapSpec(area={"center": [29.025, 40.985]}, page=page,
                   title="Kadıköy", places=places,
                   views=["general", "roads", "green", "water"] if layout == "classic"
                   else ["general"])
    data = Dataset(bbox=(28, 40, 30, 42), sources=[{"provider": "synthetic", "license": "CC0"}],
                   features=[
                       Feature(id="building", layer="buildings", geometry=mapping(Polygon([
                           (29.024, 40.984), (29.026, 40.984), (29.026, 40.986), (29.024, 40.986)]))),
                       Feature(id="road", layer="roads", properties={"highway": "primary"},
                               geometry=mapping(LineString([(29.024, 40.985), (29.026, 40.985)]))),
                   ])
    snapshot = tmp_path / "input-snapshot.json"
    atomic_json(snapshot, {"schema_version": "1", "dataset_id": digest(data.model_dump(mode="json")),
                           "dataset": data.model_dump(mode="json")})
    spec.source.snapshot, spec.source.offline = str(snapshot), True
    return spec


def preview_document(result):
    directory = Path(result.recipe_path).parent
    return json.loads((directory / "preview.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("layout", ["classic", "poster", "guide", "pocket", "field_cards"])
def test_each_layout_previews_only_the_selected_page_and_keeps_portable_defaults(tmp_path, layout):
    spec = local_project(tmp_path, layout)
    original = spec.model_dump(mode="json")
    descriptors = page_descriptors(spec)
    chosen = descriptors[-1]
    progress = []
    result = render(spec, output_dir=tmp_path / "out",
                    render_options={"profile": "preview", "page_id": chosen["page_id"]},
                    progress_callback=progress.append)
    directory = Path(result.recipe_path).parent
    document = preview_document(result)
    assert document["active_page_id"] == chosen["page_id"]
    assert document["pages"] == descriptors
    assert set(result.scene_hashes) == {chosen["view"]}
    assert sorted(path.name for path in directory.glob("*.png")) == [f"{chosen['view']}.png"]
    assert not list(directory.glob("*.pdf")) and not (directory / "project.zip").exists()
    with Image.open(directory / document["page"]["image_name"]) as image:
        assert image.size == (round(document["page"]["page_width_pt"]),
                              round(document["page"]["page_height_pt"]))
    saved = json.loads(Path(result.recipe_path).read_text(encoding="utf-8"))
    assert saved["page"] == original["page"]
    assert saved["formats"] == original["formats"] and saved["bundle"] is True
    assert spec.model_dump(mode="json") == original
    assert progress[-1] == {"stage": "complete", "current": 1, "total": 1}
    assert all(0 <= item["current"] <= item["total"] for item in progress)


@pytest.mark.parametrize("layout", ["classic", "pocket", "field_cards"])
def test_legacy_all_pages_preview_still_renders_all_image_pages(tmp_path, layout):
    spec = local_project(tmp_path, layout)
    result = render(spec, output_dir=tmp_path / "out",
                    render_options={"profile": "preview", "all_pages": True})
    assert set(result.scene_hashes) == {page["view"] for page in page_descriptors(spec)}
    assert len([artifact for artifact in result.artifacts if artifact.mime_type == "image/png"]) == (
        len(page_descriptors(spec)))


def test_pocket_front_does_not_compose_overflowing_back_and_back_skips_front_errors(tmp_path):
    spec = local_project(tmp_path, "pocket")
    spec.places[0].note = "W"*240
    front = render(spec, output_dir=tmp_path / "front",
                   render_options={"profile": "preview", "page_id": "pocket-front"})
    assert set(front.scene_hashes) == {"pocket-front"}
    with pytest.raises(UmapError, match="width|fit"):
        render(spec, output_dir=tmp_path / "full")
    spec.places[0].note = "Short note"
    spec.subtitle = "W"*240
    back = render(spec, output_dir=tmp_path / "back",
                  render_options={"profile": "preview", "page_id": "pocket-back"})
    page = preview_document(back)["page"]
    assert page["map_frame_pt"] is None and page["anchors"] == []
    with pytest.raises(UmapError) as error:
        page_coordinates(page, 0.5, 0.5)
    assert error.value.code == "PAGE_HAS_NO_MAP"


def test_active_station_is_selected_before_other_card_layout_and_keeps_stable_identity(tmp_path):
    spec = local_project(tmp_path, "field_cards")
    spec.places[1].label = "W"*180
    chosen = "field-card:station-0"
    first = render(spec, output_dir=tmp_path / "first",
                   render_options={"profile": "preview", "page_id": chosen})
    assert preview_document(first)["page"]["image_name"] == "field-card-01.png"
    with pytest.raises(UmapError) as error:
        render(spec, output_dir=tmp_path / "all")
    assert error.value.code == "TEXT_OVERFLOW" and error.value.details["place_id"] == "station-1"
    spec.places.reverse()
    reordered = render(spec, output_dir=tmp_path / "reordered",
                       render_options={"profile": "preview", "page_id": chosen})
    page = preview_document(reordered)["page"]
    assert page["page_id"] == chosen and page["image_name"] == "field-card-02.png"
    assert [anchor["place_id"] for anchor in page["anchors"]] == ["station-0"]


def test_preview_pick_uses_true_anchors_and_matches_rendered_displaced_numbers(tmp_path):
    spec = local_project(tmp_path, "guide")
    result = render(spec, output_dir=tmp_path / "out", render_options={"profile": "preview"})
    page = preview_document(result)["page"]
    data, _ = load_snapshot(Path(spec.source.snapshot))
    prepared = prepare_geometry(data, spec, compute_extent(spec))
    scene = compile_scene(prepared, spec, "general")
    for anchor in page["anchors"]:
        actual_number = next(text for text in scene.texts
                             if text.id == stable_id(anchor["place_id"], "place-number"))
        assert anchor["marker_pt"] == pytest.approx((actual_number.x, actual_number.y+2.5))
        assert anchor["marker_pt"] != anchor["anchor_pt"]
        x, y = anchor["anchor_pt"]
        picked = page_coordinates(page, x/page["page_width_pt"], 1-y/page["page_height_pt"])
        assert picked["coordinates"] == pytest.approx((29.025, 40.985), abs=1e-9)


def test_camera_bearing_is_geodesic_and_photo_panel_is_not_a_map(tmp_path):
    spec = local_project(tmp_path, "field_cards")
    result = render(spec, output_dir=tmp_path / "out", render_options={"profile": "preview"})
    page = preview_document(result)["page"]
    target = Geod(ellps="WGS84").fwd(29.025, 40.985, 75, 70)[:2]
    x, y = Transformer.from_crs("EPSG:4326", page["crs"], always_xy=True).transform(*target)
    xmin, ymin, xmax, ymax = page["projected_bounds"]
    fx, fy, fw, fh = page["map_frame_pt"]
    u = (fx+(x-xmin)/(xmax-xmin)*fw)/page["page_width_pt"]
    v = 1-(fy+(y-ymin)/(ymax-ymin)*fh)/page["page_height_pt"]
    picked = page_coordinates(page, u, v, origin=[29.025, 40.985])
    assert picked["coordinates"] == pytest.approx(target, abs=1e-9)
    assert picked["bearing"] == pytest.approx(75, abs=1e-7)
    with pytest.raises(UmapError) as error:
        page_coordinates(page, 0.5, 0.8)
    assert error.value.code == "POINT_OUTSIDE_MAP"
    for bad in (float("nan"), float("inf"), True, -0.1, 1.1, "0.5"):
        with pytest.raises(UmapError) as error:
            page_coordinates(page, bad, 0.5)
        assert error.value.code == "INVALID_COORDINATES"


def test_true_north_handle_metadata_rotates_at_high_latitude_near_a_utm_zone_edge(tmp_path):
    spec = local_project(tmp_path, "field_cards")
    spec.area.center = (5.99, 75)
    for place in spec.places:
        place.coordinates = spec.area.center
    data = Dataset(bbox=(4, 74, 7, 76),
                   sources=[{"provider": "synthetic", "license": "CC0"}])
    atomic_json(Path(spec.source.snapshot), {
        "schema_version": "1", "dataset_id": digest(data.model_dump(mode="json")),
        "dataset": data.model_dump(mode="json"),
    })
    result = render(spec, output_dir=tmp_path / "out", render_options={"profile": "preview"})
    page = preview_document(result)["page"]
    anchor = page["anchors"][0]
    x, y = anchor["anchor_pt"]
    dx, dy = anchor["north_vector_pt"]
    # At this longitude/latitude true north differs visibly from UTM grid north.
    assert abs(math.degrees(math.atan2(dx, dy))) > 2
    picked = page_coordinates(page, (x+dx)/page["page_width_pt"],
                              1-(y+dy)/page["page_height_pt"], origin=list(spec.area.center))
    assert min(picked["bearing"], 360-picked["bearing"]) < 1e-6
    _, _, distance = Geod(ellps="WGS84").inv(*spec.area.center, *picked["coordinates"])
    assert distance == pytest.approx(10, abs=1e-6)


@pytest.mark.parametrize("layout", ["pocket", "field_cards"])
def test_multipage_cache_reuses_verified_outputs_and_invalidates_corruption_or_photo(tmp_path, monkeypatch,
                                                                                   layout):
    import umap_art.renderer as renderer

    spec = local_project(tmp_path, layout)
    spec.page.dpi = 72
    spec.page.png_resolution = "print"
    calls = []
    original = renderer.render_print_pages

    def counted(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(renderer, "render_print_pages", counted)
    options = {"profile": "full", "formats": ["png", "pdf"], "bundle": False}
    first = render(spec, output_dir=tmp_path / "first", render_options=options)
    second = render(spec, output_dir=tmp_path / "second", render_options=options)
    assert len(calls) == 1
    pdf = next(artifact for artifact in first.artifacts if artifact.mime_type == "application/pdf")
    repeated = next(artifact for artifact in second.artifacts if artifact.mime_type == "application/pdf")
    assert pdf.sha256 == repeated.sha256
    cached_pdf = next((tmp_path / "cache" / "renders").glob("*/*.pdf"))
    cached_pdf.write_bytes(b"corrupted cache")
    render(spec, output_dir=tmp_path / "repaired", render_options=options)
    assert len(calls) == 2
    if layout == "field_cards":
        Image.new("RGB", (80, 60), "#D98224").save(tmp_path / "reference.png")
        changed = render(spec, output_dir=tmp_path / "changed", render_options=options)
        assert len(calls) == 3
        assert next(artifact.sha256 for artifact in changed.artifacts
                    if artifact.mime_type == "application/pdf") != pdf.sha256
    saved = json.loads(Path(second.recipe_path).read_text(encoding="utf-8"))
    assert saved["formats"] == ["png", "svg", "pdf"] and saved["bundle"] is True


def test_preflight_uses_local_inputs_without_network_cache_or_output_publication(tmp_path, monkeypatch):
    import umap_art.sources as sources

    spec = local_project(tmp_path, "field_cards")
    spec.places[0].reference_photo = str(tmp_path / "missing.png")
    spec.places[1].label = "W"*180
    before = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*")}

    def forbidden(*args, **kwargs):
        raise AssertionError("preflight must not acquire data")

    monkeypatch.setattr(sources, "acquire", forbidden)
    report = validate_project(spec)
    assert report["valid"] is False and report["needs_data"] is False
    assert any(issue["code"] == "INVALID_REFERENCE_PHOTO"
               and issue["field_path"] == "places.0.reference_photo" for issue in report["issues"])
    assert any(issue["code"] == "TEXT_OVERFLOW" and issue["place_id"] == "station-1"
               and issue["field_path"] == "places.1.label" for issue in report["issues"])
    assert {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*")} == before
    assert not (tmp_path / "cache").exists()


def test_preflight_reports_needs_data_coverage_and_schema_errors(tmp_path):
    spec = local_project(tmp_path, "poster")
    spec.area.center = (29.9, 41.9)
    spec.area.scale_denominator = 500_000
    report = validate_project(spec)
    assert not report["valid"] and any(issue["field_path"] == "area" for issue in report["issues"])
    raw = spec.model_dump(mode="json")
    raw["source"] = {"offline": False}
    raw["area"] = {"center": [29.025, 40.985]}
    report = validate_project(raw)
    assert report["valid"] and report["needs_data"]
    raw["places"][0]["coordinates"] = [29, float("nan")]
    report = validate_project(raw)
    assert not report["valid"] and any("coordinates" in issue.get("field_path", "")
                                        for issue in report["issues"])


def test_incomplete_station_preflight_identifies_the_fields_to_complete(tmp_path):
    raw = local_project(tmp_path, "field_cards").model_dump(mode="json")
    raw["places"][0].pop("bearing")
    raw["places"][0].pop("reference_photo")
    report = validate_project(raw)
    assert not report["valid"]
    assert {issue["field_path"] for issue in report["issues"]} == {
        "places.0.bearing", "places.0.reference_photo"}


@pytest.mark.parametrize("options", [
    {"profile": "unknown"}, {"profile": "preview", "page_id": "missing"},
    {"profile": "full", "page_id": "general"}, {"formats": ["pdf", "pdf"]},
    {"bundle": "yes"}, {"unknown": True}, {"profile": "preview", "all_pages": "yes"},
])
def test_bad_internal_options_fail_before_any_outputs(tmp_path, options):
    spec = local_project(tmp_path)
    with pytest.raises(UmapError):
        render(spec, output_dir=tmp_path / "out", render_options=options)
    assert not (tmp_path / "out").exists()
