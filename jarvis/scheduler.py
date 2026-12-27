"""Small persistent scheduler for background jobs in the JARVIS proxy.

Jobs keep their next run time in SQLite, so a restart neither repeats a job that
is not due nor forgets one that is. A job that was missed while the computer was
off runs once at the next start, never once per missed interval.
The reminder inbox commits an idempotent delivery before the calendar acknowledges it.
"""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import sqlite3
import time

LOG = logging.getLogger("jarvis.scheduler")


@dataclass
class Job:
    name: str
    interval_seconds: float
    action: object  # async callable without arguments


class Scheduler:
    def __init__(self, path):
        self.path = Path(path)
        self.jobs = {}

    @contextmanager
    def connect(self):
        # Same pattern as Notifications: commit on success and always close the file.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS jobs (
                        name TEXT PRIMARY KEY,
                        next_run REAL NOT NULL,
                        last_run REAL,
                        last_status TEXT
                    )""")
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS deliveries (
                        key TEXT PRIMARY KEY,
                        created_at REAL NOT NULL
                    )""")
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS job_state (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )""")
                yield connection
        finally:
            connection.close()

    def register(self, name, interval_seconds, action):
        if not name or interval_seconds < 1:
            raise ValueError("A job needs a name and an interval of at least one second.")
        self.jobs[name] = Job(name, float(interval_seconds), action)

    def next_run(self, connection, job, now):
        row = connection.execute("SELECT next_run FROM jobs WHERE name = ?", (job.name,)).fetchone()
        if row is None:
            # A new job runs at the first check.
            connection.execute("INSERT INTO jobs (name, next_run) VALUES (?, ?)", (job.name, now))
            return now
        return row[0]

    def finish(self, job, now, status):
        with self.connect() as connection:
            connection.execute(
                "UPDATE jobs SET next_run = ?, last_run = ?, last_status = ? WHERE name = ?",
                (now + job.interval_seconds, now, status, job.name),
            )

    async def run_due(self, now=None, urgent=None):
        """Run every due job once. Returns the names of the jobs that ran."""
        if not self.jobs:
            return []
        now = time.time() if now is None else now
        def due_jobs():
            with self.connect() as connection:
                return [job for job in self.jobs.values()
                        if (urgent is None or (job.name == "kalender_paminnelser") == urgent)
                        and self.next_run(connection, job, now) <= now]

        due = await asyncio.to_thread(due_jobs)
        ran = []
        for job in due:
            try:
                await job.action()
                status = "ok"
            except Exception as error:
                # Only the error type is logged; job data can be private.
                status = type(error).__name__
                LOG.warning("Scheduled job %s failed (%s)", job.name, status)
            await asyncio.to_thread(self.finish, job, now, status)
            ran.append(job.name)
        return ran

    def claim(self, key, now=None):
        """Reserve a delivery key. True only the first time, also after restarts."""
        now = time.time() if now is None else now
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO deliveries (key, created_at) VALUES (?, ?)", (key, now))
            return cursor.rowcount == 1

    def get_value(self, key, default=None):
        """Small persistent state for jobs, for example the last seen NEXUS state."""
        with self.connect() as connection:
            row = connection.execute("SELECT value FROM job_state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_value(self, key, value):
        with self.connect() as connection:
            connection.execute("INSERT OR REPLACE INTO job_state (key, value) VALUES (?, ?)",
                               (key, json.dumps(value, ensure_ascii=False)))

    def status(self):
        if not self.path.is_file():
            return []
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT name, next_run, last_run, last_status FROM jobs ORDER BY name").fetchall()
        return [{"name": name, "next_run": next_run, "last_run": last_run, "last_status": status}
                for name, next_run, last_run, status in rows]

    async def run_forever(self, tick_seconds=15):
        # Two serial lanes. Slow remote calls never occupy the reminder lane.
        await asyncio.gather(self._lane(True, tick_seconds), self._lane(False, tick_seconds))

    async def _lane(self, urgent, tick_seconds):
        while True:
            try:
                await self.run_due(urgent=urgent)
            except Exception as error:
                LOG.warning("Scheduler check failed (%s)", type(error).__name__)
            await asyncio.sleep(tick_seconds)
