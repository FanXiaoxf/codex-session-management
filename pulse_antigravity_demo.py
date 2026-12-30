"""Offline Agent Manager demo using the same SQLite reader as the live app."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from pulse import Monitor
from pulse_sources import save_sources


class AntigravitySimulation(Monitor):
    simulation = True

    def __init__(self, root):
        super().__init__(root / ".codex", antigravity_home=root / "antigravity")
        self.sources = ("Antigravity",)
        self.antigravity.root.mkdir()
        self.db = self.antigravity.root / "conversation_summaries.db"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TABLE conversation_summaries(
                conversation_id TEXT PRIMARY KEY, title, workspace_uris, status, step_count,
                last_modified_time, last_user_input_time, app_data_dir)""")
            for title, project, state in (
                ("确认首页改版方案", "工作台", "WAITING_FOR_USER"),
                ("生成项目文档", "开发工具", "RUNNING"),
                ("整理组件目录", "工作台", "IDLE"),
            ):
                stamp = datetime.now(timezone.utc).isoformat()
                uris = json.dumps([(root / project).as_uri()])
                db.execute("INSERT INTO conversation_summaries VALUES (?,?,?,?,3,?,?, 'antigravity')",
                           (str(uuid4()), title, uris, "CASCADE_RUN_STATUS_" + state, stamp, stamp))

    def open(self, thread_id):
        current = next(row["status"] for row in self._cache if row["id"] == thread_id)
        state = {"待确认": "RUNNING", "运行中": "IDLE"}.get(current, "WAITING_FOR_USER")
        stamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""UPDATE conversation_summaries SET status=?, step_count=step_count+1,
                last_modified_time=?, last_user_input_time=CASE WHEN ? THEN ? ELSE last_user_input_time END
                WHERE conversation_id=?""", ("CASCADE_RUN_STATUS_" + state, stamp, state == "WAITING_FOR_USER",
                                             stamp, thread_id.removeprefix("antigravity:")))


@contextmanager
def simulation():
    with tempfile.TemporaryDirectory(prefix="Puppy-Antigravity-") as folder:
        root = Path(folder).resolve()
        prefs = root / "Puppy/projects.json"
        save_sources(prefs, ["Antigravity"])
        yield AntigravitySimulation(root), prefs
