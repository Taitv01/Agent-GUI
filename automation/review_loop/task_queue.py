"""Local SQLite queue. Explicit approval, atomic claim, no automatic crash replay."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

from .core import Controller, project_lock, pid_alive, write_json, now

DEFAULT_DB = Path.home() / ".agent_gui" / "queue.sqlite3"


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def session_info(folder):
    folder = Path(folder).resolve()
    raw = (folder / "request.json").read_bytes()
    req = json.loads(raw)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    root = Path(req["project"]).resolve()
    digest = hashlib.sha256(raw).hexdigest()
    if not folder.is_relative_to(root / "logs/review_loop") or digest != state["request_hash"]:
        raise ValueError("Session location or request integrity invalid")
    return folder, root, digest, req, state


class TaskQueue:
    def __init__(self, db=DEFAULT_DB):
        self.db = Path(db).expanduser().resolve()
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY, folder TEXT UNIQUE NOT NULL, project TEXT NOT NULL,
                request_hash TEXT NOT NULL, priority INTEGER NOT NULL, status TEXT NOT NULL,
                created TEXT NOT NULL, updated TEXT NOT NULL, result TEXT NOT NULL DEFAULT '')""")

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def add(self, folder, priority=50):
        if type(priority) is not int or not 0 <= priority <= 100:
            raise ValueError("Priority must be 0..100")
        folder, root, digest, _, state = session_info(folder)
        if state["status"] not in {"NEW", "PAUSED", "NEEDS_ATTENTION"}:
            raise ValueError("Only new or explicitly resumable sessions may enter queue")
        with self.connect() as c:
            result = c.execute("INSERT INTO tasks(folder,project,request_hash,priority,status,created,updated) VALUES(?,?,?,?,?,?,?)",
                               (str(folder), str(root), digest, priority, "PENDING_APPROVAL", timestamp(), timestamp()))
            return result.lastrowid

    def list(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM tasks ORDER BY priority DESC,id")]

    def approve(self, task_id):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not row or row["status"] not in {"PENDING_APPROVAL", "PAUSED", "NEEDS_ATTENTION"}:
                raise ValueError("Task not awaiting approval")
            _, _, digest, _, state = session_info(row["folder"])
            if digest != row["request_hash"] or state["status"] not in {"NEW", "PAUSED", "NEEDS_ATTENTION"}:
                raise ValueError("Session changed or not resumable")
            c.execute("UPDATE tasks SET status='QUEUED',updated=? WHERE id=?", (timestamp(), task_id))

    def claim(self):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("""SELECT * FROM tasks t WHERE status='QUEUED'
                AND NOT EXISTS (SELECT 1 FROM tasks r WHERE r.project=t.project AND r.status='RUNNING')
                ORDER BY priority DESC,id LIMIT 1""").fetchone()
            if row is None:
                return None
            c.execute("UPDATE tasks SET status='RUNNING',updated=? WHERE id=?", (timestamp(), row["id"]))
            return dict(row)

    def finish(self, task_id, result):
        if result not in {"READY_FOR_REVIEW", "LIMIT_REACHED", "PAUSED", "NEEDS_ATTENTION"}:
            raise ValueError("Invalid terminal result")
        with self.connect() as c:
            changed = c.execute("UPDATE tasks SET status=?,result=?,updated=? WHERE id=? AND status='RUNNING'",
                                (result, result, timestamp(), task_id)).rowcount
            if changed != 1:
                raise RuntimeError("Task no longer owned")

    def run_next(self, notify=lambda _: None, controller_factory=Controller):
        row = self.claim()
        if row is None:
            return None
        try:
            folder, _, digest, _, state = session_info(row["folder"])
            if digest != row["request_hash"]:
                raise ValueError("Approved request changed")
            if state["status"] == "RUNNING":
                raise RuntimeError("Uncertain existing session; inspect and reconcile before running")
            result = controller_factory(folder, notify).run()
        except Exception:
            # No automatic retry; inspect the session logs and approve again.
            result = "NEEDS_ATTENTION"
        self.finish(row["id"], result)
        return {"id": row["id"], "status": result}

    def reconcile(self, task_id):
        """Explicit operator action ONLY after confirming all prior processes stopped."""
        with self.connect() as c:
            row = c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row or row["status"] not in {"RUNNING", "NEEDS_ATTENTION"}:
            raise ValueError("Task is not awaiting reconciliation")
        folder, root, digest, _, _ = session_info(row["folder"])
        with project_lock(root):
            _, _, current_digest, _, state = session_info(folder)
            if digest != row["request_hash"] or current_digest != digest:
                raise ValueError("Approved request changed")
            if pid_alive(state.get("pid")):
                raise RuntimeError("Previous CLI PID still alive; reconciliation refused")
            with self.connect() as c:
                c.execute("BEGIN IMMEDIATE")
                current = c.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
                if not current or current["status"] not in {"RUNNING", "NEEDS_ATTENTION"}:
                    raise RuntimeError("Queue state changed; inspect again")
                # Preserve a terminal controller checkpoint rather than replaying it.
                terminal = state["status"] in {"READY_FOR_REVIEW", "LIMIT_REACHED"}
                result = state["status"] if terminal else "NEEDS_ATTENTION"
                if state["status"] == "RUNNING":
                    state.update(status="NEEDS_ATTENTION", error="Operator reconciled interrupted execution; review side effects before retry", pid=None, updated_at=now())
                    write_json(folder / "state.json", state)
                c.execute("UPDATE tasks SET status=?,result='operator reconciliation',updated=? WHERE id=?",
                          (result, timestamp(), task_id))
                return result
