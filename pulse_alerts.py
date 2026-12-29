"""In-memory notification lifecycle. No titles, events or clicks are persisted."""
import time


PRIORITY = {"待审批": 0, "待回复": 1, "待确认": 1, "核实审批": 2,
            "失败": 3, "本轮结束": 4, "已中断": 4}
TERMINAL = {"本轮结束", "失败", "已中断"}


def event_key(row):
    """An update timestamp or title edit does not create a new request."""
    return (row["id"], row.get("turn"), row["status"], row.get("request_ids", ()),
            row.get("questions", 0))


class AlertQueue:
    def __init__(self):
        self._previous = {}
        self._pending = {}
        self._since = None
        self._scope = None

    @property
    def items(self):
        # Python's stable sort keeps arrival order within each priority.
        return sorted(self._pending.values(), key=lambda r: PRIORITY[r["status"]])

    def dismiss(self, tid):
        self._pending.pop(tid, None)

    def launched(self, tid):
        """A successful parent launch alone does not confirm a side-chat selection."""
        if self._pending.get(tid, {}).get("parent_id"):
            return False
        self.opened(tid)
        return True

    def opened(self, tid):
        """Opening an unresolved request is never an answer or an approval."""
        alert = self._pending.get(tid)
        if alert and alert["status"] in TERMINAL:
            self.dismiss(tid)

    def restrict(self, selected):
        if self._scope != selected:
            self._since = None
            self._scope = selected
        if selected is not None:
            for tid, row in list(self._previous.items()):
                if row["project_key"] not in selected:
                    self.dismiss(tid)
                    del self._previous[tid]

    def restrict_sources(self, sources):
        self._since = None
        for tid, row in list(self._previous.items()):
            if row.get("provider", "Codex") not in sources:
                self.dismiss(tid)
                del self._previous[tid]

    def _changed(self, row, last):
        status = row["status"]
        if status in TERMINAL:
            if last is None or (not last.get("turn") and last["status"] in {"未知", "待核实"}):
                # A new short-lived thread could finish entirely between polls.
                return self._since is not None and (row.get("completed_at") or 0) > self._since
            if last.get("turn") != row.get("turn"):
                return True
            return last["status"] not in TERMINAL and not last.get("completed_at")
        if not last or (last["status"], last.get("turn")) != (status, row.get("turn")):
            return True
        # One question may be answered and replaced within the same snapshot interval.
        return (row.get("questions", 0) > last.get("questions", 0) or
                bool(set(row.get("request_ids", ())).difference(last.get("request_ids", ()))))

    def update(self, rows, selected=None):
        self.restrict(selected)
        current = {}
        for row in rows:
            if not row.get("openable", True) or (
                    selected is not None and row["project_key"] not in selected):
                continue
            tid = row["id"]
            last = self._previous.get(tid)
            # Resolving a previously missing or inherited project path can
            # change the key of a still-visible event. Keep its read state.
            if (last and row["project_key"] != last["project_key"]
                    and (event_key(row) != event_key(last) or row.get("parent_id") != last.get("parent_id"))):
                self.dismiss(tid)
                last = None
            if last and not row.get("turn") and row["status"] in {"未知", "待核实"}:
                # A temporarily missing history index is not a new turn or a resolution.
                current[tid] = last
                continue
            current[tid] = row
            if row["status"] not in PRIORITY:
                self.dismiss(tid)
            elif self._changed(row, last):
                self.dismiss(tid)
                self._pending[tid] = row
            elif tid in self._pending:
                self._pending[tid] = row
        for tid in self._pending.keys() - current.keys():
            self.dismiss(tid)
        self._previous = current
        self._since = time.time()
