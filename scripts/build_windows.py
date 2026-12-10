"""Build and verify an independent Windows x64 portable Studio directory."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

PINNED_BUILD = {"pyinstaller": "6.22.3", "pyinstaller-hooks-contrib": "2026.9"}


def source_version(root: Path) -> str:
    tree = ast.parse((root / "src/umap_art/__init__.py").read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__"
            for target in statement.targets
        ):
            return ast.literal_eval(statement.value)
    raise RuntimeError("Source __version__ was not found")


def version_resource(version: str) -> str:
    pieces = tuple(int(part) for part in version.split("."))
    fixed = (pieces + (0, 0, 0, 0))[:4]
    return f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers={fixed!r}, prodvers={fixed!r}, mask=0x3f,
                   flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Umap contributors'),
    StringStruct('FileDescription', 'Umap Studio — local map design'),
    StringStruct('FileVersion', '{version}'),
    StringStruct('InternalName', 'UmapStudio'),
    StringStruct('LegalCopyright', 'MIT — Umap contributors'),
    StringStruct('OriginalFilename', 'UmapStudio.exe'),
    StringStruct('ProductName', 'Umap Studio'),
    StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
'''


def create_icon(path: Path, root: Path):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((5, 5, 251, 251), radius=55, fill="#12685e")
    font = ImageFont.truetype(str(root / "src/umap_art/assets/fonts/SpaceGrotesk-Bold.ttf"), 216)
    draw.text((40, -26), "u", font=font, fill="#ffffff", stroke_width=0)
    draw.ellipse((192, 183, 214, 205), fill="#d8ab67")
    image.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                                         (128, 128), (256, 256)])


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_bundle(directory: Path):
    import pefile

    executable = directory / "UmapStudio.exe"
    pe = pefile.PE(str(executable), fast_load=True)
    try:
        if pe.FILE_HEADER.Machine != 0x8664 or pe.OPTIONAL_HEADER.Subsystem != 3:
            raise RuntimeError("Expected x64 console bootloader (worker stdin must remain available)")
    finally:
        pe.close()
    required = ["_internal/umap_art/studio/static/index.html",
                "_internal/umap_art/studio/static/app.js",
                "_internal/umap_art/assets/fonts/SpaceGrotesk-Regular.ttf",
                "_internal/umap_art/examples/kadikoy/snapshot.json",
                "_internal/umap_art/desktop.py", "_internal/umap_art/service.py"]
    missing = [name for name in required if not (directory / name).is_file()]
    if missing:
        raise RuntimeError("Missing frozen files: " + ", ".join(missing))
    if not list((directory / "_internal").glob("python3*.dll")):
        raise RuntimeError("Python runtime was not bundled")


def run_self_test(executable: Path, output: Path) -> dict:
    environment = os.environ.copy()
    # Deliberately remove all Python installations and development tools from
    # PATH. The bundled interpreter, native DLLs and resources must stand alone.
    windows = Path(environment.get("SystemRoot", r"C:\Windows"))
    environment.update(PATH=os.pathsep.join([str(windows / "System32"), str(windows)]),
        PYTHONHOME="", PYTHONPATH="", UMAP_CACHE_DIR=str(output / "cache"),
        MPLCONFIGDIR=str(output / "matplotlib"))
    result = subprocess.run([str(executable), "--self-test", "--output", str(output)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env=environment, cwd=executable.parent, creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=1200, check=False)
    report_path = output / "self-test.json"
    if not report_path.is_file():
        raise RuntimeError("Frozen self-test did not write its report:\n" +
                           result.stdout.decode("utf-8", errors="replace")[-6000:])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if result.returncode or not report.get("passed") or not report.get("frozen"):
        raise RuntimeError("Frozen self-test failed:\n" + json.dumps(report, indent=2))
    return report


def checked_child(parent: Path, child: Path):
    parent, child = parent.resolve(), child.resolve()
    if not child.is_relative_to(parent) or child == parent:
        raise RuntimeError(f"Build target must be inside {parent}: {child}")
    return child


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--dist-dir", type=Path)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--skip-self-test", action="store_true")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt" or platform.machine().lower() not in {"amd64", "x86_64"}:
        parser.error("Build this artifact on 64-bit Windows with 64-bit Python")
    for distribution, version in PINNED_BUILD.items():
        if importlib.metadata.version(distribution) != version:
            parser.error(f"Install packaging/windows/requirements-build.txt: {distribution}=={version}")
    root = args.source_root.resolve()
    version = source_version(root)
    if importlib.metadata.version("umap-art") != version:
        parser.error("Install this version of umap-art[studio] into the build environment first")
    dist = (args.dist_dir or root / "dist").resolve()
    work = (args.work_dir or root / ".cache" / "windows-build").resolve()
    identifier = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    operation = checked_child(work, work / identifier)
    operation.mkdir(parents=True)
    dist.mkdir(parents=True, exist_ok=True)
    icon = operation / "umap.ico"
    create_icon(icon, root)
    version_file = operation / "version.txt"
    version_file.write_text(version_resource(version), encoding="utf-8")
    environment = os.environ.copy()
    environment.update(UMAP_BUILD_ROOT=str(root), UMAP_BUILD_ICON=str(icon),
        UMAP_BUILD_VERSION_FILE=str(version_file), PYINSTALLER_CONFIG_DIR=str(work / "pyinstaller-cache"))
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath",
        str(operation / "dist"), "--workpath", str(operation / "build"),
        str(root / "packaging/windows/UmapStudio.spec")]
    log = operation / "build.log"
    print(f"Building Umap Studio {version}; log: {log}", flush=True)
    with log.open("wb") as stream:
        result = subprocess.run(command, env=environment, cwd=root,
            stdout=stream, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            check=False)
    if result.returncode:
        raise RuntimeError("PyInstaller failed:\n" + log.read_text(
            encoding="utf-8", errors="replace")[-10000:])
    built = checked_child(operation, operation / "dist" / "UmapStudio")
    validate_bundle(built)
    shutil.copy2(root / "packaging/windows/README.txt", built / "README.txt")
    shutil.copy2(root / "LICENSE", built / "LICENSE.txt")
    report = None
    if not args.skip_self_test:
        print("Testing all five presets and full export with Python removed from PATH…", flush=True)
        # The job pipeline has several UUID directories. Keep acceptance data
        # short even when the builder itself runs in a nested git worktree.
        # This does not depend on changing Windows' long-path registry policy.
        acceptance = checked_child(root / ".cache", root / ".cache" / ("w-" + uuid.uuid4().hex[:8]))
        report = run_self_test(built / "UmapStudio.exe", acceptance)
        shutil.copy2(acceptance / "self-test.json", built / "self-test.json")
    manifest = {"generator": "umap-windows-build", "version": version, "target": "windows-x64",
        "python": sys.version, "build_dependencies": PINNED_BUILD,
        "self_test_passed": bool(report and report["passed"]),
        "files": [{"path": p.relative_to(built).as_posix(), "size_bytes": p.stat().st_size,
                   "sha256": file_hash(p)} for p in sorted(built.rglob("*")) if p.is_file()]}
    (built / "build-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    destination = checked_child(dist, dist / "UmapStudio")
    if destination.exists():
        marker = destination / "build-manifest.json"
        if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")).get(
                "generator") != "umap-windows-build":
            raise RuntimeError(f"Refusing to replace an unrecognized directory: {destination}")
        # Preserve the prior build. Never recursively delete a computed target.
        previous = checked_child(operation, operation / "previous-UmapStudio")
        destination.rename(previous)
    built.rename(destination)
    if not args.no_zip:
        archive = checked_child(dist, dist / f"UmapStudio-{version}-windows-x64.zip")
        temporary = checked_child(operation, operation / "portable.zip")
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for path in sorted(destination.rglob("*")):
                if path.is_file():
                    output.write(path, Path("UmapStudio") / path.relative_to(destination))
        os.replace(temporary, archive)
        print(f"Portable ZIP: {archive}", flush=True)
    print(f"Ready: {destination / 'UmapStudio.exe'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
