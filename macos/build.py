"""Build Puppy.app using SwiftPM and the Python interpreter running this file."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile


PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
# Preserve macOS preferences and upgrade identity across the display name change.
IDENTIFIER = "local.pulse.codex.sessions"
BACKEND = ("pulse.py", "pulse_alerts.py", "pulse_attention.py", "pulse_bridge.py",
           "pulse_display.py", "pulse_notices.py", "pulse_projects.py", "pulse_rpc.py", "pulse_rollout.py",
           "pulse_sources.py",
           "pulse_claude.py", "pulse_claude_demo.py", "pulse_antigravity.py", "pulse_antigravity_demo.py")


def assemble(folder: Path, executable: Path, python: Path) -> Path:
    app = folder / "Puppy.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    backend = resources / "backend"
    backend.mkdir(parents=True)
    binary = contents / "MacOS" / "Puppy"
    binary.parent.mkdir()
    shutil.copyfile(executable, binary)
    binary.chmod(0o755)
    for name in BACKEND:
        shutil.copyfile(ROOT / name, backend / name)
    info = {
        "CFBundleIdentifier": IDENTIFIER,
        "CFBundleExecutable": "Puppy",
        "CFBundleName": "Puppy",
        "CFBundleDisplayName": "Puppy",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.9.0",
        "CFBundleVersion": "6",
        "NSAppleEventsUsageDescription": "在终端中恢复你点击的 Claude Code 会话。",
        "LSMinimumSystemVersion": "13.0",
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "PuppyPython": str(python),
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    return app


def install(staged: Path, dest: Path, *, disk_image: Path | None = None) -> None:
    """Publish a verified app and, when requested, its matching DMG together."""
    previous = None
    if dest.is_symlink():
        raise RuntimeError(f"目标是符号链接，已保留原文件。{dest}")
    if dest.exists():
        metadata = dest / "Contents/Info.plist"
        if not metadata.is_file() or plistlib.loads(metadata.read_bytes()).get("CFBundleIdentifier") != IDENTIFIER:
            raise RuntimeError(f"目标不是本项目生成的应用，已保留原文件。{dest}")
        # Keep the previous app outside the caller's disposable staging area.
        # Even a second error during rollback must not delete that backup.
        previous = Path(tempfile.mkdtemp(prefix=".puppy-backup-", dir=dest.parent)) / dest.name
    installed = False
    try:
        if previous:
            dest.rename(previous)
        staged.rename(dest)
        installed = True
        if disk_image is not None:
            disk_image.replace(dest.parent / disk_image.name)
    except OSError:
        if installed:
            dest.rename(staged)
        if previous:
            if previous.exists():
                previous.rename(dest)
            previous.parent.rmdir()
        raise
    if previous:
        shutil.rmtree(previous.parent)


def build(check: bool = False) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("请在 macOS 13 或更新版本上构建 Puppy.app。")
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("请使用 Python 3.12 构建 Puppy.app。")
    import sqlite3  # noqa: F401 - the on-device backend needs this standard module

    swift = ["/usr/bin/xcrun", "swift"]
    if check:
        subprocess.run(swift + ["test"], cwd=PACKAGE, check=True)
    compile_cmd = swift + ["build", "-c", "release", "--product", "Puppy"]
    subprocess.run(compile_cmd, cwd=PACKAGE, check=True)
    bin_dir = subprocess.check_output(swift + ["build", "-c", "release", "--show-bin-path"],
                                      cwd=PACKAGE, text=True).strip()
    dist = PACKAGE / "dist"
    dist.mkdir(exist_ok=True)
    dest = dist / "Puppy.app"
    with tempfile.TemporaryDirectory(prefix="stage-", dir=dist) as stage:
        app = assemble(Path(stage), Path(bin_dir) / "Puppy", Path(sys.executable).absolute())
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", app], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app], check=True)
        subprocess.run([sys.executable, "-B", PACKAGE / "smoke.py", app], check=True)
        install(app, dest)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="成功后打开 Puppy.app")
    parser.add_argument("--check", action="store_true", help="同时运行 Swift 单元测试")
    args = parser.parse_args()
    try:
        app = build(args.check)
        print(f"已生成 {app}", flush=True)
        if args.run:
            launch = ["/usr/bin/open"]
            for key in ("CODEX_HOME", "DSH_HOME", "WORKBUDDY_HOME"):
                if os.environ.get(key):
                    home = Path(os.environ[key]).expanduser().resolve()
                    launch.extend(["--env", f"{key}={home}"])
            subprocess.run([*launch, app], check=True)
    except (RuntimeError, ImportError, OSError, subprocess.CalledProcessError, plistlib.InvalidFileException) as exc:
        print(f"Puppy 构建或启动失败。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
