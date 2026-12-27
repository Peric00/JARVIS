"""Read the installed data through SQLite backup and exercise additive upgrades on copies."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .notifications import Notifications
from .personal_memory import MemoryStore, fingerprint
from .project_manager import ProjectManager


def check(root):
    root = Path(root).resolve(strict=True)
    with TemporaryDirectory() as folder:
        destination = Path(folder)
        for source in root.rglob("*.sqlite3"):
            if not source.resolve().is_relative_to(root) or source.is_symlink():
                raise ValueError("Unexpected database location")
            target = destination / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
                with closing(sqlite3.connect(target)) as backup:
                    live.backup(backup)
                    if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise ValueError("Database integrity check failed")
                    tables = {r[0] for r in backup.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "memories" in tables:
                with MemoryStore(target).connect() as db:
                    db.execute("INSERT INTO memory_index(memory_index) VALUES ('integrity-check')")
                    if db.execute("SELECT id FROM memories EXCEPT SELECT rowid FROM memory_index").fetchone():
                        raise ValueError("Missing memory index entry")
            if "project" in tables and target.name == "memory.sqlite3":
                manager = ProjectManager(target.parent.parent)
                with manager._connect(target.parent.name) as connection:
                    connection.execute("SELECT id, status, details FROM coding_tasks LIMIT 0")
            if target.name == ".notifications.sqlite3":
                with Notifications(target.parent).connect() as connection:
                    connection.execute("SELECT result FROM notifications LIMIT 0")


def prepare_memory_restore(backup, latest, destination):
    """Offline only. Rebuild a NEW database with the newest known privacy choices.

    The operator must supply an intact post-deletion snapshot. Never install this
    candidate automatically or assume an older backup contains the latest choices.
    """
    backup, latest, destination = map(Path, (backup, latest, destination))
    if not latest.is_file() or latest.samefile(backup):
        raise ValueError("A separate, up-to-date privacy snapshot is required")
    with closing(sqlite3.connect(latest.resolve().as_uri() + "?mode=ro", uri=True)) as current:
        current.execute("BEGIN")
        if current.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Privacy snapshot is damaged")
        forgotten = dict(current.execute("SELECT fingerprint, forgotten_at FROM forgotten"))
        allowed = dict(current.execute("SELECT text, voice FROM memories"))
        auto = current.execute("SELECT value FROM memory_settings WHERE key='auto'").fetchone()
    with closing(sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        rows = list(source.execute("SELECT * FROM memories"))
    # Never copy old SQLite pages, text indexes or records absent from the latest snapshot.
    destination.touch(exist_ok=False, mode=0o600)
    with MemoryStore(destination).connect() as db:
        db.execute("INSERT INTO memory_settings VALUES ('auto', ?)", (auto[0] if auto else "on",))
        db.executemany("INSERT INTO forgotten VALUES (?, ?)", forgotten.items())
        for row in rows:
            text = row["text"]
            if text not in allowed or fingerprint(text) in forgotten:
                continue
            db.execute("INSERT INTO memories VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (row["id"], text, row["category"], int(bool(allowed[text] and row["voice"])),
                        row["source"], row["created_at"], row["updated_at"]))
            db.execute("INSERT INTO memory_index(rowid, text) VALUES (?, ?)", (row["id"], text))
        return db.execute("SELECT count(*) FROM memories").fetchone()[0]


if __name__ == "__main__":
    check(Path("data"))
