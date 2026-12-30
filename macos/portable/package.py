"""Package the self-contained universal Puppy app as a ZIP or macOS disk image."""
import argparse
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
from macos.build import BACKEND, IDENTIFIER, install

BUILD = ROOT / "build"
VERSION = "0.9.0"
RELEASE = f"Puppy-{VERSION}-macOS-Universal"
RUNTIMES = {a: BUILD / "mac-python" / f"cpython-3.12.13-macos-{a}-none" for a in ARCHES}
BINARY = "Contents/MacOS/Puppy"
WORKER = "Contents/Helpers/PuppyMonitor"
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
    # Keep the disk image source separate from compiler intermediates.
    app = temp / "payload/Puppy.app"
    resources = app / "Contents/Resources"
    backend = resources / "backend"
    ui = resources / "ui"
    backend.mkdir(parents=True)
    ui.mkdir()
    for name in BACKEND:
        shutil.copyfile(ROOT / name, backend / name)
    for name in ("index.html", "pulse.css", "pulse.js", "motion.css", "motion.js"):
        shutil.copyfile(HERE / "ui" / name, ui / name)
    with Image.open(ICONS) as icon:
        icon.save(resources / "Puppy.icns", format="ICNS")
        icon.resize((128, 128), Image.Resampling.LANCZOS).save(ui / "puppy.png")
    standard_library(resources / "lib/python312.zip")
    shutil.copyfile(RUNTIMES["aarch64"] / "lib/python3.12/LICENSE.txt", resources / "Python-License.txt")
    for name, data in [(BINARY, compile_gui(temp)), (WORKER, universal({
            arch: folder / "bin/python3.12" for arch, folder in RUNTIMES.items()}))]:
        out = app / name
        out.parent.mkdir()
        out.write_bytes(data)
        out.chmod(0o755)
    info = dict(CFBundleIdentifier=IDENTIFIER, CFBundleName="Puppy", CFBundleDisplayName="Puppy",
                CFBundleExecutable="Puppy", CFBundlePackageType="APPL", CFBundleIconFile="Puppy.icns",
                CFBundleShortVersionString=VERSION, CFBundleVersion="6", LSMinimumSystemVersion="13.0",
                NSAppleEventsUsageDescription="在终端中恢复你点击的 Claude Code 会话。",
                LSUIElement=True, NSHighResolutionCapable=True, NSPrincipalClass="NSApplication",
                CFBundleDevelopmentRegion="zh-Hans")
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    return app


def sign_and_verify(app, signer):
    if signer:
        subprocess.run([signer, "sign", "--timestamp-url", "none", app], check=True)
    else:
        # Sign nested code before sealing the enclosing bundle.
        for path in (app / WORKER, app):
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", path],
                           check=True)

    if sys.platform == "darwin":
        for binary in (BINARY, WORKER):
            subprocess.run(["/usr/bin/lipo", app / binary, "-verify_arch", "arm64", "x86_64"], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--all-architectures", app],
                       check=True)
    else:
        verify_app(app)


def make_dmg(app, dest):
    payload = app.parent
    (payload / "Applications").symlink_to("/Applications", target_is_directory=True)
    shutil.copyfile(HERE / "使用说明.txt", payload / "使用说明.txt")
    subprocess.run(["/usr/bin/hdiutil", "create", "-quiet", "-volname", "Puppy", "-fs", "HFS+",
                    "-format", "UDZO", "-srcfolder", payload, dest], check=True)
    subprocess.run(["/usr/bin/hdiutil", "verify", "-quiet", dest], check=True)


def make_zip(app, dest):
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
            add(archive, "Puppy.app/" + relative, path.read_bytes(), mode)
        add(archive, "使用说明.txt", (HERE / "使用说明.txt").read_bytes())
    with ZipFile(dest) as check:
        if check.testzip():
            raise RuntimeError("ZIP verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signer", type=Path)
    parser.add_argument("--dmg", action="store_true", help="在 macOS 上生成可直接打开的 Puppy.app 和 DMG")
    args = parser.parse_args()
    if args.dmg and sys.platform != "darwin":
        parser.error("生成 DMG 需要 macOS 上的 hdiutil。")
    for runtime in RUNTIMES.values():
        if not (runtime / "bin/python3.12").is_file():
            parser.error(f"缺少 {runtime}，请按 macos/portable/README.md 准备两种架构的 Python。")
    signer = args.signer
    if sys.platform != "darwin" and not signer:
        signer = next((BUILD / "mac-sign").rglob("rcodesign.exe"), None)
        if not signer:
            parser.error("请将 rcodesign.exe 放入 build/mac-sign 或使用 --signer 指定路径。")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        temp = Path(staging)
        app = assemble(temp)
        sign_and_verify(app, signer)
        if args.dmg:
            archive = temp / (RELEASE + ".dmg")
            make_dmg(app, archive)
            install(app, dist / app.name, disk_image=archive)
            output = dist / archive.name
            print(dist / app.name)
        else:
            archive = temp / (RELEASE + ".zip")
            make_zip(app, archive)
            output = archive.replace(dist / archive.name)
        print(output, output.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
