"""Conversation-scoped JSON working state. No model-supplied SQL."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


class StateError(Exception):
    pass


class StateStore:
    MAX_KEYS = 128
    MAX_BYTES = 16384

    def __init__(self, path):
        self.path = Path(path).expanduser()

    def connect(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=2)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS working_state (
                conversation_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (conversation_id, key)
            )""")
            db.commit()
            return db
        except Exception:
            db.close()
            raise

    def execute(self, conversation_id, operation, args):
        if not conversation_id:
            raise StateError("A conversation ID is required for working state.")
        try:
            with closing(self.connect()) as db, db:
                if operation == "list":
                    rows = db.execute(
                        "SELECT key FROM working_state WHERE conversation_id=? ORDER BY key",
                        (conversation_id,)).fetchall()
                    return {"keys": [row[0] for row in rows]}
                key = args.key
                if operation == "get":
                    row = db.execute(
                        "SELECT value FROM working_state WHERE conversation_id=? AND key=?",
                        (conversation_id, key)).fetchone()
                    return {"key": key, "found": row is not None,
                            **({"value": json.loads(row[0])} if row else {})}
                if operation == "delete":
                    cursor = db.execute(
                        "DELETE FROM working_state WHERE conversation_id=? AND key=?",
                        (conversation_id, key))
                    return {"key": key, "deleted": bool(cursor.rowcount)}
                if operation != "set":
                    raise StateError("Unknown state operation.")
                value = json.dumps(args.value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
                if len(value.encode()) > self.MAX_BYTES:
                    raise StateError("State value exceeds 16 KiB.")
                db.execute("BEGIN IMMEDIATE")
                count = db.execute(
                    "SELECT COUNT(*) FROM working_state WHERE conversation_id=? AND key<>?",
                    (conversation_id, key)).fetchone()[0]
                if count >= self.MAX_KEYS:
                    raise StateError("Conversation state key limit reached.")
                db.execute("""INSERT INTO working_state (conversation_id, key, value)
                    VALUES (?, ?, ?) ON CONFLICT(conversation_id, key)
                    DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP""",
                    (conversation_id, key, value))
                return {"key": key, "stored": True}
        except (sqlite3.Error, OSError):
            raise StateError("Working state database unavailable.") from None
        except (ValueError, RecursionError):
            raise StateError("Invalid JSON state value.") from None
