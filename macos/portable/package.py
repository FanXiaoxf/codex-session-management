"""Make a universal macOS preview app from a Windows development checkout."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
from stat import S_IFREG
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

if __name__ == "__main__" and sys.version_info[:2] != (3, 12):
    raise SystemExit("请使用 Python 3.12 打包 macOS 通用版。")

from PIL import Image
from compiler import ARCHES, ROOT, HERE, compile_gui, universal
from verify import verify_app

sys.path.insert(0, str(ROOT))
from macos.build import BACKEND, IDENTIFIER

BUILD = ROOT / "build"
RELEASE = "Pulse-0.7.0-macOS-Universal.zip"
RUNTIMES = {a: BUILD / "mac-python" / f"cpython-3.12.13-macos-{a}-none" for a in ARCHES}
BINARY = "Contents/MacOS/Pulse"
WORKER = "Contents/Helpers/PulseMonitor"
ICONS = ROOT / "design/Pulse-Puppy/B-Letter.png"


def standard_library(output):
    """Package Python source only. The monitor's extension modules are built in."""
    lib = RUNTIMES["aarch64"] / "lib/python3.12"
    skip = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "venv",
            "ensurepip", "lib2to3", "turtle.py", "_sysconfigdata__darwin_darwin.py"}
    output.parent.mkdir()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(lib.rglob("*.py")):
            relative = path.relative_to(lib)
            if not skip.intersection(relative.parts) and not relative.parts[0].startswith("config-"):
                archive.write(path, relative.as_posix())


def assemble(temp):
    app = temp / "Pulse.app"
    resources = app / "Contents/Resources"
    backend = resources / "backend"
    ui = resources / "ui"
    backend.mkdir(parents=True)
    ui.mkdir()
    for name in BACKEND:
        shutil.copyfile(ROOT / name, backend / name)
    for name in ("index.html", "pulse.css", "pulse.js"):
        shutil.copyfile(HERE / "ui" / name, ui / name)
    with Image.open(ICONS) as icon:
        icon.save(resources / "Pulse.icns", format="ICNS")
        icon.resize((128, 128), Image.Resampling.LANCZOS).save(ui / "puppy.png")
    standard_library(resources / "lib/python312.zip")
    shutil.copyfile(RUNTIMES["aarch64"] / "lib/python3.12/LICENSE.txt", resources / "Python-License.txt")
    for name, data in [(BINARY, compile_gui(temp)), (WORKER, universal({
            arch: folder / "bin/python3.12" for arch, folder in RUNTIMES.items()}))]:
        out = app / name
        out.parent.mkdir()
        out.write_bytes(data)
        out.chmod(0o755)
    info = dict(CFBundleIdentifier=IDENTIFIER, CFBundleName="Pulse", CFBundleDisplayName="Pulse",
                CFBundleExecutable="Pulse", CFBundlePackageType="APPL", CFBundleIconFile="Pulse.icns",
                CFBundleShortVersionString="0.7.0", CFBundleVersion="3", LSMinimumSystemVersion="13.0",
                LSUIElement=True, NSHighResolutionCapable=True, NSPrincipalClass="NSApplication",
                CFBundleDevelopmentRegion="zh-Hans")
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    return app


def distribute(app, dest):
    def add(archive, name, data, mode=0o644):
        entry = ZipInfo(name)
        entry.create_system = 3
        entry.external_attr = (S_IFREG | mode) << 16
        archive.writestr(entry, data, compress_type=ZIP_DEFLATED)

    with ZipFile(dest, "w") as archive:
        for path in sorted(app.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(app).as_posix()
            mode = 0o755 if relative in (BINARY, WORKER) else 0o644
            add(archive, "Pulse.app/" + relative, path.read_bytes(), mode)
        add(archive, "使用说明.txt", (HERE / "使用说明.txt").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signer", type=Path)
    args = parser.parse_args()
    signer = args.signer or next((BUILD / "mac-sign").rglob("rcodesign.exe"))
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as staging:
        temp = Path(staging)
        app = assemble(temp)
        subprocess.run([signer, "sign", "--timestamp-url", "none", app], check=True)
        # Ad-hoc signatures contain no certificate CMS. Check their code
        # directories and resource envelope directly, including both slices.
        verify_app(app)
        archive = temp / RELEASE
        distribute(app, archive)
        with ZipFile(archive) as check:
            if check.testzip():
                raise RuntimeError("ZIP verification failed")
        os.replace(archive, dist / RELEASE)
        print(dist / RELEASE, (dist / RELEASE).stat().st_size, "bytes")


if __name__ == "__main__":
    main()
