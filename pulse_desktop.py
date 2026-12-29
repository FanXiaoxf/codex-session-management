"""Build the native Windows presentation layer using the in-box Framework compiler."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "desktop"


def require_python312():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("请使用 Python 3.12 运行 Windows 源码版或构建脚本。可通过 Puppy-Python.cmd 启动。")


def build(runtime=None):
    """Compile a development shell or embed the portable distribution's runtime."""
    require_python312()
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
    if not framework.exists():
        framework = framework.parent.parent / "Framework" / "v4.0.30319"
    sources = sorted(SOURCE.glob("*.cs"))
    manifest = SOURCE / "Puppy.manifest"
    icon = SOURCE / "Puppy.ico"
    digest = sha256()
    for source in [*sources, manifest, icon, Path(__file__)]:
        digest.update(source.read_bytes())
    options = []
    if runtime is not None:
        runtime = Path(runtime).resolve()
        key = sha256(runtime.read_bytes()).hexdigest()
        digest.update(key.encode("ascii"))
        options = ["/platform:x64", f"/resource:{runtime},Puppy.Runtime.{key}"]
    output = ROOT / "build" / ("Puppy-" + digest.hexdigest()[:12] + ".exe")
    if output.is_file():
        return output
    output.parent.mkdir(exist_ok=True)
    refs = ["System.Web.Extensions.dll", "WPF/PresentationFramework.dll", "WPF/UIAutomationProvider.dll",
            "WPF/UIAutomationClient.dll", "WPF/UIAutomationTypes.dll",
            "WPF/PresentationCore.dll", "WPF/WindowsBase.dll", "System.Xaml.dll",
            "System.Windows.Forms.dll", "System.Drawing.dll", "Microsoft.CSharp.dll",
            "System.IO.Compression.dll"]
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        tmp = Path(d)/"Puppy.exe"
        cmd = [str(framework/"csc.exe"), "/nologo", "/target:winexe", "/optimize+",
               "/codepage:65001", "/utf8output", "/win32manifest:" + str(manifest),
               "/win32icon:" + str(icon), "/resource:" + str(icon) + ",Puppy.ico",
               "/out:" + str(tmp), *["/reference:" + str(framework / r) for r in refs],
               *options, *map(str, sources)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8",
                                errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        try:
            tmp.rename(output)
        except FileExistsError:
            pass
    return output


def launch(login=None):
    if login is not None and login not in ("panel", "capsule", "tray"):
        return False
    python = Path(sys.executable).with_name("python.exe")
    if not python.is_file():
        return False
    try:
        args = [str(build()), str(python)]
        if login is not None:
            args.append("--login=" + login)
        subprocess.Popen(args, cwd=ROOT)
        return True
    except (RuntimeError, OSError) as exc:
        if sys.stderr:
            print(exc, file=sys.stderr)
        return False


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1].startswith("--login="):
        raise SystemExit(0 if launch(sys.argv[1].removeprefix("--login=")) else 1)
    exe = build()
    print(exe, flush=True)
    if len(sys.argv) > 1:
        raise SystemExit(subprocess.call([str(exe), sys.executable, *sys.argv[1:]], cwd=ROOT))
