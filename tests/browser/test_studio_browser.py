"""Studio user acceptance against the same canonical wheel on Linux and Windows."""
from __future__ import annotations

import io
import json
import time
import zipfile

import pytest
from PIL import Image
from pypdf import PdfReader

pytestmark = pytest.mark.browser


def api(page, path):
    return page.evaluate("async path => {const response=await fetch(path); "
                         "if (!response.ok) throw new Error(await response.text()); "
                         "return await response.json();}", path)


def wait_api(page, expression, *, arg=None, timeout=60_000):
    """Await each fetch before deciding whether a persisted-state condition holds."""
    deadline = time.monotonic()+timeout/1000
    while time.monotonic() < deadline:
        result = page.evaluate(expression, arg)
        if result:
            return result
        page.wait_for_timeout(50)
    pytest.fail(f"Timed out waiting for Studio state: {expression}")


def wait_preview(page):
    page.wait_for_function("() => {const image=document.querySelector('[data-testid=preview-image]');"
                           "return image && image.complete && image.naturalWidth>0;}", timeout=60_000)


def wait_page_preview(page, map_id, page_id):
    wait_api(page, """async args => {
      const [id,pageId]=args;
      const value=await (await fetch('/api/maps/'+id)).json();
      const preview=value.previews.find(p=>p.active_page_id===pageId);
      const image=document.querySelector('[data-testid=preview-image]');
      return preview && image && image.complete && image.naturalWidth>0 &&
        image.getAttribute('src').includes('/api/artifacts/'+preview.page.image_artifact_id+'/content');
    }""", arg=[map_id, page_id], timeout=60_000)


def open_demo(page, server, preset):
    page.goto(server["url"])
    page.get_by_test_id(f"demo-{preset}").click()
    wait_preview(page)
    maps = api(page, "/api/maps")["maps"]
    assert len(maps) == 1
    return maps[0]["map_id"]


def test_interface_languages_and_persistence(browser_page, studio_server):
    page = browser_page
    page.goto(studio_server["url"])
    picker = page.get_by_test_id("language-select")
    assert picker.input_value() == "en"
    assert page.locator("html").get_attribute("lang") == "en"
    codes = "en tr pt pl uk ru es de fr it ja ko zh-CN".split()
    assert picker.locator("option").evaluate_all("(options) => options.map(o => o.value)") == codes
    page.set_viewport_size({"width": 375, "height": 820})
    headlines = set()
    for code in codes:
        picker.select_option(code)
        assert page.locator("html").get_attribute("lang") == code
        headlines.add(page.locator("h1").inner_text())
        assert picker.bounding_box()["x"] + picker.bounding_box()["width"] <= 375
        # Exercise the catalogs shipped by this server (including the portable app).
        catalog = page.evaluate("""async code =>
            (await import('/static/locales/' + code + '.js')).default""", code)
        if code == "en":
            english = catalog
        assert catalog.keys() == english.keys()
        assert all(isinstance(value, str) and value.strip() for value in catalog.values())
        assert picker.get_attribute("aria-label") == catalog["uiLanguage"]
        assert catalog["start"] in page.get_by_test_id("new-project").inner_text()
        page.get_by_test_id("open-project").click()
        assert page.get_by_role("dialog").get_by_role("heading").inner_text() == catalog["openTitle"]
        page.keyboard.press("Escape")
    assert len(headlines) == len(codes)
    page.reload()
    assert picker.input_value() == "zh-CN"
    page.evaluate("localStorage.setItem('umap-studio-language', 'toString')")
    page.reload()
    assert picker.input_value() == "en"


def test_smoke_saved_region_to_pocket_guide_offline(browser_page, studio_server, studio_factory, tmp_path):
    page = browser_page
    poster_id = open_demo(page, studio_server, "poster")
    poster = api(page, f"/api/maps/{poster_id}")
    dataset_id = poster["dataset_id"]
    page.locator("button.brand").click()
    page.get_by_test_id("language-select").select_option("ja")
    page.get_by_test_id("new-project").click()
    page.get_by_test_id("preset-pocket").click()
    page.get_by_test_id("area-source").select_option("saved")
    page.get_by_test_id("saved-region").select_option(dataset_id)
    assert "2026-10-12" in page.get_by_test_id("region-details").inner_text()
    assert page.get_by_test_id("location-search").count() == 0
    page.get_by_test_id("wizard-title").fill("Kadıköy cep rehberim")
    page.get_by_test_id("language-select").select_option("pl")
    assert page.get_by_test_id("wizard-title").input_value() == "Kadıköy cep rehberim"

    # Only part of this A5 frame fits. Keep the wizard and its selection on reload.
    page.get_by_test_id("wizard-longitude").fill("29.036")
    page.get_by_test_id("create-project").click()
    page.get_by_text("SNAPSHOT_EXTENT", exact=True).wait_for()
    assert len(api(page, "/api/maps")["maps"]) == 1
    page.reload()
    draft, = [item for item in api(page, "/api/maps")["drafts"] if item["map_id"] is None]
    page.get_by_test_id("draft-" + draft["draft_id"]).click()
    page.get_by_test_id("saved-region").wait_for()
    assert page.get_by_test_id("saved-region").input_value() == dataset_id
    assert page.get_by_test_id("wizard-title").input_value() == "Kadıköy cep rehberim"
    page.get_by_test_id("wizard-longitude").fill(str(poster["spec"]["area"]["center"][0]))
    page.get_by_test_id("create-project").click()
    wait_preview(page)
    projects = api(page, "/api/maps")
    assert all(item["map_id"] == poster_id for item in projects["drafts"])
    assert len(projects["maps"]) == 2
    new_id = next(item["map_id"] for item in projects["maps"] if item["map_id"] != poster_id)
    new = api(page, f"/api/maps/{new_id}")
    assert new["revision"] == 1 and new["dataset_id"] == dataset_id
    assert new["spec"]["language"] == "en"
    assert new["spec"]["source"]["offline"] and new["spec"]["places"] == []
    assert new["spec"]["title"] == "Kadıköy cep rehberim"
    assert new["spec"]["page"]["layout"] == "pocket"
    page.get_by_test_id("language-select").select_option("tr")
    assert not page.get_by_test_id("apply").is_enabled()
    page.get_by_test_id("export").click()
    page.get_by_test_id("export-confirm").click()
    link = page.get_by_test_id("export-download")
    link.wait_for(timeout=120_000)
    with page.expect_download() as download:
        link.click()
    archive = tmp_path / "portable.zip"
    download.value.save_as(archive)
    with zipfile.ZipFile(archive) as files:
        pdf = PdfReader(io.BytesIO(files.read("pocket-guide.pdf")))
        assert len(pdf.pages) == 2
        for face in pdf.pages:
            assert float(face.mediabox.width) * 25.4 / 72 == pytest.approx(148, abs=0.1)
            assert float(face.mediabox.height) * 25.4 / 72 == pytest.approx(210, abs=0.1)
        assert json.loads(files.read("snapshot.json"))["dataset_id"] == dataset_id
        assert json.loads(files.read("recipe.json"))["source"]["offline"]
        assert "manifest.json" in files.namelist()
    assert api(page, f"/api/maps/{poster_id}") == poster
    assert len(api(page, "/api/regions")["regions"]) == 1

    fresh = studio_factory()
    page.goto(fresh["url"])
    assert api(page, "/api/regions")["regions"] == []
    page.get_by_test_id("open-project").click()
    with page.expect_response(lambda response: response.url.endswith("/api/imports")) as imported:
        page.locator("#zip-picker").set_input_files(archive)
    moved_id = imported.value.json()["map_id"]
    wait_page_preview(page, moved_id, "pocket-front")
    assert api(page, f"/api/maps/{moved_id}")["dataset_id"] == dataset_id
    regions = api(page, "/api/regions")["regions"]
    assert [(r["map_id"], r["dataset_id"]) for r in regions] == [(moved_id, dataset_id)]


@pytest.mark.parametrize("studio_server", ["source-fails-once"], indirect=True)
def test_region_download_is_explicit_and_failed_download_keeps_draft(browser_page, studio_server):
    page = browser_page
    poster_id = open_demo(page, studio_server, "poster")
    poster = api(page, f"/api/maps/{poster_id}")
    page.locator("button.brand").click()
    page.get_by_test_id("new-project").click()
    page.get_by_test_id("area-source").select_option("saved")
    page.get_by_test_id("saved-region").select_option(poster["dataset_id"])
    page.get_by_test_id("wizard-title").fill("Extended area")
    page.get_by_test_id("wizard-longitude").fill("29.045")
    page.get_by_test_id("create-project").click()
    page.get_by_text("SNAPSHOT_EXTENT", exact=True).wait_for()
    attempts = studio_server["acquisition_marker"]
    assert not attempts.exists()
    page.get_by_test_id("area-source").select_option("online")
    assert not attempts.exists()
    page.get_by_test_id("create-project").click()
    page.get_by_text("source_unavailable", exact=True).wait_for()
    assert [item["status"] for item in json.loads(attempts.read_text())] == [502]
    draft, = [item for item in api(page, "/api/maps")["drafts"] if item["map_id"] is None]
    page.reload()
    page.get_by_test_id("draft-" + draft["draft_id"]).click()
    assert page.get_by_test_id("wizard-title").input_value() == "Extended area"
    assert page.get_by_test_id("wizard-longitude").input_value() == "29.045"
    assert api(page, f"/api/maps/{poster_id}") == poster


def test_smoke_explicit_apply_preserves_full_spec_and_exports_portable_zip(
        browser_page, studio_server, tmp_path):
    page = browser_page
    map_id = open_demo(page, studio_server, "poster")
    initial = api(page, f"/api/maps/{map_id}")
    assert initial["revision"] == 1
    original_src = page.get_by_test_id("preview-image").get_attribute("src")
    title = "İstanbul — Çığ / Iİıi Studio"
    page.get_by_test_id("project-title").fill(title)
    # Wait for observable draft persistence, not a fixed delay or an auto-commit.
    wait_api(page, """async title => {
      const data=await (await fetch('/api/maps')).json();
      for (const draft of data.drafts) {
        const value=await (await fetch('/api/drafts/'+draft.draft_id)).json();
        if (value.spec.title===title) return true;
      }
      return false;
    }""", arg=title)
    pending = api(page, f"/api/maps/{map_id}")
    assert pending["revision"] == 1 and pending["spec"]["title"] == initial["spec"]["title"]
    page.get_by_test_id("apply").click()
    wait_api(page, """async id => {
      const value=await (await fetch('/api/maps/'+id)).json();
      return value.revision===2 && value.previews.length>0;
    }""", arg=map_id, timeout=60_000)
    page.wait_for_function("""previous => {
      const image=document.querySelector('[data-testid=preview-image]');
      return image && image.getAttribute('src')!==previous && image.complete && image.naturalWidth>0;
    }""", arg=original_src, timeout=60_000)
    saved = api(page, f"/api/maps/{map_id}")
    assert saved["spec"]["title"] == title
    assert saved["spec"]["page"]["dpi"] == initial["spec"]["page"]["dpi"] == 300
    assert saved["spec"]["formats"] == initial["spec"]["formats"]
    assert saved["spec"]["bundle"] is True
    assert saved["dataset_id"] == initial["dataset_id"]
    page.get_by_test_id("export").click()
    page.get_by_test_id("export-confirm").click()
    download_link = page.get_by_test_id("export-download")
    download_link.wait_for(state="visible", timeout=120_000)
    with page.expect_download() as event:
        download_link.click()
    target = tmp_path / "project.zip"
    event.value.save_as(target)
    with zipfile.ZipFile(target) as archive:
        recipe = json.loads(archive.read("recipe.json"))
        assert recipe["title"] == title and recipe["page"]["dpi"] == 300
        assert recipe["source"]["offline"] is True
        assert {"recipe.json", "snapshot.json", "manifest.json"} <= set(archive.namelist())
        assert any(name.endswith(".svg") for name in archive.namelist())
        assert any(name.endswith(".pdf") for name in archive.namelist())
    page.get_by_role("dialog").locator(".modal-close").click()
    page.locator("button.brand").click()
    page.get_by_test_id("open-project").click()
    with page.expect_response(lambda response: response.url.endswith("/api/imports")
                              and response.request.method == "POST") as imported_event:
        page.locator("#zip-picker").set_input_files(target)
    assert imported_event.value.status == 201
    imported = imported_event.value.json()
    wait_page_preview(page, imported["map_id"], "general")
    reopened = api(page, f"/api/maps/{imported['map_id']}")
    assert reopened["revision"] == 1 and reopened["dataset_id"] == saved["dataset_id"]
    assert reopened["spec"]["title"] == title
    assert reopened["spec"]["source"]["offline"] is True


def test_smoke_pocket_navigation_and_narrow_preview(browser_page, studio_server):
    page = browser_page
    map_id = open_demo(page, studio_server, "pocket")
    page.get_by_test_id("preview-page-pocket-back").click()
    wait_page_preview(page, map_id, "pocket-back")
    assert page.get_by_test_id("map-overlay").count() == 0
    assert api(page, f"/api/maps/{map_id}")["revision"] == 1
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_test_id("mobile-tab-preview").click()
    assert page.get_by_test_id("preview-image").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")


def test_user_text_is_not_executed_and_two_tabs_share_revision_conflict(
        browser_page, studio_server):
    page = browser_page
    map_id = open_demo(page, studio_server, "poster")
    attack = '<svg onload=window.bad=1>'
    page.get_by_test_id("project-title").fill(attack)
    assert page.evaluate("window.bad === undefined")
    token = studio_server["token"]
    response = page.evaluate("""async args => {
      const [id,token]=args;
      const response=await fetch('/api/maps/'+id,{method:'PATCH',
        headers:{'Content-Type':'application/json','X-Studio-Token':token},
        body:JSON.stringify({base_revision:1,changes:{title:'Changed in second tab'},
                             request_id:'browser-other-tab'})});
      return {status:response.status,value:await response.json()};
    }""", [map_id, token])
    assert response["status"] == 200
    page.get_by_test_id("apply").click()
    error = page.get_by_test_id("error-banner")
    error.wait_for(state="visible")
    assert "REVISION_CONFLICT" in error.inner_text()
    assert page.get_by_test_id("project-title").input_value() == attack
    assert api(page, f"/api/maps/{map_id}")["spec"]["title"] == "Changed in second tab"
    error.get_by_role("button").first.click()
    assert page.get_by_test_id("project-title").input_value() == attack
    page.get_by_test_id("apply").click()
    wait_api(page, """async id => {
      const value=await (await fetch('/api/maps/'+id)).json();
      return value.revision===3 && value.previews.length>0;
    }""", arg=map_id, timeout=60_000)
    wait_page_preview(page, map_id, "general")
    assert api(page, f"/api/maps/{map_id}")["spec"]["title"] == attack
    assert page.evaluate("window.bad === undefined")


@pytest.mark.parametrize("preset", ["guide", "atlas", "field-cards"])
def test_remaining_presets_and_active_page_navigation(browser_page, studio_server, preset):
    page = browser_page
    identity = open_demo(page, studio_server, preset)
    saved = api(page, f"/api/maps/{identity}")
    expected = {"guide": "guide", "atlas": "classic", "field-cards": "field_cards"}
    assert saved["spec"]["page"]["layout"] == expected[preset]
    if preset == "atlas":
        page.get_by_test_id("preview-page-roads").click()
        wait_page_preview(page, identity, "roads")
        assert page.get_by_test_id("place-add").count() == 0
    elif preset == "field-cards":
        place = saved["spec"]["places"][0]
        wait_page_preview(page, identity, f"field-card:{place['id']}")
    else:
        wait_page_preview(page, identity, "general")
    assert api(page, f"/api/maps/{identity}")["revision"] == 1


def test_camera_photo_bearing_and_note_apply_as_one_revision(browser_page, studio_server, tmp_path):
    page = browser_page
    identity = open_demo(page, studio_server, "field-cards")
    original = api(page, f"/api/maps/{identity}")
    station = original["spec"]["places"][0]
    page.get_by_test_id(f"place-row-{station['id']}").click()
    page.get_by_test_id("station-bearing").fill("135")
    page.get_by_test_id("station-note").fill("Kapıyı sağ kenarda tut.")
    photo = tmp_path / "yeni-köşe.png"
    Image.new("RGB", (240, 160), "#315e72").save(photo)
    page.get_by_test_id("station-photo").set_input_files(photo)
    wait_api(page, """async originalPhoto => {
      const value=await (await fetch('/api/maps')).json();
      for (const d of value.drafts) {
        const draft=await (await fetch('/api/drafts/'+d.draft_id)).json();
        const p=draft.spec.places?.[0];
        if (p && p.bearing===135 && p.note==='Kapıyı sağ kenarda tut.' &&
            p.reference_photo!==originalPhoto) return true;
      }
      return false;
    }""", arg=station["reference_photo"])
    assert api(page, f"/api/maps/{identity}")["revision"] == 1
    page.get_by_test_id("apply").click()
    wait_api(page, """async id => {
      const value=await (await fetch('/api/maps/'+id)).json();
      return value.revision===2 && value.previews.length>0;
    }""", arg=identity, timeout=60_000)
    wait_page_preview(page, identity, f"field-card:{station['id']}")
    result = api(page, f"/api/maps/{identity}")
    changed = result["spec"]["places"][0]
    assert changed["bearing"] == 135 and changed["note"] == "Kapıyı sağ kenarda tut."
    assert changed["reference_photo"] != station["reference_photo"]
    assert result["dataset_id"] == original["dataset_id"]


def test_late_refresh_completion_preserves_newer_draft(browser_page, studio_server):
    """Simulate refresh publication with an offline PATCH; delay its success poll."""
    page = browser_page
    identity = open_demo(page, studio_server, "poster")
    state = {"hold": True}

    def refresh_offline(route):
        body = route.request.post_data_json
        body["changes"] = {"title": "Refreshed saved design"}
        response = route.fetch(url=route.request.url.rsplit("/refresh", 1)[0],
                               method="PATCH", post_data=json.dumps(body))
        route.fulfill(response=response)

    def hold_completion(route):
        response = route.fetch()
        job = response.json()
        if state["hold"] and job.get("state") == "succeeded":
            job.update(state="running", result=None, preview=None, artifacts=[])
            route.fulfill(status=200, json=job)
        else:
            route.fulfill(response=response)

    page.route("**/api/maps/*/refresh", refresh_offline)
    page.route("**/api/jobs/*", hold_completion)
    page.get_by_test_id("source-refresh-current").click()
    wait_api(page, """async id => {
      const value=await (await fetch('/api/maps/'+id)).json();return value.revision===2;
    }""", arg=identity)
    title = "Draft typed during refresh"
    page.get_by_test_id("project-title").fill(title)
    wait_api(page, """async title => {
      const data=await (await fetch('/api/maps')).json();
      for(const item of data.drafts){
        const draft=await (await fetch('/api/drafts/'+item.draft_id)).json();
        if(draft.spec.title===title)return true;
      }return false;
    }""", arg=title)
    state["hold"] = False
    page.wait_for_function("""() => !document.querySelector('[data-testid=job-status]') ||
      document.querySelector('[data-testid=job-status]').hidden""")
    assert page.get_by_test_id("project-title").input_value() == title
    assert api(page, f"/api/maps/{identity}")["spec"]["title"] == "Refreshed saved design"
    page.get_by_test_id("apply").click()
    wait_api(page, """async id => {
      const value=await (await fetch('/api/maps/'+id)).json();
      return value.revision===3 && value.previews.length>0;
    }""", arg=identity, timeout=60_000)
    assert api(page, f"/api/maps/{identity}")["spec"]["title"] == title


@pytest.mark.parametrize("studio_server", ["source-fails-once"], indirect=True)
def test_acquisition_failure_survives_reopen_and_retry_recovers(browser_page, studio_server):
    """The real worker fails once with 502, then renders a controlled acquisition."""
    page = browser_page
    page.goto(studio_server["url"])
    page.get_by_test_id("language-select").select_option("tr")
    page.get_by_test_id("new-project").click()
    page.get_by_test_id("wizard-title").fill("Kadıköy source recovery")
    page.get_by_test_id("wizard-latitude").fill("40.985")
    page.get_by_test_id("wizard-longitude").fill("29.025")
    page.get_by_test_id("create-project").click()
    failed = wait_api(page, """async () => {
      const maps=await (await fetch('/api/maps')).json();
      if(!maps.maps.length)return null;
      const map=await (await fetch('/api/maps/'+maps.maps[0].map_id)).json();
      return map.last_error?.details?.status===502 ? map : null;
    }""")
    identity = failed["map_id"]
    assert failed["revision"] == 1 and failed["dataset_id"] is None
    banner = page.get_by_test_id("error-banner")
    banner.wait_for(state="visible")
    assert "harita veri servisi" in banner.inner_text().casefold()
    assert "source_unavailable" in banner.inner_text()
    assert page.get_by_test_id("source-status").get_attribute("data-state") == "missing"
    page.reload()
    page.get_by_test_id(f"project-{identity}").click()
    page.get_by_test_id("source-retry").wait_for(state="visible")
    assert "harita veri servisi" in page.get_by_test_id("error-banner").inner_text().casefold()
    assert page.get_by_test_id("source-status").get_attribute("data-state") == "missing"
    with page.expect_response(lambda response: response.url.endswith(f"/api/maps/{identity}/refresh")
                              and response.request.method == "POST") as retry_event:
        page.get_by_test_id("source-retry").click()
    assert retry_event.value.status == 200
    wait_page_preview(page, identity, "general")
    recovered = api(page, f"/api/maps/{identity}")
    assert recovered["revision"] == 2 and recovered["dataset_id"]
    assert recovered["last_error"] is None
    assert recovered["last_job"]["state"] == "succeeded"
    assert page.get_by_test_id("source-status").get_attribute("data-state") == "pinned"
    assert page.get_by_test_id("source-retry").count() == 0
    assert page.get_by_test_id("error-banner").count() == 0
    history = api(page, f"/api/maps/{identity}/history")["history"]
    assert [entry["revision"] for entry in history] == [2, 1]
    attempts = json.loads(studio_server["acquisition_marker"].read_text("utf-8"))
    assert [entry["status"] for entry in attempts] == [502, 200]
