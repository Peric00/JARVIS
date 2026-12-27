"""Local calendar for events, reminders and deadlines.

Times are entered and shown in Europe/Stockholm and stored as UTC ISO text.
The database lives under the Git-ignored data directory.
"""

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

STOCKHOLM = ZoneInfo("Europe/Stockholm")
KINDS = ("påminnelse", "händelse", "deadline")
DEADLINE_NOTICE_TIME = time(9, 0)
WEEKDAYS = ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag")
MONTHS = ("januari", "februari", "mars", "april", "maj", "juni", "juli",
          "augusti", "september", "oktober", "november", "december")
REPO = Path(__file__).resolve().parent.parent
DEFAULT_PATH = REPO / "data" / "personal" / "calendar.sqlite3"


def now_local():
    return datetime.now(STOCKHOLM)


def parse_date(value):
    if not isinstance(value, str):
        raise ValueError
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError
    return parsed


def parse_time(value):
    if not isinstance(value, str) or len(value) != 5:
        raise ValueError
    return time.fromisoformat(value)


def local_moment(day, clock):
    # fold=0 picks the first occurrence when the clock is set back in October.
    return datetime.combine(day, clock, tzinfo=STOCKHOLM)


def to_utc_text(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def from_utc_text(text):
    return datetime.fromisoformat(text).astimezone(STOCKHOLM)


def spoken_moment(moment, has_time=True):
    text = f"{WEEKDAYS[moment.weekday()]} {moment.day} {MONTHS[moment.month - 1]}"
    if moment.year != now_local().year:
        text += f" {moment.year}"
    return text + (f" klockan {moment:%H:%M}" if has_time else "")


def clean_text(value, limit):
    if not isinstance(value, str):
        raise ValueError
    text = " ".join(value.split())
    if not text or len(text) > limit:
        raise ValueError
    return text


class CalendarStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_PATH

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS calendar_items (
                        id INTEGER PRIMARY KEY,
                        kind TEXT NOT NULL,
                        title TEXT NOT NULL,
                        due_at TEXT NOT NULL,
                        has_time INTEGER NOT NULL,
                        project TEXT,
                        created_at TEXT NOT NULL,
                        done_at TEXT,
                        notified_at TEXT
                    )""")
                yield connection
        finally:
            connection.close()

    @staticmethod
    def moment_for(kind, day, clock):
        if kind not in KINDS:
            raise ValueError
        if clock is None and kind != "deadline":
            raise ValueError  # Reminders and events need a time.
        return local_moment(day, clock or DEADLINE_NOTICE_TIME), clock is not None

    def add(self, kind, title, day_text, time_text=None, project=None, now=None):
        now = now or now_local()
        day = parse_date(day_text)
        clock = parse_time(time_text) if time_text else None
        moment, has_time = self.moment_for(kind, day, clock)
        if kind == "deadline" and day < now.date() or kind != "deadline" and moment < now - timedelta(minutes=1):
            raise ValueError("Tiden har redan passerat.")
        if day > now.date() + timedelta(days=3 * 366):
            raise ValueError
        title = clean_text(title, 200)
        project = clean_text(project, 100).lower() if project else None
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO calendar_items (kind, title, due_at, has_time, project, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (kind, title, to_utc_text(moment), int(has_time), project, to_utc_text(now)))
            return self.get(cursor.lastrowid, connection)

    def get(self, identity, connection=None):
        if connection is None:
            with self.connect() as fresh:
                return self.get(identity, fresh)
        row = connection.execute("SELECT * FROM calendar_items WHERE id = ?", (identity,)).fetchone()
        return dict(row) if row else None

    def between(self, start, end, project=None, include_done=False, limit=10):
        conditions = ["due_at >= ?", "due_at < ?"]
        values = [to_utc_text(start), to_utc_text(end)]
        if not include_done:
            conditions.append("done_at IS NULL")
        if project:
            conditions.append("project = ?")
            values.append(project)
        if not self.path.is_file():
            return []
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM calendar_items WHERE {' AND '.join(conditions)} ORDER BY due_at, id LIMIT ?",
                (*values, limit))
            return [dict(row) for row in rows]

    def update(self, identity, title=None, day_text=None, time_text=None, done=None, now=None):
        now = now or now_local()
        with self.connect() as connection:
            item = self.get(identity, connection)
            if item is None:
                return None
            changes = {}
            if title is not None:
                changes["title"] = clean_text(title, 200)
            if day_text is not None or time_text is not None:
                current = from_utc_text(item["due_at"])
                day = parse_date(day_text) if day_text is not None else current.date()
                clock = parse_time(time_text) if time_text else (current.time() if item["has_time"] else None)
                moment, has_time = self.moment_for(item["kind"], day, clock)
                if moment < now - timedelta(minutes=1) and not (item["kind"] == "deadline" and day >= now.date()):
                    raise ValueError("Tiden har redan passerat.")
                changes.update(due_at=to_utc_text(moment), has_time=int(has_time), notified_at=None)
            if done is not None:
                changes["done_at"] = to_utc_text(now) if done else None
            if changes:
                assignments = ", ".join(f"{name} = ?" for name in changes)
                connection.execute(f"UPDATE calendar_items SET {assignments} WHERE id = ?",
                                   (*changes.values(), identity))
            return self.get(identity, connection)

    def delete(self, identity):
        with self.connect() as connection:
            return connection.execute("DELETE FROM calendar_items WHERE id = ?", (identity,)).rowcount == 1

    def due_unnotified(self, now=None, limit=20):
        now = now or now_local()
        if not self.path.is_file():
            return []
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM calendar_items WHERE due_at <= ? AND notified_at IS NULL AND done_at IS NULL "
                "ORDER BY due_at, id LIMIT ?", (to_utc_text(now), limit))
            return [dict(row) for row in rows]

    def mark_notified(self, identity, now=None, due_at=None):
        with self.connect() as connection:
            connection.execute("UPDATE calendar_items SET notified_at = ? WHERE id = ? "
                               "AND (? IS NULL OR due_at = ?) AND done_at IS NULL",
                               (to_utc_text(now or now_local()), identity, due_at, due_at))


def public_item(item):
    moment = from_utc_text(item["due_at"])
    return {
        "id": item["id"], "typ": item["kind"], "titel": item["title"],
        "när": spoken_moment(moment, bool(item["has_time"])),
        "datum": moment.date().isoformat(), "tid": f"{moment:%H:%M}" if item["has_time"] else None,
        "projekt": item["project"], "klar": item["done_at"] is not None,
    }
