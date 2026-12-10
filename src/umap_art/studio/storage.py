"""Bounded uploads and durable, inert Studio drafts inside one workspace."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import unicodedata
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..errors import UmapError
from ..places import store_photo
from ..storage import atomic_json, canonical, file_hash

MiB = 1024**2
UPLOAD_LIMITS = {"photo": 20*MiB, "csv": 128*1024, "recipe": MiB,
                 "snapshot": 256*MiB, "zip": 512*MiB, "file": 256*MiB}
_ASSET = re.compile(r"asset_[a-f0-9]{64}\Z")
_DRAFT = re.compile(r"draft_[a-f0-9]{32}\Z")


def relative_name(value: str) -> str:
    """Use the same portable path rules for archives and folder uploads."""
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise UmapError("INVALID_PROJECT_PATH", "Expected a bounded relative project filename")
    name = unicodedata.normalize("NFC", value.replace("\\", "/"))
    windows = PureWindowsPath(name)
    parts = name.split("/")
    reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                *(f"lpt{i}" for i in range(1, 10))}
    if (windows.drive or windows.root or PurePosixPath(name).is_absolute()
            or any(part in ("", ".", "..") or part[-1:] in (".", " ")
                   or part.split(".")[0].casefold() in reserved
                   or any(ord(c) < 32 or c in ':<>"|?*' for c in part) for part in parts)):
        raise UmapError("INVALID_PROJECT_PATH", "Project paths must stay inside the selected project")
    return name


class StudioStore:
    def __init__(self, workspace):
        self.workspace = workspace
        self.root = workspace._safe(workspace.root / ".studio")
        self.root.mkdir(parents=True, exist_ok=True)
        self._guard = threading.RLock()
        self._registered: dict[tuple, dict] = {}

    def _path(self, *parts) -> Path:
        return self.workspace._safe(self.root.joinpath(*parts))

    def begin_upload(self, kind: str, name: str) -> Path:
        if kind not in UPLOAD_LIMITS:
            raise UmapError("INVALID_UPLOAD", "Unsupported upload kind")
        relative_name(name)
        directory = self._path("uploads")
        directory.mkdir(parents=True, exist_ok=True)
        return self._path("uploads", f".{uuid.uuid4().hex}.tmp")

    def finish_upload(self, path: Path, kind: str, name: str) -> dict:
        path = self.workspace._safe(path)
        if path.stat().st_size > UPLOAD_LIMITS[kind]:
            raise UmapError("UPLOAD_TOO_LARGE", "Upload exceeds the documented size limit")
        try:
            if kind == "photo":
                target = store_photo(path, self.workspace._safe(self.workspace.root / "photos"))
                return self.register(target, "photo", name)
            digest = file_hash(path)
            target = self._path("uploads", digest)
            if not target.exists():
                path.replace(target)
            return self.register(target, kind, name)
        finally:
            path.unlink(missing_ok=True)

    @staticmethod
    def public_asset(value: dict) -> dict:
        return {key: value[key] for key in ("asset_id", "name", "kind", "sha256", "size_bytes")}

    def register(self, path: Path, kind: str, name: str | None = None) -> dict:
        path = self.workspace._safe(path)
        if not path.is_file() or kind not in UPLOAD_LIMITS:
            raise UmapError("ASSET_NOT_FOUND", "The selected project asset is unavailable")
        stat = path.stat()
        if stat.st_size > UPLOAD_LIMITS[kind]:
            raise UmapError("UPLOAD_TOO_LARGE", "Project asset exceeds the documented size limit")
        key = (str(path), kind, stat.st_size, stat.st_mtime_ns)
        with self._guard:
            if key in self._registered:
                return self.public_asset(self._registered[key])
            sha = file_hash(path)
            identity = "asset_" + hashlib.sha256(f"{kind}:{sha}".encode()).hexdigest()
            value = {"asset_id": identity, "name": relative_name(name or path.name),
                     "kind": kind, "sha256": sha, "size_bytes": stat.st_size,
                     "path": path.relative_to(self.workspace.root).as_posix()}
            atomic_json(self._path("assets", f"{identity}.json"), value)
            self._registered[key] = value
            return self.public_asset(value)

    def asset(self, identity: str, *, kinds: tuple[str, ...] | None = None) -> dict:
        if not isinstance(identity, str) or not _ASSET.fullmatch(identity):
            raise UmapError("ASSET_NOT_FOUND", "Unknown asset identifier")
        path = self._path("assets", f"{identity}.json")
        if not path.is_file():
            raise UmapError("ASSET_NOT_FOUND", "The selected asset is unavailable")
        value = json.loads(path.read_text(encoding="utf-8"))
        target = self.workspace._safe(value["path"])
        if not target.is_file():
            raise UmapError("ASSET_NOT_FOUND", "The selected asset is unavailable")
        if kinds and value["kind"] not in kinds:
            raise UmapError("INVALID_ASSET", "The asset has the wrong file type for this field")
        return {**value, "local_path": target}

    def resolve_ref(self, reference: str, *, kinds: tuple[str, ...]) -> str:
        if not isinstance(reference, str) or not reference.startswith("asset:"):
            raise UmapError("INVALID_ASSET", "Select or upload an asset instead of a filesystem path")
        return str(self.asset(reference[6:], kinds=kinds)["local_path"])

    def resolve_spec(self, value: dict) -> dict:
        raw = json.loads(canonical(value))
        source = raw.get("source")
        if isinstance(source, dict) and source.get("snapshot"):
            source["snapshot"] = self.resolve_ref(source["snapshot"], kinds=("snapshot", "file"))
        return self.resolve_changes(raw)

    def resolve_changes(self, value: dict) -> dict:
        raw = json.loads(canonical(value))
        if isinstance(raw.get("places"), list):
            for place in raw["places"]:
                if isinstance(place, dict) and place.get("reference_photo"):
                    place["reference_photo"] = self.resolve_ref(
                        place["reference_photo"], kinds=("photo",))
        return raw

    def public_spec(self, value: dict) -> dict:
        raw = json.loads(canonical(value))
        source = raw.get("source", {})
        if source.get("snapshot"):
            asset = self.register(Path(source["snapshot"]), "snapshot")
            source["snapshot"] = "asset:" + asset["asset_id"]
        for place in raw.get("places", []):
            if place.get("reference_photo"):
                asset = self.register(Path(place["reference_photo"]), "photo")
                place["reference_photo"] = "asset:" + asset["asset_id"]
        return raw

    def _draft_path(self, identity: str) -> Path:
        if not isinstance(identity, str) or not _DRAFT.fullmatch(identity):
            raise UmapError("DRAFT_NOT_FOUND", "Unknown draft")
        return self._path("drafts", f"{identity}.json")

    def draft(self, identity: str) -> dict:
        with self._guard:
            path = self._draft_path(identity)
            if not path.is_file():
                raise UmapError("DRAFT_NOT_FOUND", "Draft not found")
            return json.loads(path.read_text(encoding="utf-8"))

    def save_draft(self, value: dict, identity: str | None = None) -> dict:
        if not isinstance(value.get("spec"), dict) or not isinstance(value.get("ui", {}), dict):
            raise UmapError("INVALID_DRAFT", "Draft spec and UI state must be objects")
        if len(canonical(value)) > MiB:
            raise UmapError("UPLOAD_TOO_LARGE", "Draft exceeds one MiB")
        with self._guard:
            if identity:
                previous = self.draft(identity)
                if type(value.get("draft_version")) is not int or (
                        value["draft_version"] != previous["draft_version"]):
                    raise UmapError("DRAFT_CONFLICT", "Draft changed; reload it before saving")
                version = previous["draft_version"] + 1
            else:
                identity, version, previous = "draft_" + uuid.uuid4().hex, 1, {}
            record = {"draft_id": identity, "draft_version": version,
                      "map_id": value.get("map_id", previous.get("map_id")),
                      "base_revision": value.get("base_revision", previous.get("base_revision")),
                      "spec": value["spec"], "ui": value.get("ui", {}), "updated_at": time.time()}
            atomic_json(self._draft_path(identity), record)
            return record

    def list_drafts(self) -> list[dict]:
        with self._guard:
            values = []
            for path in self._path("drafts").glob("draft_*.json"):
                value = self.draft(path.stem)
                values.append({key: value[key] for key in
                               ("draft_id", "draft_version", "map_id", "base_revision", "updated_at")} |
                              {"title": value["spec"].get("title", "Umap")})
            return sorted(values, key=lambda value: value["updated_at"], reverse=True)

    def delete_draft(self, identity: str):
        with self._guard:
            self.draft(identity)
            self._draft_path(identity).unlink()
