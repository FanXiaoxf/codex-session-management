"""Offline structural and integrity checks for the two ad-hoc signed executables."""
from hashlib import sha256
import plistlib
from struct import unpack_from


def require(ok, message):
    if not ok:
        raise ValueError(message)


def code_directory(binary, special):
    cursor = 32
    for _ in range(unpack_from("<I", binary, 16)[0]):
        command, size = unpack_from("<II", binary, cursor)
        if command == 0x1d:  # LC_CODE_SIGNATURE
            offset, length = unpack_from("<II", binary, cursor + 8)
            break
        cursor += size
    else:
        raise ValueError("Missing code signature")
    signature = binary[offset:offset+length]
    magic, _, count = unpack_from(">III", signature)
    require(magic == 0xfade0cc0, "Invalid signature")
    slots = dict(unpack_from(">II", signature, 12 + n*8) for n in range(count))
    start = slots[0]
    magic, length, _, flags, hashes, _, extras, pages, limit, size, kind, _, power = (
        unpack_from(">9I4B", signature, start))
    directory = signature[start:start+length]
    require(magic == 0xfade0c02 and flags & 2 and size == 32 and kind == 2, "Expected ad-hoc SHA-256 signature")
    span = 1 << power
    require(limit == offset and pages == (limit+span-1)//span, "Incorrect code range")
    for n in range(pages):
        page = binary[n*span:min((n+1)*span, limit)]
        pos = hashes+n*size
        require(sha256(page).digest() == directory[pos:pos+size], f"Invalid code page {n}")
    for n, data in special.items():
        pos = hashes-n*size
        require(n <= extras and sha256(data).digest() == directory[pos:pos+size], f"Invalid bundle slot {n}")
    return sha256(directory).digest()[:20]


def verify_binary(binary, special):
    require(unpack_from(">II", binary) == (0xcafebabe, 2), "Expected two Mach-O slices")
    digests = []
    for index, arch in enumerate((0x100000c, 0x1000007)):
        cpu, sub, offset, size, align = unpack_from(">5I", binary, 8 + 20*index)
        data = binary[offset:offset+size]
        require(cpu == arch and offset % (1 << align) == 0 and len(data) == size, "Invalid slice")
        require(unpack_from("<4I", data) == (0xfeedfacf, cpu, sub, 2), "Invalid Mach-O header")
        digests.append(code_directory(data, special))
    return digests


def verify_app(app):
    root = app / "Contents"
    info = (root / "Info.plist").read_bytes()
    resources = (root / "_CodeSignature/CodeResources").read_bytes()
    verify_binary((root / "MacOS/Pulse").read_bytes(), {1: info, 3: resources})
    worker = verify_binary((root / "Helpers/PulseMonitor").read_bytes(), {})
    files = plistlib.loads(resources)["files2"]
    helper = files.pop("Helpers/PulseMonitor")
    require(helper["cdhash"] in worker and all(h.hex() in helper["requirement"] for h in worker),
            "Monitor signature does not match the app")
    actual = {p.relative_to(root).as_posix() for p in (root / "Resources").rglob("*") if p.is_file()}
    require(set(files) == actual, "Incorrect resource manifest")
    for name, item in files.items():
        require(sha256((root / name).read_bytes()).digest() == item["hash2"], f"Invalid resource {name}")
    print("Verified arm64 and x86_64 code pages, Info.plist, helper and all sealed resources.")
