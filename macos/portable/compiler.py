"""Build the universal AppKit executable with the macOS SDK or Zig."""
import os
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = ROOT / "build" / "mac-tools"
ZIG = TOOLS / "ziglang" / ("zig.exe" if os.name == "nt" else "zig")
LIB = ZIG.parent / "lib"
ARCHES = {"aarch64": ("arm64", 0x100000c), "x86_64": ("x86_64", 0x1000007)}


def universal(slices):
    """Construct a FAT_MAGIC container preserving both Mach-O slices."""
    out = bytearray(struct.pack(">II", 0xcafebabe, len(ARCHES)) + bytes(20 * len(ARCHES)))
    for i, (arch, (_, cpu)) in enumerate(ARCHES.items()):
        data = slices[arch].read_bytes()
        magic, kind, subtype, filetype = struct.unpack_from("<4I", data)
        if (magic, kind, filetype) != (0xfeedfacf, cpu, 2):
            raise ValueError(f"Invalid {arch} executable")
        out.extend(bytes(-len(out) % 16384))
        struct.pack_into(">5I", out, 8 + i * 20, cpu, subtype, len(out), len(data), 14)
        out.extend(data)
    return out


def stubs(folder):
    # Link only the public classes referenced directly by Puppy. The actual
    # implementations come from the frameworks installed on the recipient's Mac.
    classes = {
        "AppKit": "NSAnimationContext NSApplication NSColor NSImage NSMenu NSPanel NSScreen NSStatusBar NSTrackingArea",
        "QuartzCore": "CALayer CAMediaTimingFunction CATransaction",
        "Foundation": "NSArray NSBundle NSDictionary NSJSONSerialization NSNumber NSPipe NSProcessInfo "
                      "NSString NSTask NSURL NSUserDefaults",
        "WebKit": "WKWebView WKWebViewConfiguration",
        "CoreFoundation": "NSConstantArray",
        "objc": "NSObject",
    }
    functions = {
        "CoreFoundation": "___CFConstantStringClassReference ___kCFBooleanFalse",
        "Foundation": "_NSSelectorFromString",
        "objc": "__objc_empty_cache _objc_alloc _objc_autoreleasePoolPop _objc_autoreleasePoolPush "
                "_objc_msgSend _objc_msgSend_stret _objc_msgSendSuper2 _objc_release _objc_retain "
                "_objc_opt_class _objc_opt_isKindOfClass _objc_opt_new _objc_opt_respondsToSelector "
                "_objc_retainAutoreleasedReturnValue _objc_storeStrong _objc_unsafeClaimAutoreleasedReturnValue",
    }
    for lib, names in classes.items():
        path = "/usr/lib/libobjc.A.dylib" if lib == "objc" else (
            f"/System/Library/Frameworks/{lib}.framework/Versions/" +
            ("C" if lib in ("AppKit", "Foundation") else "A") + f"/{lib}")
        symbols = functions.get(lib, "").split()
        for cls in names.split():
            symbols.extend([f"_OBJC_CLASS_$_{cls}", f"_OBJC_METACLASS_$_{cls}"])
        target = folder / f"lib{lib}.tbd"
        target.write_text("--- !tapi-tbd\ntbd-version: 4\ntargets: [ arm64-macos, x86_64-macos ]\n"
                          f"install-name: '{path}'\nexports:\n  - targets: [ arm64-macos, x86_64-macos ]\n"
                          f"    symbols: [ {', '.join(symbols)} ]\n...\n", encoding="ascii")
        yield target


def compile_gui(folder):
    if sys.platform == "darwin":
        binary = folder / "Puppy"
        subprocess.run(["/usr/bin/xcrun", "clang", "-arch", "arm64", "-arch", "x86_64",
                        "-mmacosx-version-min=13.0", "-fblocks", "-fobjc-arc", "-Wall", "-Werror", "-O2",
                        "-framework", "AppKit", "-framework", "WebKit", "-framework", "QuartzCore",
                        HERE / "Puppy.m", "-o", binary], check=True)
        return binary.read_bytes()

    libraries = list(stubs(folder))
    env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(ROOT / "build/zig-global"),
               ZIG_LOCAL_CACHE_DIR=str(ROOT / "build/zig-cache"))
    outputs = {}
    for arch, (clang_arch, _) in ARCHES.items():
        obj = folder / (arch + ".o")
        exe = folder / arch
        subprocess.run([ZIG, "clang", f"--target={clang_arch}-apple-macosx13.0", "-nostdinc",
                        "-isystem", LIB / "include", "-isystem", LIB / "libc/include/any-macos-any",
                        "-fblocks", "-fobjc-arc", "-Wall", "-Werror", "-O2", "-c", HERE / "Puppy.m",
                        "-o", obj], check=True, env=env)
        subprocess.run([ZIG, "build-exe", "-target", f"{arch}-macos.13.0", obj, *libraries,
                        "-lc", "-O", "ReleaseSmall", "-fno-compiler-rt", "-headerpad", "1000",
                        f"-femit-bin={exe}"],
                       check=True, env=env)
        outputs[arch] = exe
    return universal(outputs)
