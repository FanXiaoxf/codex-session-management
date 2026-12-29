"""Optional observer for an *existing* Codex control socket. No thread subscriptions."""
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time


def sample(call, targets, signals):
    """Read only threads already loaded by the server. A shared folder is insufficient."""
    targets = frozenset(targets)
    if not targets:
        return set()
    seen = set()
    cursor = None
    for _ in range(10):
        page = call("thread/loaded/list", {"cursor": cursor, "limit": 100})
        seen.update(page["data"])
        cursor = page.get("nextCursor")
        if not cursor or targets <= seen:
            break
    matched = set()
    for tid in sorted(seen.intersection(targets)):
        thread = call("thread/read", {"threadId": tid, "includeTurns": False})["thread"]
        if thread["id"] != tid or thread["status"]["type"] == "notLoaded":
            continue
        signals.feed({"method": "thread/status/changed",
                      "params": {"threadId": tid, "status": thread["status"]}})
        if thread["status"]["type"] == "active":
            matched.add(tid)
    return matched


class Observer:
    def __init__(self, monitor):
        self.monitor = monitor
        self.targets = frozenset()
        self.connected = False
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.state = "未连接"
        self.proc = None

    def update_targets(self, ids):
        self.targets = frozenset(ids)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=3)

    def _run(self):
        command = "codex" if sys.platform == "darwin" else "codex.cmd"
        exe = shutil.which(command)
        if not exe:
            self.state = "未找到 " + command
            return
        try:
            with subprocess.Popen([exe, "app-server", "proxy"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
                self.proc = proc
                try:
                    self._poll(proc)
                finally:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.terminate()  # only this observer's stdio proxy
        except (OSError, KeyError, TypeError, ValueError, TimeoutError):
            self.state = "默认控制通道不可用"
        finally:
            self.connected = False
            self.monitor.signals.clear()

    def _poll(self, proc):
        inbox = queue.Queue()

        def read():
            try:
                for line in proc.stdout:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if "id" in data and "method" not in data:
                        inbox.put(data)
            finally:
                inbox.put(None)

        threading.Thread(target=read, daemon=True).start()
        seq = 0

        def send(body):
            proc.stdin.write((json.dumps(body)+"\n").encode("utf8"))
            proc.stdin.flush()

        def call(method, params):
            nonlocal seq
            seq += 1
            send({"id": seq, "method": method, "params": params})
            deadline = time.monotonic()+3
            while time.monotonic() < deadline and not self.stop_event.is_set():
                try:
                    data = inbox.get(timeout=.2)
                except queue.Empty:
                    continue
                if data is None or "error" in data:
                    raise OSError("proxy disconnected")
                if data.get("id") == seq:
                    return data["result"]
            raise TimeoutError()

        call("initialize", {"clientInfo":{"name":"pulse_observer","title":"Puppy","version":"0.1"}})
        send({"method":"initialized"})
        while not self.stop_event.is_set():
            matched = sample(call, self.targets, self.monitor.signals)
            self.connected = bool(matched)
            self.state = f"已匹配 {len(matched)} 个活动线程" if matched else "未匹配活动桌面线程"
            self.stop_event.wait(1.5)


def available(home):
    return os.path.exists(home / "app-server-control/app-server-control.sock")


def sync_observer(monitor):
    """Only observe Codex while the user has opted into it."""
    if "Codex" not in monitor.sources:
        if monitor.rpc:
            monitor.rpc.update_targets([])
            monitor.rpc.close()
            monitor.rpc = None
    elif not monitor.rpc and available(monitor.home):
        monitor.rpc = Observer(monitor)
        monitor.rpc.start()
