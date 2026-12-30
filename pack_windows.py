"""Build the single-file Windows x64 Puppy application and a shareable ZIP."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED

from pulse_desktop import ROOT, SOURCE, build, require_python312


PYTHON = "python-3.12.10-embed-amd64.zip"
URL = "https://www.python.org/ftp/python/3.12.10/" + PYTHON
SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
BACKEND = ("pulse.py", "pulse_alerts.py", "pulse_attention.py", "pulse_bridge.py",
           "pulse_display.py", "pulse_notices.py", "pulse_projects.py", "pulse_rpc.py",
           "pulse_rollout.py", "pulse_sources.py", "pulse_claude.py", "pulse_claude_demo.py", "pulse_antigravity.py",
           "pulse_antigravity_demo.py", "approval_probe.py")
VERSION = ElementTree.parse(SOURCE / "Puppy.manifest").find("{*}assemblyIdentity").get("version")
ARCHIVE = f"Puppy-{VERSION.rsplit('.', 1)[0]}-Windows-x64.zip"


def runtime_archive():
    cache = ROOT / "build" / PYTHON
    if not cache.is_file():
        print("Downloading", URL, flush=True)
        with urlopen(URL, timeout=60) as response:
            data = response.read()
        if sha256(data).hexdigest() != SHA256:
            raise ValueError("Downloaded Python archive failed SHA-256 verification")
        cache.write_bytes(data)
    if sha256(cache.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"Invalid Python archive. Replace {cache} with {URL}")
    return cache


def payload(runtime, output):
    # Start from the verified, isolated embeddable distribution. Never scan the
    # checkout, the developer's installed Python packages or the Codex profile.
    shutil.copyfile(runtime, output)
    with ZipFile(output, "a") as archive:
        for name in BACKEND:
            archive.writestr(ZipInfo(name), (ROOT / name).read_bytes(), compress_type=ZIP_DEFLATED)
        lines = []
        for name in archive.namelist():
            digest = sha256(archive.read(name)).hexdigest().upper()
            lines.append(f"{digest}  {name}\n")
        archive.writestr(ZipInfo("SHA256SUMS"), "".join(lines))


def share_zip(exe, runtime, output):
    guide = (ROOT / "windows" / "使用说明.txt").read_text(encoding="utf-8")
    with ZipFile(runtime) as python, ZipFile(output, "w", ZIP_DEFLATED) as share:
        share.write(exe, "Puppy/Puppy.exe", compress_type=ZIP_STORED)
        share.writestr("Puppy/使用说明.txt", guide.replace("\n", "\r\n").encode("utf-8-sig"))
        share.writestr("Puppy/Python-License.txt", python.read("LICENSE.txt"))


def smoke(archive):
    from macos.smoke import _fixture

    with tempfile.TemporaryDirectory(prefix="Puppy 便携版 ") as folder:
        home = Path(folder)
        env = _fixture(home)
        system = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join(map(str, (system / "System32", system)))
        with ZipFile(archive) as share:
            share.extractall(home)
        app = home / "Puppy" / "Puppy.exe"
        result = subprocess.run([app, "--check-live"], cwd=home, env=env, timeout=40)
        cache = Path(env["LOCALAPPDATA"]) / "Puppy" / "runtime"
        report, = cache.glob("*/build/check-live.txt")
        message = report.read_text(encoding="utf-8-sig")
        print(message, flush=True)
        result.check_returncode()
        if not message.startswith("PASS ") or "Sessions=2 projects=2 " not in message:
            raise RuntimeError("Packaged app did not load both fixture sessions")
        # Exercise imports used by optional features that the live check leaves idle.
        subprocess.run([report.parents[1] / "python.exe", "-B", "-c",
                        "import sys, approval_probe, pulse_bridge, sqlite3, ssl; "
                        "sys.exit(sys.version_info[:2] != (3, 12))"],
                       cwd=home, env=env, check=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Test the packaged GUI with synthetic Codex data")
    options = parser.parse_args()
    require_python312()
    (ROOT / "build").mkdir(exist_ok=True)
    runtime = runtime_archive()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
        folder = Path(temp)
        bundle = folder / "runtime.zip"
        payload(runtime, bundle)
        exe = folder / "Puppy.exe"
        shutil.copyfile(build(bundle), exe)
        share = folder / ARCHIVE
        share_zip(exe, runtime, share)
        if options.check:
            smoke(share)
        for file in (exe, share):
            path = dist / file.name
            file.replace(path)
            print(path, path.stat().st_size, "bytes", sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
