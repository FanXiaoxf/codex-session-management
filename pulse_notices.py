"""Corroborate a pending permission hook with a local desktop notification."""
from datetime import datetime
from pathlib import Path
import sys
import time


def log_files():
    if sys.platform == "darwin":
        folders = [Path.home()/"Library/Logs/com.openai.codex"]
    else:
        packages = Path.home()/"AppData/Local/Packages"
        folders = [d/"LocalCache/Local/Codex/Logs" for d in packages.glob("OpenAI.Codex_*")]
        folders += [Path.home()/"AppData/Local/Codex/Logs"]
    for folder in folders:
        if folder.is_dir():
            for f in folder.rglob("codex-desktop-*.log"):
                try:
                    if not f.is_symlink() and f.is_file() and f.stat().st_mtime > time.time()-3600:
                        yield f
                except OSError:
                    continue


def matches_approval(line, tid, after, now):
    # Require the desktop client's explicit approval notice, never a turn-start
    # configuration, generic auto-review event, or another thread's notification.
    prefix = b"[electron-message-handler] [desktop-notifications] show notification "
    head, found, tail = line.partition(prefix)
    if not found or len(head)>120:
        return False
    fields = tail.split()
    if b"kind=approval" not in fields or b"conversationId="+tid.encode("ascii") not in fields:
        return False
    try:
        stamp = datetime.fromisoformat(head.split()[0].decode("ascii")).timestamp()
    except (IndexError, ValueError, OverflowError, OSError):
        return False
    return after <= stamp <= min(after+20, now+.25)


class DesktopNotices:
    def __init__(self):
        self.confirmed = {}
        self.checked = {}

    def __call__(self, tid, turn, after, now):
        key = (tid,turn,after)
        if self.confirmed.get(tid)==key:
            return True
        if now > after+22 or self.checked.get(key,0)>now-.45:
            return False
        self.checked = {k:v for k,v in self.checked.items() if now-v<25}
        self.checked[key] = now
        try:
            for file in log_files():
                if file.stat().st_mtime<after:
                    continue
                with file.open("rb") as fp:
                    fp.seek(max(0,file.stat().st_size-256*1024))
                    for line in fp:
                        if b"kind=approval" in line and matches_approval(line,tid,after,now):
                            self.confirmed[tid]=key
                            return True
        except OSError:
            pass
        return False
