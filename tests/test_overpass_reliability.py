"""Bounded public-instance failover without changing a user's data-source profile."""
from __future__ import annotations

import re
from urllib.parse import parse_qs

import httpx
import pytest

from umap_art.errors import UmapError
from umap_art.models import MapSpec
from umap_art.service import _check_snapshot_sources, load_snapshot
from umap_art.sources import common, overpass
from umap_art.sources.common import Budget
from umap_art.storage import atomic_json, digest, file_hash

PRIMARY, REPLICA = overpass.DEFAULT_REPLICAS
OSM = b'''<?xml version="1.0"?><osm version="0.6">
<meta osm_base="2026-11-07T00:00:00Z"/>
<node id="1" lon="29.024" lat="40.991"/>
<node id="2" lon="29.025" lat="40.992"/>
<way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/></way>
</osm>'''
BBOX = (29.02, 40.98, 29.03, 41.0)


def install_transport(monkeypatch, handler):
    monkeypatch.setattr(overpass, "new_client", lambda: httpx.Client(
        transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(common.time, "sleep", lambda delay: None)


def test_default_502_uses_one_replica_and_records_actual_provenance(tmp_path, monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(502) if str(request.url) == PRIMARY else httpx.Response(200, content=OSM)

    install_transport(monkeypatch, respond)
    spec = MapSpec(area={"center": [29.0245631, 40.9912955]})
    dataset = overpass.fetch_overpass(spec, BBOX, tmp_path, Budget())
    assert [str(request.url) for request in requests] == [PRIMARY, REPLICA]
    assert len(dataset.features) == 1 and dataset.features[0].layer == "roads"
    source = dataset.sources[0]
    assert source["endpoint"] == REPLICA and source["requested_endpoint"] == PRIMARY
    assert source["failed_attempts"] == [{"endpoint": PRIMARY,
                                          "code": "source_unavailable", "status": 502}]
    assert source["raw_files"][0]["sha256"] == file_hash(tmp_path / "raw" / (
        source["raw_files"][0]["sha256"]+".osm"))
    assert dataset.diagnostics[0].code == "OVERPASS_FAILOVER"
    assert spec.source.overpass_url == PRIMARY

    # Snapshot/cache identity describes the configured profile; provenance names
    # the actual replica. Offline reuse still enforces the requested source.
    snapshot = tmp_path / "snapshot.json"
    atomic_json(snapshot, {"schema_version": "1", "dataset_id": digest(dataset.model_dump(mode="json")),
        "source_profile": {"overpass_url": PRIMARY}, "dataset": dataset.model_dump(mode="json")})
    restored, _ = load_snapshot(snapshot)
    _check_snapshot_sources(snapshot, restored, spec)
    custom = spec.model_copy(update={"source": spec.source.model_copy(update={"overpass_url": REPLICA})})
    with pytest.raises(UmapError) as error:
        _check_snapshot_sources(snapshot, restored, custom)
    assert error.value.code == "SNAPSHOT_SOURCES"


def test_default_read_timeout_allows_declared_query_plus_five_seconds(tmp_path, monkeypatch):
    seen = []

    def respond(request):
        query = parse_qs(request.content.decode())["data"][0]
        declared = int(re.search(r"\[timeout:(\d+)\]", query).group(1))
        seen.append((declared, request.extensions["timeout"]["read"]))
        return httpx.Response(503) if len(seen) == 1 else httpx.Response(200, content=OSM)

    install_transport(monkeypatch, respond)
    overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget(180))
    assert len(seen) == 2
    assert all(read == declared+5 and read <= 95 for declared, read in seen)
    assert seen[0][1] <= 60  # retains a share for the replica and requested ocean source


def test_partial_transport_failure_shares_byte_budget_with_replica(tmp_path, monkeypatch):
    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield b"partial"
            raise httpx.ReadError("connection interrupted")

    seen = []

    def respond(request):
        seen.append(str(request.url))
        if len(seen) == 1:
            return httpx.Response(200, stream=Interrupted())
        return httpx.Response(200, content=OSM)

    install_transport(monkeypatch, respond)
    budget = Budget(180, len(OSM)+len(b"partial"))
    dataset = overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, budget)
    assert seen == [PRIMARY, REPLICA]
    assert budget.bytes_read == len(OSM)+len(b"partial")
    assert dataset.sources[0]["endpoint"] == REPLICA


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429])
def test_refusals_and_rate_limits_never_switch_servers(tmp_path, monkeypatch, status):
    seen = []

    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(status, headers={"Retry-After": "10"})

    install_transport(monkeypatch, respond)
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget())
    assert error.value.details["status"] == status
    assert seen == [PRIMARY]


@pytest.mark.parametrize("raw,code", [
    (b'<osm version="0.6"><remark>Query timed out</remark></osm>', "source_incomplete"),
    (b'<html>not OSM</html>', "source_schema"),
    (b'<osm version="0.6"><way id="10"><nd ref="1"/></way></osm>', "source_incomplete"),
])
def test_successful_but_invalid_data_is_rejected_without_replica(tmp_path, monkeypatch, raw, code):
    seen = []

    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=raw)

    install_transport(monkeypatch, respond)
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget())
    assert error.value.code == code and seen == [PRIMARY]


def test_oversized_response_does_not_switch_servers(tmp_path, monkeypatch):
    seen = []

    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=OSM)

    install_transport(monkeypatch, respond)
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget(180, 10))
    assert error.value.code == "source_too_large" and seen == [PRIMARY]


def test_dispatcher_database_failure_reported_as_html_uses_replica(tmp_path, monkeypatch):
    seen = []
    def respond(request):
        seen.append(str(request.url))
        body = (b'<html><title>OSM3S Response</title><p>Error: runtime error: open64: '
                b'2 No such file or directory /opt/osm/db//osm3s_osm_base Unix_Socket::7</p></html>')
        return httpx.Response(200, content=body if len(seen) == 1 else OSM)

    install_transport(monkeypatch, respond)
    result = overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget())
    assert seen == [PRIMARY, REPLICA] and result.sources[0]["endpoint"] == REPLICA


def test_custom_endpoint_keeps_its_existing_retries_and_never_uses_public_replica(tmp_path, monkeypatch):
    custom_url = "https://owned.example.test/api/interpreter"
    seen = []

    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(502)

    install_transport(monkeypatch, respond)
    spec = MapSpec(area={"center": [29, 41]}, source={"overpass_url": custom_url})
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(spec, BBOX, tmp_path, Budget())
    assert error.value.code == "source_unavailable"
    assert seen == [custom_url]*3


def test_exhausted_deadline_never_starts_a_replica_request(tmp_path, monkeypatch):
    clock, seen = [0.0], []
    monkeypatch.setattr(common.time, "monotonic", lambda: clock[0])

    def respond(request):
        seen.append(str(request.url))
        clock[0] = 61
        return httpx.Response(502)

    install_transport(monkeypatch, respond)
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget(60))
    assert error.value.code == "source_timeout" and seen == [PRIMARY]


def test_both_unavailable_endpoints_produce_a_bounded_transparent_failure(tmp_path, monkeypatch):
    seen = []

    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(504)

    install_transport(monkeypatch, respond)
    with pytest.raises(UmapError) as error:
        overpass.fetch_overpass(MapSpec(area={"center": [29, 41]}), BBOX, tmp_path, Budget())
    assert seen == [PRIMARY, REPLICA]
    assert error.value.code == "source_unavailable"
    assert error.value.details["status"] == 504
    assert [item["endpoint"] for item in error.value.details["attempts"]] == seen
