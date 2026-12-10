"""Import portable projects without trusting archive paths or embedded outputs."""
from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
import zipfile
from importlib.resources import files
from pathlib import Path, PurePosixPath

from ..errors import UmapError
from ..models import MapSpec
from ..places import read_places_csv, store_photo
from ..service import load_snapshot
from ..storage import canonical, digest
from .storage import MiB, StudioStore, relative_name

MAX_MEMBERS = 1024
MAX_EXPANDED = 1024*MiB
MAX_REQUIRED = 512*MiB


def _copy(source, destination: Path, limit: int, *, counter: list[int]) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    sha, size = hashlib.sha256(), 0
    with destination.open("xb") as target:
        while chunk := source.read(1024*1024):
            size += len(chunk)
            counter[0] += len(chunk)
            if size > limit or counter[0] > MAX_REQUIRED:
                raise UmapError("PROJECT_TOO_LARGE", "Required project files exceed the import budget")
            target.write(chunk)
            sha.update(chunk)
    return sha.hexdigest()


def _references(recipe: dict, recipe_path: str) -> tuple[str | None, list[str]]:
    parent = PurePosixPath(recipe_path).parent

    def ref(value):
        return relative_name(str(parent / relative_name(value)))

    source = recipe.get("source", {})
    snapshot = source.get("snapshot") if isinstance(source, dict) else None
    photos = []
    for place in recipe.get("places", []):
        if isinstance(place, dict) and place.get("reference_photo"):
            photos.append(ref(place["reference_photo"]))
    return ref(snapshot) if snapshot else None, photos


def _load_recipe(data: bytes) -> dict:
    if len(data) > MiB:
        raise UmapError("PROJECT_TOO_LARGE", "Recipe exceeds one MiB")
    value = json.loads(data.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise UmapError("INVALID_PROJECT", "Recipe must be a JSON object")
    MapSpec.model_validate(value)
    return value


def _finish(store: StudioStore, stage: Path, recipe: dict, recipe_path: str,
            identity: str, request_id: str | None) -> dict:
    snapshot, photos = _references(recipe, recipe_path)
    raw = json.loads(canonical(recipe))
    if snapshot:
        data, _ = load_snapshot(stage / snapshot)
        limits = MapSpec.model_validate(raw).limits
        if len(data.features) > limits.max_features:
            raise UmapError("FEATURE_LIMIT", "Imported dataset exceeds the recipe feature budget")
    for photo in set(photos):
        store_photo(stage / photo, store.workspace._safe(store.workspace.root / "photos"))
    target = store._path("projects", identity)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        stage.replace(target)
    raw.setdefault("source", {})
    raw["source"]["snapshot"] = str(target / snapshot) if snapshot else None
    raw["source"]["offline"] = bool(snapshot)
    parent = PurePosixPath(recipe_path).parent
    for place in raw.get("places", []):
        if place.get("reference_photo"):
            ref = relative_name(str(parent / relative_name(place["reference_photo"])))
            place["reference_photo"] = str(store_photo(target / ref,
                store.workspace._safe(store.workspace.root / "photos")))
    if not snapshot:
        # Opening a recipe is not an instruction to acquire new public data.
        return {"needs_data": True, "spec": store.public_spec(raw)}
    return store.workspace.create_map(raw, request_id=request_id,
        render_options={"profile": "preview", "page_id": None, "owner": "studio"})


def import_project(store: StudioStore, payload: dict) -> dict:
    staging = store._path("staging")
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="import-", dir=staging) as temporary:
            stage = Path(temporary) / "project"
            stage.mkdir()
            if payload.get("zip_asset_id"):
                asset = store.asset(payload["zip_asset_id"], kinds=("zip",))
                if asset["local_path"].stat().st_size > 512*MiB:
                    raise UmapError("PROJECT_TOO_LARGE", "ZIP exceeds 512 MiB")
                with zipfile.ZipFile(asset["local_path"]) as archive:
                    members, expanded = {}, 0
                    infos = archive.infolist()
                    if len(infos) > MAX_MEMBERS:
                        raise UmapError("PROJECT_TOO_LARGE", "ZIP contains too many members")
                    seen = set()
                    for info in infos:
                        name = relative_name(info.filename.rstrip("/") if info.is_dir() else info.filename)
                        if name.casefold() in seen:
                            raise UmapError("INVALID_PROJECT", "ZIP has duplicate or case-colliding names")
                        seen.add(name.casefold())
                        mode = info.external_attr >> 16
                        if stat.S_ISLNK(mode) or info.flag_bits & 1:
                            raise UmapError("INVALID_PROJECT", "Linked or encrypted ZIP members are unsupported")
                        expanded += info.file_size
                        if expanded > MAX_EXPANDED:
                            raise UmapError("PROJECT_TOO_LARGE", "Expanded ZIP exceeds one GiB")
                        if not info.is_dir():
                            members[name] = info
                    recipe_path = payload.get("recipe_path")
                    if recipe_path:
                        recipe_path = relative_name(recipe_path)
                    else:
                        candidates = [name for name in members if PurePosixPath(name).name == "recipe.json"]
                        if len(candidates) != 1:
                            raise UmapError("INVALID_PROJECT", "ZIP must contain exactly one recipe.json")
                        recipe_path = candidates[0]
                    if recipe_path not in members or members[recipe_path].file_size > MiB:
                        raise UmapError("INVALID_PROJECT", "Recipe is missing or too large")
                    recipe = _load_recipe(archive.read(members[recipe_path]))
                    snapshot, photos = _references(recipe, recipe_path)
                    required = {recipe_path: MiB, **({snapshot: 256*MiB} if snapshot else {})}
                    required.update({name: 20*MiB for name in photos})
                    counter = [0]
                    for name, limit in required.items():
                        if name not in members:
                            raise UmapError("PROJECT_FILE_MISSING", f"Select the referenced file: {name}", {"path": name})
                        if members[name].file_size > limit:
                            raise UmapError("PROJECT_TOO_LARGE", f"Project file exceeds its size limit: {name}")
                        with archive.open(members[name]) as source:
                            _copy(source, stage / name, limit, counter=counter)
                    identity = digest({"zip": asset["sha256"], "recipe": recipe_path})
            else:
                entries = payload.get("files")
                if not isinstance(entries, list) or not entries or len(entries) > MAX_MEMBERS:
                    raise UmapError("INVALID_PROJECT", "Select a recipe and its project files")
                members = {}
                names, expanded = set(), 0
                for item in entries:
                    name = relative_name(item["path"])
                    if name.casefold() in names:
                        raise UmapError("INVALID_PROJECT", "Project has duplicate or case-colliding names")
                    names.add(name.casefold())
                    asset = store.asset(item["asset_id"])
                    expanded += asset["size_bytes"]
                    if expanded > MAX_EXPANDED:
                        raise UmapError("PROJECT_TOO_LARGE", "Selected files exceed one GiB")
                    members[name] = asset
                recipe_path = relative_name(payload.get("recipe_path", "recipe.json"))
                if recipe_path not in members:
                    raise UmapError("PROJECT_FILE_MISSING", "Select the recipe file", {"path": recipe_path})
                recipe = _load_recipe(members[recipe_path]["local_path"].read_bytes())
                snapshot, photos = _references(recipe, recipe_path)
                required = {recipe_path: MiB, **({snapshot: 256*MiB} if snapshot else {})}
                required.update({name: 20*MiB for name in photos})
                counter = [0]
                for name, limit in required.items():
                    if name not in members:
                        raise UmapError("PROJECT_FILE_MISSING", f"Select the referenced file: {name}", {"path": name})
                    with members[name]["local_path"].open("rb") as source:
                        sha = _copy(source, stage / name, limit, counter=counter)
                    if sha != members[name]["sha256"]:
                        raise UmapError("ASSET_INTEGRITY", "An uploaded file changed after validation")
                identity = digest({name: members[name]["sha256"] for name in sorted(required)})
            return _finish(store, stage, recipe, recipe_path, identity, payload.get("request_id"))
    except UmapError:
        raise
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, RuntimeError) as exc:
        raise UmapError("INVALID_PROJECT", f"Cannot import project: {exc}") from exc


def demo_project(store: StudioStore, preset: str, request_id: str | None) -> dict:
    from ..demo import PRESETS
    if preset not in PRESETS:
        raise UmapError("INVALID_PRESET", "Select one of the five supported presets")
    resources = files("umap_art").joinpath("examples", "kadikoy")
    recipe = json.loads(resources.joinpath(f"{preset}.json").read_text(encoding="utf-8"))
    snapshot, photos = _references(recipe, "recipe.json")
    identity = digest({"demo": preset, "recipe": recipe,
                       "snapshot": hashlib.sha256(resources.joinpath(snapshot).read_bytes()).hexdigest()})
    staging = store._path("staging")
    staging.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="demo-", dir=staging) as temporary:
        stage = Path(temporary) / "project"
        stage.mkdir()
        for name in {snapshot, *photos}:
            target = stage / relative_name(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with resources.joinpath(*PurePosixPath(name).parts).open("rb") as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
        (stage / "recipe.json").write_bytes(canonical(recipe))
        return _finish(store, stage, recipe, "recipe.json", identity, request_id)


def csv_places(store: StudioStore, payload: dict) -> dict:
    asset = store.asset(payload["asset_id"], kinds=("csv",))
    if asset["size_bytes"] > 128*1024:
        raise UmapError("UPLOAD_TOO_LARGE", "CSV exceeds 128 KiB")
    # Resolve sidecars by their selected relative names, never by filesystem paths
    # found in the CSV. Parsing from an isolated directory preserves CSV semantics.
    staging = store._path("staging")
    staging.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="csv-", dir=staging) as temporary:
        directory = Path(temporary)
        path = directory / "places.csv"
        shutil.copyfile(asset["local_path"], path)
        places = read_places_csv(path)
        selected = {}
        for entry in payload.get("files", []):
            name = relative_name(entry["path"])
            if name.casefold() in selected:
                raise UmapError("INVALID_PROJECT", "Selected photo names collide")
            selected[name.casefold()] = store.asset(entry["asset_id"], kinds=("photo", "file"))
        result = []
        for place in places:
            if place.reference_photo:
                photo = Path(place.reference_photo)
                if not photo.is_relative_to(directory):
                    raise UmapError("INVALID_PROJECT_PATH", "CSV photo must be inside the selected project")
                name = relative_name(photo.relative_to(directory).as_posix())
                item = selected.get(name.casefold())
                if item is None:
                    raise UmapError("PROJECT_FILE_MISSING", f"Select the CSV reference photo: {name}", {"path": name})
                pinned = store_photo(item["local_path"], store.workspace._safe(store.workspace.root / "photos"))
                place.reference_photo = "asset:" + store.register(pinned, "photo", name)["asset_id"]
            result.append(place.model_dump(mode="json"))
        return {"places": result, "issues": []}
