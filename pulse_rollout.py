"""Recover turn boundaries from a lagging desktop history index. No on-disk cache."""
from dataclasses import dataclass
from datetime import datetime
import json
import sqlite3
import stat

from pulse_attention import session_file
from pulse_projects import updated_seconds


_BLOCK = 256 * 1024
_LIMIT = 1024 * 1024
_RECENT_TURNS = 8
_STATUS = {"task_started": "inProgress", "task_complete": "completed",
           "turn_aborted": "interrupted", "task_failed": "failed"}


@dataclass
class _Tail:
    identity: tuple
    size: int
    modified: int
    offset: int = 0
    turn: dict | None = None
    boundary_at: float = 0
    recent: tuple = ()
    retry_at: float = float("inf")


def _event(line, tid):
    # Ignore response items, tool outputs and nested lookalikes in message text.
    if len(line) > _LIMIT or b'"event_msg"' not in line[:256]:
        return None
    try:
        obj = json.loads(line)
        payload = obj["payload"]
        if obj["type"] != "event_msg" or payload.get("thread_id", tid) != tid:
            return None
        kind, turn_id = payload["type"], payload["turn_id"]
        if not isinstance(turn_id, str) or not 0 < len(turn_id) <= 128:
            return None
        if kind not in _STATUS and kind != "item_completed":
            return None
        stamp = datetime.fromisoformat(obj["timestamp"]).timestamp()
        if stamp <= 0:
            return None
        if kind == "item_completed":
            return turn_id, stamp, None
        status = _STATUS[kind]
        if kind == "turn_aborted" and payload.get("reason") in ("failed", "error"):
            status = "failed"
        start = updated_seconds(payload.get("started_at")) or stamp
        end = None if status == "inProgress" else updated_seconds(payload.get("completed_at")) or stamp
        if start > (end or stamp) + 1:
            return None
        return turn_id, stamp, dict(turn_id=turn_id, status=status, started_at=start,
                                    completed_at=end, progress=0)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        return None


def _older(turn, stamp, floor, boundary_at=0):
    # Some event payloads have whole seconds even when the envelope and
    # history index preserve fractions. Use the envelope to break those ties.
    start = turn["started_at"]
    if start == floor or start == int(floor):
        return stamp < max(floor, boundary_at)
    return start < floor


def _advance(tail, stamp, turn):
    """Fold boundaries in file order. Distinct short turns can share the same clock."""
    previous = tail.turn
    tid = turn["turn_id"]
    if previous:
        if previous["turn_id"] == tid:
            # A repeated start cannot reset progress or reopen a finished turn.
            if previous["completed_at"] or not turn["completed_at"]:
                return
            turn["started_at"] = previous["started_at"]
        else:
            # A delayed completion may have a new envelope timestamp but still
            # describe a retired turn. Keep only identifiers, never event bodies.
            floor = previous["completed_at"] or previous["started_at"]
            if tid in tail.recent or _older(turn, stamp, floor, tail.boundary_at):
                return
            tail.recent = (previous["turn_id"], *tail.recent[:_RECENT_TURNS - 1])
    tail.turn = turn
    tail.boundary_at = stamp


def _scan(fp, tail, tid, now):
    """Read appended complete lines. On cold start, look for earlier turn evidence."""
    cursor, lower = tail.size, tail.offset
    carry = b""
    progress = {}
    boundaries = []
    turns_seen, starts_seen = set(), set()
    anchored = False
    while cursor > lower:
        start = max(lower, cursor - _BLOCK)
        fp.seek(start)
        data = fp.read(cursor - start)
        if len(data) != cursor - start:
            raise OSError("rollout changed during read")
        cursor = start
        if tail.offset == lower:
            # A writer may still be appending a JSON object. Revisit it on growth.
            last = data.rfind(b"\n")
            if last < 0:
                continue
            tail.offset = start + last + 1
            data = data[:last]
        # A tool result may span many blocks. Drop an oversized line until its
        # leading newline rather than repeatedly copying or parsing the suffix.
        lines = data.split(b"\n")
        if carry is None or len(lines[-1]) + len(carry) > _LIMIT:
            lines[-1] = None
        else:
            lines[-1] += carry
        if start > lower:
            carry = lines.pop(0)
        for line in reversed(lines):
            if line is None:
                continue
            event = _event(line, tid)
            if not event:
                continue
            turn_id, stamp, turn = event
            # snapshot() takes its clock before opening SQLite and scanning other
            # sessions. A valid event may arrive meanwhile. Retry even without a write.
            available = max(stamp, turn["completed_at"] or turn["started_at"]) if turn else stamp
            if available > now + 1:
                tail.retry_at = min(tail.retry_at, available - 1)
                continue
            if turn is not None:
                boundaries.append((stamp, turn))
                if not lower and not anchored:
                    # A replayed finish may lack started_at and follow megabytes
                    # of output from a newer turn. Walk through that output to a
                    # preceding finish/start pair. For segments missing boundaries,
                    # two other turns give context without scanning the archive.
                    turns_seen.add(turn_id)
                    if turn["status"] == "inProgress":
                        starts_seen.add(turn_id)
                    elif starts_seen - {turn_id}:
                        anchored = True
                    if len(turns_seen) >= 3:
                        anchored = True
            else:
                progress[turn_id] = max(progress.get(turn_id, 0), stamp)
        if anchored:
            break
    for stamp, turn in reversed(boundaries):
        _advance(tail, stamp, turn)
    if tail.turn and tail.turn["status"] == "inProgress":
        latest = progress.get(tail.turn["turn_id"], 0)
        if latest >= tail.turn["started_at"]:
            tail.turn = dict(tail.turn, progress=max(latest, tail.turn["progress"]))


class RolloutReader:
    def __init__(self, home):
        self.home = home
        self.tails = {}

    def _read(self, session, indexed, offset, now):
        tid = session["id"]
        path = session_file(self.home, session["rollout_path"])
        if not path:
            return None
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or (indexed and offset == info.st_size):
            return None
        # Projection offsets can belong to a previous segment of this thread.
        # Never use them as seek positions in the current file.
        identity = (path, info.st_dev, info.st_ino)
        old = self.tails.get(tid)
        tail = _Tail(identity, info.st_size, info.st_mtime_ns)
        if old and old.identity == identity and now < old.retry_at:
            if (old.size, old.modified) == (tail.size, tail.modified):
                return old
            if old.offset and old.size < tail.size:
                tail.offset, tail.turn = old.offset, old.turn
                tail.boundary_at, tail.recent = old.boundary_at, old.recent
                tail.retry_at = old.retry_at
        with path.open("rb") as fp:
            # In-place truncate + rewrite can keep the inode and increase size.
            # Revalidate ownership before accepting any appended event.
            header = json.loads(fp.readline(_LIMIT))
            if header["type"] != "session_meta" or header["payload"]["id"] != tid:
                if old and old.identity == identity and old.turn:
                    # Do not resurrect an older indexed terminal as a fresh alert.
                    # Only the last verified snapshot may age normally. Offset zero
                    # forces a clean scan if the original file is restored.
                    return _Tail(identity, tail.size, tail.modified, turn=old.turn)
                return None
            _scan(fp, tail, tid, now)
        return tail

    def reconcile(self, db, sessions, turns, live, now):
        """Only enrich selected desktop turns. A current indexed terminal always wins."""
        keep, recovered = {}, {}
        try:
            offsets = db is not None and any(r[1] == "next_rollout_byte_offset"
                for r in db.execute("PRAGMA table_info(thread_history_projection_state)"))
        except sqlite3.Error:
            offsets = False
        for session in sessions:
            tid = session["id"]
            if session["source"] != "vscode" or not session["rollout_path"]:
                continue
            indexed = turns.get(tid)
            offset = None
            if offsets:
                try:
                    row = db.execute("SELECT next_rollout_byte_offset FROM thread_history_projection_state "
                                     "WHERE thread_id=?", (tid,)).fetchone()
                    offset = row[0] if row else None
                except sqlite3.Error:
                    offsets = False
            # A known projection can trail the file even before the desktop
            # records a new activity timestamp. On older schemas avoid opening
            # every historical log unless there is evidence of a newer turn.
            if (offset is None and indexed and indexed["completed_at"] and tid not in live
                    and tid not in self.tails and updated_seconds(session["updated_at"])
                    <= updated_seconds(indexed["completed_at"])):
                continue
            try:
                tail = self._read(session, indexed, offset, now)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                continue
            if not tail:
                continue
            keep[tid] = tail
            turn = tail.turn
            if not turn:
                continue
            if indexed:
                if indexed["turn_id"] == turn["turn_id"]:
                    if indexed["status"] != "inProgress":
                        continue
                elif _older(turn, tail.boundary_at, updated_seconds(
                        indexed["completed_at"] or indexed["started_at"])):
                    continue
            turns[tid] = turn
            recovered[tid] = turn["progress"]
        self.tails = keep
        return recovered
