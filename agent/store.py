from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db = self.directory / "runs.sqlite3"
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS session_runs (session_id TEXT, run_id TEXT UNIQUE)")
            conn.execute("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, session_id TEXT, run_id TEXT, payload TEXT)")
            conn.execute("CREATE INDEX IF NOT EXISTS session_event_idx ON events(session_id)")

    def create_session(self, session_id, title="Новая сессия"):
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO sessions VALUES (?,?)", (session_id, title))

    def sessions(self):
        with self.connect() as conn:
            return [{"id": i, "title": t} for i, t in conn.execute("SELECT * FROM sessions ORDER BY rowid DESC")]

    def runs(self, session_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT state FROM session_runs JOIN runs ON run_id = id "
                                "WHERE session_id = ? ORDER BY session_runs.rowid", (session_id,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def events(self, session_id):
        with self.connect() as conn:
            rows = conn.execute("SELECT payload FROM events WHERE session_id=? ORDER BY rowid", (session_id,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def log(self, event):
        with self.connect() as conn:
            conn.execute("INSERT INTO events VALUES (?,?,?,?)", (event["id"], event["session_id"],
                         event["run_id"], json.dumps(event, ensure_ascii=False)))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db, timeout=10)
        conn.execute("PRAGMA synchronous=FULL")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def load(self, run_id):
        with self.connect() as conn:
            row = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError(f"Неизвестный идентификатор запуска run_id: {run_id}")
        return json.loads(row[0])

    def save(self, state, *, create=False, events=()):
        payload = json.dumps(state, ensure_ascii=False)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if create:
                conn.execute("INSERT INTO runs VALUES (?,?)", (state["run_id"], payload))
                if state.get("session_id"):
                    conn.execute("INSERT INTO session_runs VALUES (?,?)", (state["session_id"], state["run_id"]))
            else:
                conn.execute("UPDATE runs SET state=? WHERE id=?", (payload, state["run_id"]))
            conn.executemany("INSERT INTO events VALUES (?,?,?,?)",
                             [(e["id"], e["session_id"], e["run_id"], json.dumps(e, ensure_ascii=False)) for e in events])

    @contextmanager
    def workspace_lock(self, root):
        import hashlib
        import os
        name = hashlib.sha256(str(root).encode()).hexdigest()
        path = self.directory / (name + ".lock")
        with path.open("a+b") as handle:
            handle.seek(0)
            handle.write(b"0")
            handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise ValueError("Рабочая директория занята другим процессом агента") from exc
            else:
                import fcntl
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise ValueError("Рабочая директория занята другим процессом агента") from exc
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)
