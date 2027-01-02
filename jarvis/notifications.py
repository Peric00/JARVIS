"""Persistent notification receipts. Task outcomes remain in their source stores."""

import sqlite3
from contextlib import contextmanager
from uuid import uuid4

from jarvis.project_manager import timestamp


# What JARVIS says by himself: an agent's outcome, or that it needs the user. A Hermes approval belongs to one
# running call and is only worth saying while it is fresh.
OUTCOMES = {
    "agent": ("completed", "completed_with_findings", "attention", "stopped"),
    "codex": ("completed", "failed", "interrupted", "stopped"),
    "hermes": ("completed", "failed", "cancelled", "interrupted", "unknown"),
    "sökning": ("completed",),  # An answer that was found after the call had ended (jarvis/web_research.py).
}
FRESH_APPROVAL_SECONDS = 120
VISIBLE = "NOT EXISTS (SELECT 1 FROM notification_exclusions e WHERE e.id = notifications.id)"


class Notifications:
    def __init__(self, directory):
        self.directory = directory

    @contextmanager
    def connect(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.directory / ".notifications.sqlite3")
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS notifications (
                        id TEXT PRIMARY KEY, source TEXT NOT NULL, project TEXT NOT NULL,
                        task TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
                        read_at TEXT, result TEXT, told_at TEXT, UNIQUE (source, project, task, state)
                    )
                """)
                columns = {column["name"] for column in connection.execute("PRAGMA table_info(notifications)")}
                if "result" not in columns:
                    connection.execute("ALTER TABLE notifications ADD COLUMN result TEXT")
                if "told_at" not in columns:
                    self._add_told(connection)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS push_subscriptions (
                        endpoint TEXT PRIMARY KEY, details TEXT NOT NULL, since INTEGER NOT NULL
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS push_deliveries (
                        endpoint TEXT NOT NULL, notice_id TEXT NOT NULL, retry_at INTEGER NOT NULL,
                        PRIMARY KEY (endpoint, notice_id)
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS notification_exclusions (
                        id TEXT PRIMARY KEY, reason TEXT NOT NULL
                    )
                """)
                yield connection
        finally:
            connection.close()

    def _add_told(self, connection):
        """told_at: when JARVIS said the outcome aloud. Older outcomes are history and are never read out in a row."""
        try:
            connection.execute("ALTER TABLE notifications ADD COLUMN told_at TEXT")
        except sqlite3.OperationalError:
            return  # Another process added it at the same moment.
        connection.execute("UPDATE notifications SET told_at = ?", (timestamp(),))

    def record(self, source, project, task, state, created_at=None, result=None):
        with self.connect() as connection:
            # A retry can cross the due/missed threshold. Keep the original delivery.
            connection.execute("BEGIN IMMEDIATE")
            if source == "kalender" and connection.execute(
                    "SELECT 1 FROM notifications WHERE source = ? AND task = ?", (source, task)).fetchone():
                return False
            cursor = connection.execute("""
                INSERT OR IGNORE INTO notifications
                    (id, source, project, task, state, created_at, result) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (uuid4().hex, source, project, task, state, created_at or timestamp(), result))
            return cursor.rowcount == 1

    def exclude(self, identities, reason):
        """Keep verified test records for audit while excluding them from the inbox."""
        with self.connect() as connection:
            connection.executemany("""
                INSERT OR IGNORE INTO notification_exclusions (id, reason)
                SELECT id, ? FROM notifications WHERE id = ?
            """, [(reason, identity) for identity in identities])

    def for_voice(self, source, scope, preferred=None):
        conditions = [VISIBLE]
        parameters = []
        if source != "alla":
            conditions.append("source = ?")
            parameters.append(source)
        if scope == "olästa":
            conditions.append("read_at IS NULL")
        if scope == "färdiga":
            conditions.append("state = 'completed'")
        where = " AND ".join(conditions)
        with self.connect() as connection:
            if preferred and scope == "senaste":
                row = connection.execute(
                    f"SELECT * FROM notifications WHERE {where} AND id = ?", (*parameters, preferred)
                ).fetchone()
                if row:
                    return [dict(row)]
            rows = connection.execute(
                f"SELECT * FROM notifications WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (*parameters, 1 if scope == "senaste" else 3),
            )
            return [dict(row) for row in rows]

    def list(self):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(f"""
                SELECT id, source, project, task, state, created_at, read_at, substr(result, 1, 160) AS preview
                FROM notifications WHERE {VISIBLE} ORDER BY read_at IS NOT NULL, created_at DESC, rowid DESC LIMIT 100
            """)]

    def unread_count(self):
        with self.connect() as connection:
            return connection.execute(f"SELECT count(*) FROM notifications WHERE {VISIBLE} AND read_at IS NULL").fetchone()[0]

    def untold(self, limit=3):
        """Agent outcomes JARVIS has not said yet and the user has not opened, oldest first."""
        known = " OR ".join(f"(source = '{source}' AND state IN ({', '.join(repr(state) for state in states)}))"
                            for source, states in OUTCOMES.items())
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(f"""
                SELECT * FROM notifications WHERE {VISIBLE} AND told_at IS NULL AND read_at IS NULL
                    AND ({known} OR (source = 'hermes' AND state = 'approval'
                                     AND unixepoch(created_at) > unixepoch() - {FRESH_APPROVAL_SECONDS}))
                ORDER BY created_at, rowid LIMIT ?
            """, (limit,))]

    def told(self, identities):
        """JARVIS has said these outcomes. They are never said by themselves again."""
        with self.connect() as connection:
            connection.executemany("UPDATE notifications SET told_at = COALESCE(told_at, ?) WHERE id = ?",
                                   [(timestamp(), identity) for identity in identities])

    def told_since(self, source, moment):
        """An answer from this source was given in the call itself, so its notice has nothing new to say."""
        with self.connect() as connection:
            connection.execute("UPDATE notifications SET told_at = ? WHERE told_at IS NULL AND source = ? "
                               "AND unixepoch(created_at) >= unixepoch(?)", (timestamp(), source, moment))

    def latest_unread(self):
        """The newest unread notice that JARVIS has not already told about."""
        with self.connect() as connection:
            row = connection.execute(f"""
                SELECT id, source, state FROM notifications
                WHERE {VISIBLE} AND read_at IS NULL AND told_at IS NULL ORDER BY created_at DESC, rowid DESC LIMIT 1
            """).fetchone()
            return dict(row) if row else None

    def get(self, identity):
        with self.connect() as connection:
            row = connection.execute(f"SELECT * FROM notifications WHERE {VISIBLE} AND id = ?", (identity,)).fetchone()
            return dict(row) if row else None

    def read(self, identity):
        with self.connect() as connection:
            return connection.execute("""
                UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ?
            """, (timestamp(), identity)).rowcount == 1

    def read_all(self):
        """Mark every visible unread notice as read. Returns how many changed."""
        with self.connect() as connection:
            return connection.execute(f"""
                UPDATE notifications SET read_at = ? WHERE read_at IS NULL AND {VISIBLE}
            """, (timestamp(),)).rowcount
