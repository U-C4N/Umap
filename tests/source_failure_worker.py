"""Test-only acquisition worker: one real UmapError, then deterministic local data."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main():
    from umap_art import sources
    from umap_art.errors import UmapError
    from umap_art.models import Dataset, Feature
    from umap_art.worker import main as worker_main

    marker = Path(sys.argv[1])

    def controlled_acquisition(spec, bbox, *, cache_dir=None):
        attempts = json.loads(marker.read_text("utf-8")) if marker.exists() else []
        attempts.append({"status": 502 if not attempts else 200, "bbox": list(bbox)})
        marker.write_text(json.dumps(attempts), encoding="utf-8")
        if len(attempts) == 1:
            raise UmapError("source_unavailable", "Provider returned HTTP 502", {
                "status": 502, "url": "https://overpass-api.de/api/interpreter"})
        west, south, east, north = bbox
        cx, cy = (west+east)/2, (south+north)/2
        dx, dy = (east-west)/20, (north-south)/20
        return Dataset(bbox=bbox, sources=[{"provider": "synthetic-test", "license": "CC0",
                       "attribution": "Controlled local acquisition fixture"}], features=[Feature(
            id="test:recovered-building", layer="buildings", properties={"building": "yes"},
            geometry={"type": "Polygon", "coordinates": [[[cx-dx, cy-dy], [cx+dx, cy-dy],
                       [cx+dx, cy+dy], [cx-dx, cy+dy], [cx-dx, cy-dy]]]})])

    sources.acquire = controlled_acquisition
    worker_main()


if __name__ == "__main__":
    main()
