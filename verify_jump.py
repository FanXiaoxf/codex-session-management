"""Verify a user-selected, reversible deep link using desktop routing evidence."""
from pulse_notices import log_files
import argparse
import re
import time
from pulse import Monitor, require_known


def desktop_route(line, tid):
    """Already-loaded threads can update the desktop route without a fresh RPC."""
    if b"[electron-message-handler] IAB_LIFECYCLE received browser sidebar owner sync " not in line:
        return False
    route = re.search(rb"\bownerRoutePath=(\S+)", line)
    return route is not None and route[1] == b"/local/" + tid.encode("ascii")


def observe(monitor, tid, timeout):
    cursors = {f:f.stat().st_size for f in log_files()}
    if not cursors:
        raise RuntimeError("桌面日志不可用，停止自动验证")
    held = {}
    then = time.monotonic()
    print(monitor.open(tid), flush=True)
    methods = set()
    routed = False
    while time.monotonic()-then < timeout:
        time.sleep(.25)
        for file in log_files():
            with file.open("rb") as fp:
                fp.seek(cursors.get(file,0))
                data = held.get(file,b"")+fp.read(1024*1024)
                cursors[file] = fp.tell()
            *lines, held[file] = data.split(b"\n")
            for line in lines:
                if desktop_route(line, tid):
                    routed = True
                if b"[AppServerConnection] response_routed" not in line:
                    continue
                fields = dict(re.findall(rb"\b(conversationId|errorCode|method)=([^\s]+)",line))
                if fields.get(b"conversationId") != tid.encode() or fields.get(b"errorCode") != b"null":
                    continue
                method = fields.get(b"method",b"").decode("ascii",errors="ignore")
                if method in {"thread/read","thread/resume","thread/turns/list","thread/attachment/list",
                              "thread/queue/list","thread/readState/update","thread/items/list"}:
                    methods.add(method)
        if routed and time.monotonic()-then >= 1.5:
            break
        if "thread/readState/update" in methods and len(methods)>=2:
            break
        if time.monotonic()-then > 3 and len(methods)>=2:
            break
    print("桌面路由精确匹配", routed, "同 ID 的客户端成功响应", sorted(methods),
          "耗时",round(time.monotonic()-then,2),flush=True)
    return routed or (bool(methods & {"thread/read","thread/resume","thread/turns/list","thread/readState/update"})
                      and len(methods)>=2)


def verify(target, back, timeout=8):
    monitor = Monitor()
    rows = monitor.snapshot()
    for tid in (target, back):
        require_known(tid, rows)
    if target == back or not any(r["id"]==target and r["status"] in {"本轮结束","已中断"} for r in rows):
        raise ValueError("选择不同的已结束会话作为测试目标")
    try:
        outward = observe(monitor, target, timeout)
    finally:
        returned = observe(monitor, back, timeout)
    print("路由核验",outward,returned)
    return outward and returned


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("target")
    p.add_argument("back")
    args=p.parse_args()
    raise SystemExit(0 if verify(args.target,args.back) else 1)
