"""Proactive background jobs: reminders, NEXUS watch and the morning brief.

Jobs run in the proxy's scheduler and deliver through the existing notification
store, so the interface, the Windows tray and Web Push all see them. No job calls
Gemini: texts are built locally from saved data and TLDR's public news, so they cost\nno tokens.

Private settings live in the Git-ignored `local/assistant.json`:

    {"dagsbrief": "07:30",                         # null turns the brief off
     "tysta_timmar": {"från": "23:00", "till": "07:00"},
     "nexus_bevakning": true}
"""

import asyncio
from datetime import time, timedelta
import json
import sqlite3
from pathlib import Path

from jarvis.calendar_store import from_utc_text, local_moment, now_local, spoken_moment
from jarvis.notice_text import reminder_notice
from jarvis.tech_news import brief_news, fetch_text, remember_presented

REPO = Path(__file__).resolve().parent.parent
SETTINGS_PATH = REPO / "local" / "assistant.json"
DEFAULTS = {"dagsbrief": "07:30", "tysta_timmar": {"från": "23:00", "till": "07:00"}, "nexus_bevakning": True}
REMINDER_INTERVAL_SECONDS = 30
BRIEF_INTERVAL_SECONDS = 60
NEXUS_INTERVAL_SECONDS = 300
NEXUS_FAILURES_BEFORE_NOTICE = 2  # About ten minutes without fresh telemetry.
BRIEF_LAST_HOUR = 18


# ── Settings ──

def clock(value):
    try:
        return time.fromisoformat(value) if isinstance(value, str) and len(value) == 5 else None
    except ValueError:
        return None


def load_settings(path=None):
    settings = json.loads(json.dumps(DEFAULTS))
    try:
        custom = json.loads(Path(path or SETTINGS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(custom, dict):
        return settings
    if "dagsbrief" in custom and (custom["dagsbrief"] is None or clock(custom["dagsbrief"])):
        settings["dagsbrief"] = custom["dagsbrief"]
    quiet = custom.get("tysta_timmar")
    if isinstance(quiet, dict) and clock(quiet.get("från")) and clock(quiet.get("till")):
        settings["tysta_timmar"] = {"från": quiet["från"], "till": quiet["till"]}
    for key in ("deadline_bevakning", "blockerade_uppdrag"):
        if type(custom.get(key)) is bool:
            settings[key] = custom[key]
    if type(custom.get("nexus_bevakning")) is bool:
        settings["nexus_bevakning"] = custom["nexus_bevakning"]
    return settings


def in_quiet_hours(now, settings):
    start, end = clock(settings["tysta_timmar"]["från"]), clock(settings["tysta_timmar"]["till"])
    current = now.time()
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def quiet_started_at(now, settings):
    """The moment the current quiet period began."""
    start = clock(settings["tysta_timmar"]["från"])
    day = now.date() if now.time() >= start else now.date() - timedelta(days=1)
    return local_moment(day, start)


# ── Reminders ──

def deliver_reminders(calendar, inbox, scheduler, now=None, personality=None):
    """Turn due calendar items into notices exactly once. Returns the number delivered.

    Reminders are delivered also during quiet hours, since the user chose the time.
    """
    now = now or now_local()
    failed = None
    delivered = 0
    for item in calendar.due_unnotified(now):
        state, text = reminder_notice(item, now, personality)
        key = f"{item['id']}@{item['due_at']}"
        try:
            if inbox.record("kalender", item["project"] or "", key, state, result=text):
                delivered += 1
            # The inbox transaction has committed. A crash here is safe to retry.
            calendar.mark_notified(item["id"], now, due_at=item["due_at"])
        except (OSError, sqlite3.Error) as error:
            failed = error
    if failed:
        raise failed  # Scheduler records the failure type and retries at the next interval.
    return delivered


# ── NEXUS watch ──

def describe_devices(facts):
    names = {True: "på", False: "av", None: "okänd"}
    return f"PS5 {names[facts.get('ps5')]}, Govee {names[facts.get('govee')]}"


async def watch_nexus(nexus, inbox, scheduler, settings, now=None):
    """Notify when NEXUS telemetry is lost or back, and once if the PS5 is on at night.

    Normal device changes made by the user are not notified. Returns the notice
    state that was recorded, or None.
    """
    now = now or now_local()

    async def no_display(_event):
        return None

    result = await nexus.run("status", no_display)
    facts = result.get("fakta") if result.get("status") == "avläst" else None
    if result.get("status") == "fel" and "nyckel" in str(result.get("fakta", "")).casefold():
        return None  # NEXUS keys are not configured on this computer: nothing to watch.
    available = isinstance(facts, dict) and facts.get("ps5") is not None and facts.get("govee") is not None
    previous = scheduler.get_value("nexus.state", "")
    quiet = in_quiet_hours(now, settings)

    if available:
        scheduler.set_value("nexus.failures", 0)
        scheduler.set_value("nexus.last", {"at": now.isoformat(), "facts": facts})
        scheduler.set_value("nexus.state", "ok")
        night_start = quiet_started_at(now, settings)
        if (quiet and facts.get("ps5") is True and now - night_start < timedelta(hours=1)
                and scheduler.claim(f"nexus:ps5-natt:{night_start.date()}")):
            inbox.record("nexus", "", f"ps5-{night_start.date()}", "ps5_night",
                         result="PS5 är fortfarande på nu när de tysta timmarna börjar.")
            return "ps5_night"
        if previous == "offline" and not quiet:
            inbox.record("nexus", "", f"online-{now:%Y%m%dT%H%M}", "online",
                         result=f"NEXUS har färsk telemetri igen. {describe_devices(facts)}.")
            return "online"
        return None

    failures = scheduler.get_value("nexus.failures", 0) + 1
    scheduler.set_value("nexus.failures", failures)
    if failures >= NEXUS_FAILURES_BEFORE_NOTICE and previous != "offline" and not quiet:
        scheduler.set_value("nexus.state", "offline")
        inbox.record("nexus", "", f"offline-{now:%Y%m%dT%H%M}", "offline",
                     result="NEXUS saknar färsk telemetri från PS5 eller Govee sedan ungefär tio minuter. "
                            + (result.get("förklaring") or "NEXUS kunde inte nås från JARVIS."))
        return "offline"
    return None


# ── Daily brief ──

def calendar_lines(calendar, now):
    """Today's events, reminders and deadlines, and deadlines in the next three days."""
    today = now.date()
    start = local_moment(today, time(0, 0))
    items = calendar.between(start, start + timedelta(days=1), limit=20)
    soon = [item for item in calendar.between(start + timedelta(days=1), start + timedelta(days=4), limit=20)
            if item["kind"] == "deadline"]
    lines = []
    groups = (("händelse", "Kalender idag:"), ("påminnelse", "Påminnelser idag:"), ("deadline", "Deadlines idag:"))
    for kind, heading in groups:
        chosen = [item for item in items if item["kind"] == kind]
        if not chosen:
            continue
        lines.append(heading)
        for item in chosen[:5]:
            moment = from_utc_text(item["due_at"])
            when = f"{moment:%H:%M}" if item["has_time"] else "under dagen"
            lines.append(f"• {when} {item['title']}")
        if len(chosen) > 5:
            lines.append(f"• och {len(chosen) - 5} till.")
    if not items:
        lines.append("Inget i kalendern och inga påminnelser idag.")
    for item in soon[:3]:
        lines.append(f"Deadline {spoken_moment(from_utc_text(item['due_at']), has_time=False)}: {item['title']}")
    return lines


def build_brief(calendar, now, news_lines=()):
    # NEXUS and agent results have their own notices, so the brief does not repeat them.
    lines = [f"Morgonbrief för {spoken_moment(now, has_time=False)}."]
    lines.extend(calendar_lines(calendar, now))
    lines.extend(news_lines)
    return "\n".join(lines)


def brief_is_due(scheduler, settings, now):
    brief_time = clock(settings.get("dagsbrief"))
    if (brief_time is None or now.time() < brief_time or now.hour >= BRIEF_LAST_HOUR
            or in_quiet_hours(now, settings)):
        return False
    return scheduler.get_value("dagsbrief.day") != now.date().isoformat()


async def daily_brief(calendar, inbox, scheduler, settings, now=None, memory=None, fetch=None):
    """Create today's brief once, after the chosen time and before evening. Returns True if created.

    TLDR news are added when they can be read. A network error only leaves the news
    out: the calendar and reminders are always delivered.
    """
    now = now or now_local()
    if not await asyncio.to_thread(brief_is_due, scheduler, settings, now):
        return False
    news, chosen = await brief_news(scheduler, now, memory, fetch or fetch_text)
    text = await asyncio.to_thread(build_brief, calendar, now, news)
    await asyncio.to_thread(inbox.record, "dagsbrief", "", now.date().isoformat(), "brief", result=text)
    scheduler.set_value("dagsbrief.day", now.date().isoformat())
    remember_presented(scheduler, chosen)
    return True

# ── Registration ──

def register_jobs(scheduler, calendar, inbox, nexus=None, settings_path=None, personality=None, memory=None):
    async def reminders():
        await asyncio.to_thread(deliver_reminders, calendar, inbox, scheduler, None, personality)

    async def brief():
        settings = await asyncio.to_thread(load_settings, settings_path)
        await daily_brief(calendar, inbox, scheduler, settings, memory=memory)

    async def nexus_watch():
        settings = await asyncio.to_thread(load_settings, settings_path)
        if settings["nexus_bevakning"]:
            await watch_nexus(nexus, inbox, scheduler, settings)

    scheduler.register("kalender_paminnelser", REMINDER_INTERVAL_SECONDS, reminders)
    scheduler.register("dagsbrief", BRIEF_INTERVAL_SECONDS, brief)
    if nexus is not None:
        scheduler.register("nexus_bevakning", NEXUS_INTERVAL_SECONDS, nexus_watch)


def follow_up(tasks, calendar, inbox, settings, now=None):
    """No model calls. Only observed blockers and outstanding deadlines can create a notice."""
    now = now or now_local()
    if in_quiet_hours(now, settings):
        return
    if settings.get("deadline_bevakning", True):
        for item in calendar.between(now, now + timedelta(hours=24), limit=50):
            if item["kind"] == "deadline" and from_utc_text(item["due_at"]) > now:
                key = f"{item['id']}@{item['due_at']}"
                inbox.record("planering", item["project"] or "", key, "upcoming",
                             result=f"Deadline inom ett dygn. {item['title']}. Välj nästa delmål i projektöversikten.")
    if settings.get("blockerade_uppdrag", True):
        from .agent_workflow import AgentWorkflows
        for project in tasks.manager.list_projects():
            flows = AgentWorkflows(tasks).list(project["id"])
            if not flows:
                continue
            flow = flows[0]
            # A dead worker has had its one notice, with the cause.
            if (flow.get("dismissed_at") or flow.get("worker_lost") or flow["status"] not in {"attention", "completed_with_findings"}
                    or not flow.get("finished_at")):
                continue
            age = now - from_utc_text(flow["finished_at"])
            if timedelta(days=1) <= age < timedelta(days=7):
                inbox.record("planering", project["id"], flow["id"], "blocked",
                             result="Senaste flödet behöver uppföljning. Öppna steget på agentsidan.")
