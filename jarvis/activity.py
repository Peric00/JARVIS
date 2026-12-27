"""What JARVIS' agents are doing right now, read from the existing task registers.

Only real records are used: active coding tasks (with their id, so they can be stopped),
prepared tasks and workflows that wait for approval (out-of-date ones are marked expired first), steps that need attention and
workflows that finished recently and were not dismissed. Prompts, diffs and reports are never included.
No AI call is made.
"""

from datetime import datetime, timedelta, timezone

from jarvis.agent_workflow import AgentWorkflows

AGENT_NAMES = {"codex": "Codex", "claude": "Claude Code"}
STEP_VERBS = {
    ("codex", "implement"): "kodar", ("codex", "fix"): "åtgärdar", ("codex", "change"): "ändrar",
    ("codex", "test"): "kör testerna",
    ("claude", "review"): "granskar", ("claude", "diagnose"): "felsöker",
}
RECENT = timedelta(hours=2)
ATTENTION_FOR = timedelta(hours=24)
LIMIT = 3


def recent(text, window, now):
    try:
        return now - datetime.fromisoformat(text) <= window
    except (TypeError, ValueError):
        return False


def snapshot(tasks, now=None):
    now = now or datetime.now(timezone.utc)
    workflows = AgentWorkflows(tasks)
    active, waiting, attention, done = [], [], [], []
    for project in tasks.manager.list_projects():
        project_id, name = project["id"], project["name"]
        # Out-of-date prepared work is marked expired (kept as history), so it no longer waits.
        tasks.expire_stale(project_id, now)
        workflows.expire_stale(project_id, now)
        flows = {flow["id"]: flow for flow in workflows.list(project_id)[:20]}
        for task in tasks.list_tasks(project_id)[:20]:
            agent = task.get("agent", "codex")
            kind = task.get("kind", "implement")
            flow = flows.get(task.get("workflow"))
            entry = {"projekt": name, "agent": AGENT_NAMES.get(agent, agent),
                     "steg": STEP_VERBS.get((agent, kind), "arbetar"), "uppdrag": task["id"][:8]}
            if flow:
                entry["flöde"] = flow["id"][:8]
                entry["position"] = f"steg {flow['tasks'].index(task['id']) + 1} av högst {len(flow['steps'])}"
            if task["status"] in {"starting", "running"}:
                status = tasks.status(project_id, task["id"])
                # The full task id lets the interface ask for a stop. It is not a secret.
                entry.update(id=task["id"], sedan=task.get("started_at"), puls_saknas=bool(status.get("attention")),
                             stoppas=bool(task.get("stop_requested_at")))
                active.append(entry)
            elif task["status"] == "interrupted":
                attention.append({**entry, "orsak": "Körningen avbröts och processerna behöver kontrolleras."})
            elif task["status"] == "prepared" and not flow:
                waiting.append({"projekt": name, "vad": f"{AGENT_NAMES.get(agent, agent)}-uppdrag väntar på startgodkännande"})
        # Only the project's latest started workflow can need the user's check; earlier failures that
        # a later workflow replaced stay in the history but are no longer shown under the orb.
        closed = [flow for flow in flows.values() if flow["status"] not in {"prepared", "expired"}]
        latest = max(closed, key=lambda flow: flow.get("started_at") or flow["created_at"])["id"] if closed else None
        for flow in flows.values():
            if flow["status"] == "prepared":
                waiting.append({"projekt": name, "vad": "Agentflöde väntar på startgodkännande", "flöde": flow["id"][:8]})
            elif flow.get("dismissed_at"):
                continue  # The user dismissed it; it stays in the history.
            elif (flow["status"] == "attention" and flow["id"] == latest
                  and recent(flow.get("finished_at"), ATTENTION_FOR, now)):
                # The full id lets the interface dismiss the line. It is not a secret.
                attention.append({"projekt": name, "flöde": flow["id"][:8], "id": flow["id"],
                                  "orsak": "Agentflödet behöver din kontroll."})
            elif (flow["status"] in {"completed", "completed_with_findings", "stopped"}
                  and recent(flow.get("finished_at"), RECENT, now)):
                results = {"completed": "klart", "completed_with_findings": "klart med anmärkningar",
                           "stopped": "stoppat på din begäran"}
                done.append({"projekt": name, "flöde": flow["id"][:8], "resultat": results[flow["status"]]})
    return {"aktiva": active[:LIMIT], "väntar": waiting[:LIMIT], "kräver_kontroll": attention[:LIMIT],
            "klara": done[:LIMIT]}
