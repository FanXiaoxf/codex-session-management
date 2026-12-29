"""User-scoped, opt-in Puppy hooks. No trust records or approval policy are changed."""
import argparse
from pathlib import Path
import json
import os
import re
import sqlite3
import sys
import tempfile


FOLDER = "pulse-observer"
EVENTS = ("PermissionRequest", "PreToolUse", "PostToolUse")
SOURCE = Path(__file__).with_name("pulse_listener.py")


def home():
    return Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()


def command(root):
    exe = Path(sys.executable).resolve()
    script = root/FOLDER/"pulse_listener.py"
    # Both paths are absolute. No project-controlled imports or shell expansion.
    if any(not re.fullmatch(r"[\w:\\./-]+", str(s)) for s in [exe,script]):
        raise ValueError("此版本只支持不含空格和 shell 特殊字符的安装路径")
    return f"{exe} -I -S -B {script}"


def load(path):
    raw = path.read_bytes() if path.exists() else None
    data = json.loads(raw.decode("utf-8-sig")) if raw is not None else {}
    if not isinstance(data,dict) or not isinstance(data.get("hooks",{}),dict):
        raise ValueError("hooks.json 不是标准格式，已保留原文件")
    return raw, data


def atomic(path, content, before):
    fd, name = tempfile.mkstemp(dir=path.parent,prefix=".pulse-")
    temp = Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if (path.read_bytes() if path.exists() else None) != before:
            raise RuntimeError("安装时文件被修改，请重新检查")
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def encode(data):
    return (json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode("utf8")


def manage(root, action):
    dest = root/FOLDER
    path = root/"hooks.json"
    script = dest/"pulse_listener.py"
    marker = dest/"installation.json"
    if any(p.is_symlink() or p.resolve()!=p.absolute() for p in (path,dest,script,marker)):
        raise RuntimeError("目录或文件不是预期的普通路径")
    if action=="uninstall" and not marker.exists():
        return "Puppy 未安装，无需卸载"
    raw, data = load(path)
    meta = json.loads(marker.read_text(encoding="utf8")) if marker.exists() else None
    cmd = meta["command"] if meta else command(root)
    if not cmd.endswith(f" -I -S -B {script}") or (action=="install" and cmd!=command(root)):
        raise RuntimeError("监听器路径不匹配，已停止")
    groups = data.setdefault("hooks",{})
    found = 0
    for name in EVENTS:
        new = []
        for g in groups.get(name, []):
            keep = [h for h in g["hooks"] if h.get("command")!=cmd]
            found += len(g["hooks"])-len(keep)
            if len(keep)==len(g["hooks"]):
                new.append(g)
            elif keep:
                new.append({**g,"hooks":keep})
        if new:
            groups[name]=new
        elif name in groups and groups[name]:
            del groups[name]
    if action=="status":
        return f"Puppy 定义 {found}/3，脚本存在 {script.is_file()}。是否已信任以 Codex 为准。"
    if action=="install":
        if not meta and dest.exists() and any(dest.iterdir()):
            raise RuntimeError("目标目录非空且未登记为 Puppy，请检查")
        dest.mkdir(exist_ok=True)
        body = SOURCE.read_bytes()
        if script.exists() and script.read_bytes()!=body:
            raise RuntimeError("已安装的脚本与本地源文件不同，请先检查并卸载，避免静默更换受信任代码")
        if not meta:
            meta = {"command":cmd,"created_config":raw is None,"has_hooks":bool(raw and "hooks" in json.loads(raw.decode("utf-8-sig")))}
            atomic(marker,encode(meta),None)
        if not script.exists():
            atomic(script, body, None)
        for name in EVENTS:
            g={"hooks":[{"type":"command","command":cmd,"timeout":3}]}
            if name!="PermissionRequest":
                g["matcher"]="^request_user_input$"
            groups.setdefault(name,[]).append(g)
        if raw!=encode(data):
            atomic(path,encode(data),raw)
        return "Puppy 已登记 3 项用户 Hook。需在 Codex 审阅后生效。"
    if action!="uninstall":
        raise ValueError("未知操作")
    if not groups and not meta.get("has_hooks"):
        data.pop("hooks",None)
    if raw is not None and found:
        if not data and meta.get("created_config") and path.read_bytes()==raw:
            path.unlink()
        else:
            atomic(path,encode(data),raw)
    if script.is_file() and script.read_bytes()==SOURCE.read_bytes():
        script.unlink()
    cache=dest/"events.sqlite"
    if cache.is_file() and not cache.is_symlink():
        with sqlite3.connect(cache.as_uri()+"?mode=ro",uri=True) as db:
            mine=db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()==[("pulse_events",)]
        db.close()
        if mine:
            cache.unlink()
    marker.unlink()
    if not any(dest.iterdir()):
        dest.rmdir()
    return "已移除 Puppy 的监听项，其他 Hook 保留"


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("install","uninstall","status"))
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf8")
    action = parser.parse_args().action
    if action == "install" and sys.version_info[:2] != (3, 12):
        parser.error("请使用 Python 3.12 安装 Puppy Hook。")
    print(manage(home(),action))
