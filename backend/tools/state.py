"""Global JSON working state. No model-supplied SQL."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


class StateError(Exception):
    pass


class StateStore:
    GLOBAL = "global"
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
            self.migrate(db)
            return db
        except Exception:
            db.close()
            raise

    def migrate(self, db):
        # Keep legacy rows intact as an archive, and copy them exactly once.
        # Newest value wins the original name; older collisions get unique keys.
        db.execute("BEGIN IMMEDIATE")
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS state_migrations (name TEXT PRIMARY KEY)")
            if db.execute("SELECT 1 FROM state_migrations WHERE name=?",
                          ("global_v1",)).fetchone():
                return
            rows = db.execute("""SELECT conversation_id, key, value, updated_at
                FROM working_state WHERE conversation_id<>?
                ORDER BY updated_at DESC, conversation_id, key""", (self.GLOBAL,)).fetchall()
            used = {row[0] for row in db.execute(
                "SELECT key FROM working_state WHERE conversation_id=?", (self.GLOBAL,))}
            reserved = used | {row[1] for row in rows}
            for scope, key, value, updated_at in rows:
                target = key
                if target in used:
                    import hashlib
                    digest = hashlib.sha256((scope + ":" + key).encode()).hexdigest()[:16]
                    base = key[:100] + ".legacy." + digest
                    target = base
                    index = 1
                    while target in reserved or target in used:
                        target = base[:116] + "." + str(index)
                        index += 1
                db.execute("""INSERT INTO working_state (conversation_id, key, value, updated_at)
                    VALUES (?, ?, ?, ?)""", (self.GLOBAL, target, value, updated_at))
                used.add(target)
            db.execute("INSERT INTO state_migrations (name) VALUES (?)", ("global_v1",))

    def execute(self, operation, args):
        conversation_id = self.GLOBAL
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
                    raise StateError("Global state key limit reached.")
                db.execute("""INSERT INTO working_state (conversation_id, key, value)
                    VALUES (?, ?, ?) ON CONFLICT(conversation_id, key)
                    DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP""",
                    (conversation_id, key, value))
                return {"key": key, "stored": True}
        except (sqlite3.Error, OSError):
            raise StateError("Working state database unavailable.") from None
        except (ValueError, RecursionError):
            raise StateError("Invalid JSON state value.") from None
