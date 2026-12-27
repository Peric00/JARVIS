"""Read bounded project evidence, keeping laptop, server and deployment facts separate."""
from datetime import timedelta
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from .agent_results import correction_view
from .agent_workflow import AgentWorkflows, STEP_NAMES
from .calendar_store import from_utc_text, now_local
from .codex_tasks import git_output, safe_text
from .personal_memory import clean_text, AUTO_SENSITIVE
from .project_manager import DEVELOPMENT_PLAN, timestamp


def repository(tasks, project_id, records):
    result = {"source": "Git på servern" if os.getenv("JARVIS_PUBLIC_ORIGIN") else "Git på denna dator",
              "checked": timestamp(), "state": "unknown", "ahead": None}
    # A model cannot supply a path. Only previously approved local work is eligible.
    approved = next((r for r in records if r.get("approval_note") and r.get("target")), None)
    if not approved or approved.get("project_id") != project_id:
        return result
    root = Path(approved["target"])
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        return result

    def git(*args):
        return git_output(root, "--no-optional-locks", "-c", "core.fsmonitor=false", *args)

    try:
        if Path(git("rev-parse", "--show-toplevel")).resolve() != root:
            return result
        head = git("rev-parse", "HEAD")
        dirty = len(git("status", "--porcelain", "--untracked-files=normal").splitlines())
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        log = git("log", "-3", "--format=%h %cs %s").splitlines()
        try:
            # Never fetch or contact a remote. The tracking ref may itself be stale.
            ahead = int(git("rev-list", "--count", "@{upstream}..HEAD"))
        except ValueError:
            ahead = None
        if head != git("rev-parse", "HEAD"):
            return result
        result.update(state="observed", head=head, changes=dirty, branch=safe_text(branch)[:100],
                      ahead=ahead, commits=[safe_text(row)[:140] for row in log], checked=timestamp())
    except (ValueError, OSError):
        pass
    return result


def last_entry(project, kind):
    for entry in reversed(project["entries"]):
        if entry["kind"] == kind:
            return {"text": safe_text(entry["text"])[:360], "at": entry["created_at"]}
    return None


def checkpoint(manager, project_id, text, minutes):
    text = clean_text(text)
    if AUTO_SENSITIVE.search(text) or safe_text(text) != text or type(minutes) is not int or not 1 <= minutes <= 480:
        raise ValueError("Invalid work note")
    manager.get_project(project_id)
    with manager._connect(project_id) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM entries WHERE kind='checkpoint'")
        db.execute("INSERT INTO entries(kind,text,created_at) VALUES('checkpoint',?,?)",
                   (json.dumps({"text": text, "minutes": minutes}), timestamp()))


def current_note(project):
    entry = next((e for e in reversed(project["entries"]) if e["kind"] == "checkpoint"), None)
    if entry:
        return {**json.loads(entry["text"]), "at": entry["created_at"]}
    return None


def save_research(manager, question, answer):
    """Only store a project note when the original question explicitly names one project."""
    matches = [p for p in manager.list_projects()
               if re.search(rf"(?<![\w-]){re.escape(p['id'])}(?![\w-])", question, re.I)]
    if len(matches) != 1 or not answer or safe_text(question + answer) != question + answer:
        return
    if AUTO_SENSITIVE.search(question) or re.search(r"AIza[\w-]{30,}|PRIVATE KEY", answer):
        return
    sources = []
    for url in re.findall(r'https://[^\s<>"\])]+', answer[:10000]):
        try:
            parts = urlsplit(url.rstrip(".,;"))
            if (parts.hostname and "." in parts.hostname and not parts.username and not parts.password
                    and not parts.hostname.endswith(".ts.net")):
                sources.append(parts._replace(query="", fragment="").geturl()[:300])
        except ValueError:
            continue
    note = {"question": question[:300], "answer": re.sub(r"https?://\S+", "[källa]", answer)[:1200],
            "sources": list(dict.fromkeys(sources))[:5], "verified": False}
    manager._add_entry(matches[0]["id"], "research", json.dumps(note))


def research_note(project):
    for entry in reversed(project["entries"]):
        if entry["kind"] == "research":
            return {**json.loads(entry["text"]), "at": entry["created_at"]}
    return None


def workflow_view(flow, by_id):
    steps = []
    for task_id in flow["tasks"]:
        task = by_id.get(task_id, {})
        report = task.get("result") or {}
        steps.append({"id": task_id, "agent": task.get("agent"), "kind": task.get("kind"),
                      "state": task.get("status", "unknown"), "after": task.get("depends_on"),
                      "start": task.get("started_at"), "end": task.get("finished_at"),
                      "write": (task.get("permissions") or {}).get("write"),
                      "summary": safe_text(report.get("summary") or "")[:320],
                      "error": safe_text(task.get("error") or "")[:220],
                      "reported": report.get("tests_status"), "receipt": report.get("verification"),
                      "correction": correction_view(task) if task else None,
                      "commit": report.get("git_commit"), "review": report.get("outcome")})
    return {"research": flow.get("research"), "id": flow["id"], "state": flow["status"], "goal": safe_text(flow.get("description") or flow["reason"])[:240],
            "version": flow["plan_version"], "steps": steps, "rounds": flow["rounds"],
            "plan": [STEP_NAMES[step] for step in flow["steps"]], "at": flow["created_at"]}


def overview(tasks, project_id):
    project = tasks.manager.get_project(project_id)
    records = tasks.list_tasks(project_id)
    by_id = {r["id"]: r for r in records}
    flows = AgentWorkflows(tasks).list(project_id)
    git = repository(tasks, project_id, records)
    tested = next((r for r in records if (r.get("result") or {}).get("verification")), None)
    proof = dict(tested["result"]["verification"]) if tested else None
    if proof:
        proof["current"] = bool(proof.get("commit") and proof["commit"] == git.get("head") and not git["changes"])
    plan = project.get("approved_plan")
    note = current_note(project)
    latest = next((r for r in records if r.get("started_at")), None)
    blocked = latest and latest["status"] in {"failed", "interrupted"}
    advice = "Kontrollera det senaste steget." if blocked else None
    if not advice and note:
        advice = note["text"]
    if not advice and plan:
        advice = "Granska den godkända planen innan nästa steg."
    return {"id": project_id, "name": safe_text(project["name"]), "git": git, "checked": timestamp(),
            "purpose": safe_text(plan["content"]["description"])[:300] if plan else None,
            "status": safe_text(project["status"] or "")[:250], "updated": project["updated_at"],
            "decision": last_entry(project, "decision"), "progress": last_entry(project, "progress"),
            "plan": ({"version": plan["version"], "approved": plan["approved_at"]} if plan else None),
            # Shown before the one-time approval of ordinary development; None when a plan exists.
            "mandate": None if project["plan"] else DEVELOPMENT_PLAN,
            "workspace": bool(git.get("head")) or (tasks.projects_dir / project_id / ".git").exists(),
            "note": note, "next": advice, "receipt": proof, "research": research_note(project),
            "latest": ({"state": latest["status"], "agent": latest.get("agent", "codex"),
                        "at": latest.get("finished_at") or latest["started_at"]} if latest else None),
            "flows": [workflow_view(flow, by_id) for flow in flows[:5]]}


def study(tasks, calendar, minutes, now=None):
    if type(minutes) is not int or not 1 <= minutes <= 480:
        raise ValueError("Minutes out of range")
    now = now or now_local()
    events = calendar.between(now, now + timedelta(days=7), limit=100)
    next_event = next((e for e in events if e["kind"] == "händelse" and e["has_time"]), None)
    if next_event:
        gap = (from_utc_text(next_event["due_at"]) - now).total_seconds() // 60
        minutes = min(minutes, max(0, int(gap) - 5))
    deadlines = [e for e in events if e["kind"] == "deadline"]
    options = []
    for project in tasks.manager.list_projects():
        note = current_note(project)
        if not note or note["minutes"] > minutes or now - from_utc_text(note["at"]) > timedelta(days=14):
            continue
        if any(t["status"] in ("starting", "running", "interrupted") for t in tasks.list_tasks(project["id"])):
            continue
        rank = next((i for i, e in enumerate(deadlines) if e["project"] == project["id"]), len(deadlines))
        options.append((rank, -note["minutes"], project["name"], note["text"]))
    if options:
        _, length, name, text = min(options)
        return f"{minutes} minuter tillgängliga. {safe_text(name)} · {text} ({-length} min)."
    if deadlines and minutes >= 5:
        return f"{minutes} minuter. Välj ett delmål inför {deadlines[0]['title']}. Tidsuppskattning saknas."
    return f"{minutes} minuter. Ingen sparad deluppgift ryms säkert."
