"""Project identity, inventory and local preferences for Puppy."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import posixpath
import re
import sys
import tempfile
import time
from pulse_display import group


def selection_path():
    if sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    # Match desktop/Portable.cs. Upgrades reuse the whole profile without moving it.
    current, legacy = base / "Puppy", base / "Pulse"
    folder = legacy if not current.is_dir() and legacy.is_dir() else current
    return folder / "projects.json"


def _path(path):
    value = str(path or ".")
    if sys.platform == "darwin" and (value.startswith("/") or not ntpath.splitdrive(value)[0]):
        # POSIX roots can be on case-sensitive volumes and contain literal backslashes.
        # Avoid resolving project directories, which can be offline or require access.
        return PurePosixPath(posixpath.normpath(value))
    value = ntpath.normpath(value)
    if value[:8].lower() == "\\\\?\\unc\\":
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return PureWindowsPath(value)


def _identity(path):
    return ntpath.normcase(str(path)) if isinstance(path, PureWindowsPath) else str(path)


def project_key(path):
    # The display name and its position in the list can both change.
    return hashlib.sha256(_identity(_path(path)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Project:
    label: str
    count: int
    hint: str = ""
    ages: tuple = ()


def inventory(sessions, catalog, now=None):
    paths, keys = {}, {}
    ages = defaultdict(list)
    for row in sessions:
        tid = row["id"]
        path = _path(row["cwd"] or (catalog[tid]["cwd"] if tid in catalog else None))
        key = project_key(path)
        paths.setdefault(key, path)
        keys[tid] = key
        if now is not None:
            ages[key].append(days_needed(row["updated_at"], now))

    counts = Counter(keys.values())
    groups = defaultdict(list)
    for key, path in paths.items():
        groups[(path.name or path.drive or "未分项目").casefold()].append(key)
    projects = {}
    for name in sorted(groups):
        # Paths from different platforms cannot be compared directly.
        siblings = sorted(groups[name], key=lambda key: (isinstance(paths[key], PureWindowsPath), paths[key]))
        for index, key in enumerate(siblings, 1):
            path = paths[key]
            label = path.name or path.drive or "未分项目"
            hint = ""
            if len(siblings) > 1:
                label += f" · {index}"
                hint = str(path.parent)
            projects[key] = Project(label, counts[key], hint, tuple(ages[key]))
    return projects, keys


def _validate(keys):
    if not keys or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) for k in keys):
        raise ValueError("项目选择无效")
    return frozenset(keys)


def _validate_days(value):
    if type(value) is not int or not 0 <= value <= 9999:
        raise ValueError("筛选天数必须是 0 到 9999 的整数")
    return value


def updated_seconds(value):
    """Normalize second and millisecond timestamps, keeping fractional seconds."""
    try:
        stamp = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(stamp) or stamp <= 0:
        return 0
    return stamp / 1000 if stamp >= 100_000_000_000 else stamp


def within_days(updated, max_days, now):
    """Unknown timestamps stay visible. The rolling cutoff is inclusive."""
    if not max_days:
        return True
    stamp = updated_seconds(updated)
    return stamp == 0 or stamp >= now - max_days * 86400


def days_needed(updated, now):
    """Minimum whole-day window that includes this timestamp in a filter preview."""
    stamp = updated_seconds(updated)
    return min(10000, max(0, math.ceil((now - stamp) / 86400))) if stamp else 0


def matches_time(row, max_days, keep_active, now):
    return (within_days(row.get("updated"), max_days, now)
            or keep_active and (row["group"] if "group" in row else group(row)) in (1, 2))


def recent_rows(rows, max_days, keep_active=False):
    if not max_days:
        return rows
    now = time.time()
    return [row for row in rows if matches_time(row, max_days, keep_active, now)]


def load_scope(path):
    """None follows all projects, including future projects. Never widen a broken list."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, 0, False
    if not isinstance(data, dict) or data.get("version") != 1 or "projects" not in data:
        raise ValueError("无法识别项目设置")
    keys = data["projects"]
    if keys is not None and not isinstance(keys, list):
        raise ValueError("无法识别项目名单")
    selected = None if keys is None else _validate(keys)
    keep_active = data.get("keep_active", False)
    if not isinstance(keep_active, bool):
        raise ValueError("无法识别会话时间设置")
    return selected, _validate_days(data.get("max_days", 0)), keep_active


def load_filters(path):
    return load_scope(path)[:2]


def load_selection(path):
    return load_filters(path)[0]


def save_selection(path, selection, max_days=0, keep_active=False):
    keys = None if selection is None else sorted(_validate(selection))
    settings = {"version": 1, "projects": keys}
    if _validate_days(max_days):
        settings["max_days"] = max_days
    if not isinstance(keep_active, bool):
        raise ValueError("会话时间设置无效")
    if keep_active:
        settings["keep_active"] = True
    save_json(path, settings)


def save_json(path, settings):
    data = json.dumps(settings, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                      prefix=path.stem + "-", suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(data)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
