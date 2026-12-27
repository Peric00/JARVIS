"""Build bounded Live notices from existing Codex worker records."""

import asyncio
import re

from jarvis.codex_tasks import safe_text
from jarvis.notice_text import agent_notice
from jarvis.notifications import Notifications

POLL_SECONDS = 2
FINISHED = {"completed", "failed", "interrupted", "closed", "stopped"}


def notice_for(task):
    state = task["status"]
    if state in {"starting", "running"}:
        if task.get("attention"):
            return "attention", "Codex kräver uppmärksamhet. En aktuell pulssignal saknas. Utfallet är okänt."
        return None
    if state not in FINISHED:
        return None
    if task.get("worker_lost"):
        return state, task["error"]
    report = task.get("result") or {}
    tests = report.get("tests_status")
    if (report.get("verification") or {}).get("status") in {"passed", "failed"}:
        from jarvis.notice_text import tests_sentence
        return state, tests_sentence(report)
    if (state == "completed" and report.get("outcome") == "completed"
            and tests == "passed" and isinstance(report.get("tests"), list) and report["tests"]):
        summary = " ".join(safe_text(report.get("summary") or "").split())
        if re.search(r"AIza[\w-]{30,}|-----BEGIN [^-]*PRIVATE KEY-----", summary):
            summary = ""
        text = "Codex rapporterar att arbetet slutfördes och att testerna passerade. JARVIS har inte kört om testerna."
        return state, text + (f" Kort rapport: {summary[:500]}" if summary else "")
    if state == "completed":
        return state, "Codex avslutades, men sparat underlag räcker inte för att bekräfta arbete eller tester."
    if state == "failed":
        evidence = {"failed": " Codex rapporterar misslyckade tester.",
                    "not_run": " Codex rapporterar att tester inte kördes."}
        return state, "Codex-uppdraget är markerat som misslyckat. Kontrollera den lokala rapporten." + evidence.get(tests, "")
    if state == "interrupted":
        return state, "Codex-uppdraget avbröts. Kontrollera arbetet och att processerna har stoppats."
    if state == "stopped":
        return state, "Codex-uppdraget stoppades på din begäran. Arbetsmappen är lämnad som den var."
    return state, "Codex-uppdraget stängdes manuellt efter processkontroll."


def collect_codex_notifications(tasks):
    inbox = Notifications(tasks.manager.data_dir)
    for project in tasks.manager.list_projects():
        project_id = project["id"]
        for task in tasks.list_tasks(project_id):
            if task.get("workflow"):
                continue  # Workflow steps are reported once, by the workflow's own notice.
            state = task["status"]
            if state == "closed" and task.get("worker_lost"):
                continue  # The user closed it. The dead process has already had its one notice.
            if state in FINISHED or state == "prepared":
                lost = agent_notice(project["name"], "attention", task["error"]) if task.get("worker_lost") else None
                inbox.record("codex", project_id, task["id"], state,
                             task.get("finished_at") or task.get("created_at"), result=lost)
    return inbox


async def watch_codex(tasks, project, identity, deliver):
    last_notice = None
    while True:
        task = await asyncio.to_thread(tasks.status, project, identity)
        notice = notice_for(task)
        if notice and notice != last_notice:
            state, text = notice
            last_notice = notice
            # Shield the SQLite reservation so cancellation still knows whether to release it.
            claim = asyncio.create_task(asyncio.to_thread(tasks.claim_live_notice, project, identity, state))
            reserved = False
            delivered = False
            try:
                reserved = await asyncio.shield(claim)
                if reserved:
                    await deliver(state, text)
                    delivered = True
            except asyncio.CancelledError:
                reserved = await claim
                raise
            finally:
                if reserved and not delivered:
                    await asyncio.to_thread(tasks.release_live_notice, project, identity, state)
        if task["status"] in FINISHED:
            return
        await asyncio.sleep(POLL_SECONDS)
