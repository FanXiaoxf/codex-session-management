"""Presentation helpers shared by the Tk window and the native desktop bridge."""

BLUE = "#1665cf"


def group(row):
    """Return the common tab number, or 0 for rows only shown in All."""
    if row.get("pending") or row["status"] in ("待审批", "待回复", "待确认", "失败"):
        return 1
    if row["status"] in ("运行中", "重连中", "权限检查"):
        return 2
    if row["status"] in ("本轮结束", "已中断"):
        return 3
    return 0


def run_lab(events):
    """Send only labels to the UI. Never share the real monitor's Signals."""
    try:
        from approval_probe import run_probe
        from pulse import Signals

        tracker = Signals()
        states = []

        def receive(msg):
            tracker.feed(msg)
            state = tracker.current(msg["params"]["threadId"])
            label = state[0] if state else "无待办"
            if states and states[-1] == label:
                return
            states.append(label)
            if label == "待审批":
                events.put(("待审批，2 秒后自动拒绝", "#9b5100", False))
            elif "待审批" in states:
                events.put(("待审批已解除，正在核对结果", BLUE, False))
            else:
                events.put(("运行中，等待审批事件", BLUE, False))

        result = run_probe(emit=receive, hold_seconds=2)
        declined = result.get("command_status") == "declined"
        if result.get("ok") and declined and "待审批" in states and states[-1] != "待审批":
            events.put(("通过 · 已拒绝，命令未执行", "#10805a", True))
        else:
            detail = "命令未执行" if declined else "无法核实命令状态"
            events.put(("失败 · " + detail, "#b32030", True))
    except Exception as exc:
        events.put((f"失败 · {type(exc).__name__}，未发出批准", "#b32030", True))
