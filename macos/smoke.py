"""Exercise the built Puppy executable and its bundled bridge using synthetic data."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time


QUESTION = "11111111-1111-4111-8111-111111111111"
RUNNING = "22222222-2222-4222-8222-222222222222"


def _fixture(home: Path) -> dict[str, str]:
    """Create fresh databases only inside the caller's temporary home."""
    codex = home / ".codex"
    (codex / "sqlite").mkdir(parents=True)
    rows = [(QUESTION, "检查浮窗", str(home / "示例项目")),
            (RUNNING, "Build package", str(home / "Demo"))]
    now = int(time.time())
    with closing(sqlite3.connect(codex / "sqlite/codex.db")) as db, db:
        db.execute("""CREATE TABLE local_thread_catalog(
            thread_id, display_title, cwd, host_id, source_kind, originator)""")
        db.executemany("""INSERT INTO local_thread_catalog
            VALUES (?, ?, ?, 'local', 'vscode', 'Codex Desktop')""", rows)
        db.execute("CREATE TABLE active_chat_turns(thread_id, observed_at_ms)")
        db.execute("INSERT INTO active_chat_turns VALUES (?, ?)", (RUNNING, now * 1000))
    with closing(sqlite3.connect(codex / "state_5.sqlite")) as db, db:
        db.execute("""CREATE TABLE threads(
            id, name, cwd, updated_at, originator, source, rollout_path, archived)""")
        db.executemany("""INSERT INTO threads
            VALUES (?, ?, ?, ?, 'Codex Desktop', 'vscode', '', 0)""",
                       [(*row, now) for row in rows])
    with closing(sqlite3.connect(codex / "thread_history_1.sqlite")) as db, db:
        db.execute("""CREATE TABLE thread_turns(
            thread_id, turn_id, rollout_ordinal, status, started_at, completed_at)""")
        db.executemany("""INSERT INTO thread_turns
            VALUES (?, ?, 1, 'inProgress', ?, NULL)""",
                       [(QUESTION, "ask", now), (RUNNING, "build", now)])
        db.execute("""CREATE TABLE thread_items(
            thread_id, turn_id, rollout_ordinal, item_type, item_id, item_json)""")
        question = {"delivery": "async", "questions": [{"title": "使用深色主题吗？"}]}
        db.execute("""INSERT INTO thread_items
            VALUES (?, 'ask', 1, 'agentMessage', 'question', ?)""",
                   (QUESTION, json.dumps(question, ensure_ascii=False)))

    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    env.update(HOME=str(home), USERPROFILE=str(home), CFFIXED_USER_HOME=str(home),
               PULSE_SMOKE_HOME=str(home), CODEX_HOME=str(codex),
               DSH_HOME=str(home / ".dsh"), WORKBUDDY_HOME=str(home / ".workbuddy"),
               LOCALAPPDATA=str(home / "AppData/Local"), PYTHONNOUSERSITE="1")
    return env


def check(app: Path) -> None:
    binary = app.resolve() / "Contents/MacOS/Puppy"
    with tempfile.TemporaryDirectory(prefix="Puppy smoke ") as directory:
        home = Path(directory).resolve()
        # Inherit output streams so a failed Swift assertion remains visible in build logs.
        subprocess.run([binary, "--smoke-test"], cwd=home, env=_fixture(home),
                       stdin=subprocess.DEVNULL, timeout=30, check=True)
        prefs = home / "Library/Application Support/Puppy/projects.json"
        if json.loads(prefs.read_text(encoding="utf-8")) != {"version": 1, "projects": None}:
            raise RuntimeError("冒烟测试未恢复全部项目")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="Path to Puppy.app")
    check(parser.parse_args().app)
