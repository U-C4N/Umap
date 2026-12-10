# The console bootloader preserves piped worker stdin; hide-early avoids a
# terminal window for the desktop entry. Windowed=True would set stdin=None.
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = Path(os.environ["UMAP_BUILD_ROOT"]).resolve()
packaging = root / "packaging" / "windows"
package = root / "src" / "umap_art"
datas = []
for path in package.rglob("*"):
    if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
        # .py files are needed by the engine's implementation/content hashes.
        datas.append((str(path), str(Path("umap_art") / path.relative_to(package).parent)))
for distribution in ("umap-art", "pydantic", "httpx", "shapely", "pyproj", "matplotlib",
                     "osmium", "pyarrow", "platformdirs", "filelock", "pillow", "starlette",
                     "uvicorn"):
    datas += copy_metadata(distribution)
datas += collect_data_files("certifi")

hidden = collect_submodules("umap_art", filter=lambda name: name not in {
    "umap_art.__main__", "umap_art.mcp_server"})
hidden += ["uvicorn.logging", "uvicorn.loops.asyncio", "uvicorn.lifespan.on",
           "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl",
           "uvicorn.protocols.websockets.auto", "uvicorn.protocols.websockets.wsproto_impl",
           "uvicorn.protocols.websockets.websockets_impl", "pyarrow.compute", "pyarrow.parquet",
           "matplotlib.backends.backend_agg", "matplotlib.backends.backend_svg",
           "matplotlib.backends.backend_pdf"]
a = Analysis([str(packaging / "entry.py")], pathex=[str(root / "src")],
    binaries=[], datas=datas, hiddenimports=hidden, hookspath=[],
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
    runtime_hooks=[str(packaging / "runtime_hook.py")],
    excludes=["mcp", "fastmcp", "pytest", "tkinter", "IPython", "jupyterlab", "scipy",
              "pandas", "PySide6", "PyQt5", "PyQt6"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="UmapStudio", debug=False,
    bootloader_ignore_signals=False, strip=False, upx=False, console=True,
    hide_console="hide-early", icon=os.environ["UMAP_BUILD_ICON"],
    version=os.environ["UMAP_BUILD_VERSION_FILE"])
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="UmapStudio")
