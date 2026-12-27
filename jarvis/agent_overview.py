"""The agent control centre: what Codex, Claude Code and Hermes really do, read from existing records.

Codex and Claude Code work is read from the task and workflow registers in each project's memory
database (the same records that start, stop and approve the work). Hermes has no task register in
JARVIS: Hermes keeps its own memory. JARVIS only knows the Hermes runs that pass through its own
proxy, so those are kept in memory here, and the overview says so.

Nothing is invented. A status that cannot be read is shown as unknown, never as idle. Prompts,
raw tool events, terminal output and keys are never included; texts pass through safe_text.
"""

import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from jarvis.agent_results import _task_result, correction_view
from jarvis.agent_workflow import STEP_NAMES, AgentWorkflows
from jarvis.check_outcome import check_outcome
from jarvis.codex_tasks import safe_text

AGENTS = {
    "codex": {"namn": "Codex", "roll": "Skriver och ändrar kod i godkända projektmappar."},
    "claude": {"namn": "Claude Code", "roll": "Granskar och felsöker kod, skrivskyddat."},
    "hermes": {"namn": "Hermes", "roll": "Research, planering och samtalets längre uppgifter."},
}
KIND_STATUS = {
    "implement": ("arbetar", "Kodar"), "fix": ("arbetar", "Åtgärdar"), "change": ("arbetar", "Ändrar"),
    "test": ("arbetar", "Testar"),
    "review": ("granskar", "Granskar"), "diagnose": ("granskar", "Felsöker"),
}
TASK_STATES = {
    "prepared": "Väntar på godkännande", "starting": "Startar", "running": "Pågår",
    "completed": "Klart", "failed": "Misslyckades", "stopped": "Stoppat",
    "interrupted": "Avbrutet, kräver kontroll", "expired": "Inaktuellt", "closed": "Stängt efter kontroll",
    "cancelled": "Avvisat",
}
# How a finished task is told on the agent's card.
OUTCOMES = {"completed": "Klar", "failed": "Misslyckades", "interrupted": "Avbröts", "stopped": "Stoppades",
            "closed": "Stängdes", "expired": "Inaktuellt", "cancelled": "Avvisat"}
JUST_ENDED = timedelta(minutes=10)  # An outcome is the card's own state this long. After that it is only a line.
NO_HEARTBEAT = timedelta(seconds=120)
CHECK_EVERY = 600  # Seconds between availability checks of the Codex and Claude Code programs.
HISTORY_LIMIT = 100
CHECK_FOR = timedelta(hours=24)


def now_utc():
    return datetime.now(timezone.utc)


def parse_time(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def short(text, limit=300):
    return safe_text(str(text or "")).strip()[:limit]


class Availability:
    """Whether the Codex and Claude Code programs can run, checked at most every ten minutes.

    The checks run in a background thread and never start a model session. Until the first check
    has finished, the answer is None ("not known yet"), so an agent is never shown idle by guess.
    """

    def __init__(self, checks):
        self.checks = checks  # {"codex": check_codex, "claude": check_claude}
        self.results = {}
        self.checked_at = 0.0
        self.running = False
        self.lock = threading.Lock()

    def get(self, agent):
        with self.lock:
            due = not self.running and time.monotonic() - self.checked_at > CHECK_EVERY
            if due:
                self.running = True
        if due:
            threading.Thread(target=self._check_all, daemon=True).start()
        return self.results.get(agent)

    def _check_all(self):
        results = {}
        for agent, check in self.checks.items():
            try:
                check()
                results[agent] = True
            except Exception:  # Any problem means the agent cannot start work right now.
                results[agent] = False
        with self.lock:
            self.results = results
            self.checked_at = time.monotonic()
            self.running = False


class HermesActivity:
    """Hermes runs that JARVIS itself started (text questions and approved voice tasks).

    Kept in memory only: the latest runs since the server started, with a short description the
    user wrote or approved. Hermes' own history stays in Hermes.
    """

    def __init__(self, limit=20):
        self.active = {}
        self.finished = deque(maxlen=limit)
        self.lock = threading.Lock()

    def started(self, key, source, text):
        with self.lock:
            self.active[key] = {"källa": source, "beskrivning": short(text, 200), "startad": now_utc().isoformat()}

    def finished_run(self, key, outcome):
        with self.lock:
            run = self.active.pop(key, None)
            if run:
                self.finished.appendleft({**run, "avslutad": now_utc().isoformat(), "utfall": outcome})

    def snapshot(self):
        with self.lock:
            return list(self.active.values()), list(self.finished)


def _projects(tasks):
    return tasks.manager.list_projects()


def _description(tasks, project_id, task, flow):
    if flow and flow.get("description"):
        return short(flow["description"], 400)
    try:
        plan = tasks.manager.get_plan(project_id, task.get("plan_version"))
        return short(plan["content"].get("description"), 400) if plan else ""
    except (ValueError, KeyError, TypeError):
        return ""


def _outcome(task, flow, now):
    """One word for how the task ended. A workflow that asks for the user's check is only told on its last step."""
    word = OUTCOMES.get(task["status"])
    if task["status"] == "completed" and flow and flow["tasks"][-1] == task["id"]:
        if flow["status"] == "attention" and not flow.get("dismissed_at"):
            return "Behöver dig"
        if flow["status"] == "completed_with_findings":
            return "Klar med anmärkningar"
    return "Behöver dig" if _needs_check(task, flow, now) else word


def _told(task, project):
    """What a finished task led to. A test run has JARVIS' own sentence, the same as in the call and the notice."""
    if task.get("kind") == "test" and task["status"] in {"completed", "failed"}:
        return short(check_outcome(project["name"], task), 420)
    return short((task.get("result") or {}).get("summary"), 240)


def _just_ended(moment, now):
    ended = parse_time(moment)
    return ended is not None and now - ended < JUST_ENDED


def _summary(task, project, flow, now):
    """One task as shown in lists: no prompt, no raw output."""
    agent = task.get("agent", "codex")
    kind = task.get("kind", "implement")
    state, verb = KIND_STATUS.get(kind, ("arbetar", "Arbetar"))
    item = {
        "id": task["id"], "agent": agent, "agentnamn": AGENTS.get(agent, {}).get("namn", agent),
        "projekt": project["id"], "projektnamn": project["name"], "status": task["status"],
        "statustext": TASK_STATES.get(task["status"], task["status"]), "arbete": verb,
        "skapad": task.get("created_at"), "startad": task.get("started_at"),
        "senaste_puls": task.get("heartbeat_at"), "avslutad": task.get("finished_at"),
        "stoppas": bool(task.get("stop_requested_at")), "flöde": flow["id"] if flow else None,
        "sammanfattning": _told(task, project),
        "beskrivning": short((flow or {}).get("description"), 200), "utfall": _outcome(task, flow, now),
        # Several agents in one workflow: only then the page shows their steps together.
        "samarbete": bool(flow) and len({step.split(":")[0] for step in flow["steps"]}) > 1,
    }
    if flow and task["id"] in flow.get("tasks", []):
        item["position"] = f"Steg {flow['tasks'].index(task['id']) + 1} av högst {len(flow['steps'])}"
    if task["status"] in {"starting", "running"}:
        item["agentstatus"] = state
        last = parse_time(task.get("heartbeat_at") or task.get("started_at"))
        item["puls_saknas"] = last is None or now - last > NO_HEARTBEAT
    return item


def _records(tasks, now):
    """All Codex and Claude Code tasks and workflows, newest first, with stale preparations expired."""
    records = []
    for project in _projects(tasks):
        project_id = project["id"]
        workflows = AgentWorkflows(tasks)
        tasks.expire_stale(project_id, now)
        workflows.expire_stale(project_id, now)
        flows = workflows.list(project_id)
        by_task = {task_id: flow for flow in flows for task_id in flow.get("tasks", [])}
        for task in tasks.list_tasks(project_id):
            records.append((project, task, by_task.get(task["id"])))
        for flow in flows:
            if flow["status"] == "prepared":
                records.append((project, None, flow))
    records.sort(key=lambda record: (record[1] or record[2]).get("created_at") or "", reverse=True)
    return records


def _needs_check(task, flow, now):
    """Only the agent's latest task can ask for a check, for a day, and not once you dismissed it.
    Older failures stay in the history and never come back on the home view."""
    if task["status"] != "interrupted" or (flow and flow.get("dismissed_at")):
        return False
    moment = parse_time(task.get("finished_at") or task.get("heartbeat_at") or task.get("started_at")
                        or task.get("created_at"))
    return moment is not None and now - moment < CHECK_FOR


def _agent_card(agent, records, available, now):
    card = {"id": agent, **AGENTS[agent], "status": "okänd", "statustext": "Status okänd",
            "uppdrag": None, "senaste": None, "godkännanden": 0}
    mine = [(project, task, flow) for project, task, flow in records
            if task and task.get("agent", "codex") == agent]
    waiting = sum(1 for project, task, flow in records
                  if (task is None and flow["steps"] and flow["steps"][0].startswith(agent + ":"))
                  or (task and task.get("agent", "codex") == agent and task["status"] == "prepared" and not flow))
    card["godkännanden"] = waiting
    running = next(((project, task, flow) for project, task, flow in mine
                    if task["status"] in {"starting", "running"}), None)
    if running:
        item = _summary(running[1], running[0], running[2], now)
        card["uppdrag"] = item
        if item["puls_saknas"]:
            card.update(status="kontroll", statustext="Ingen aktuell puls, kontrollera")
        elif item["stoppas"]:
            card.update(status="arbetar", statustext="Stoppas")
        else:
            label = "Granskar" if item["agentstatus"] == "granskar" else "Arbetar"
            card.update(status=item["agentstatus"], statustext=label)
    elif mine and _needs_check(mine[0][1], mine[0][2], now):
        card.update(status="kontroll", statustext="Kräver kontroll")
    elif waiting:
        card.update(status="väntar", statustext="Väntar på godkännande")
    elif available is True:
        card.update(status="ledig", statustext="Ledig")
    elif available is False:
        card.update(status="otillgänglig", statustext="Otillgänglig")
    else:
        card.update(status="okänd", statustext="Kontrolleras")
    finished = next(((project, task, flow) for project, task, flow in mine
                     if task["status"] not in {"prepared", "starting", "running", "expired", "cancelled"}), None)
    if finished:
        card["senaste"] = _summary(finished[1], finished[0], finished[2], now)
        card["nytt"] = _just_ended(finished[1].get("finished_at"), now)
    return card


def _hermes_card(hermes, reachable, waiting_review, now):
    active, finished = hermes.snapshot()
    card = {"id": "hermes", **AGENTS["hermes"], "uppdrag": None, "senaste": None, "godkännanden": 0,
            "historik_källa": "Bara körningar som JARVIS själv startat sedan servern startade."}
    if waiting_review:
        card.update(status="väntar", statustext="Väntar på godkännande", godkännanden=waiting_review)
    elif active:
        run = active[-1]
        # Hermes does research and planning for JARVIS; while a run is active that is what it does.
        card.update(status="research", statustext="Research",
                    uppdrag={"källa": run["källa"], "beskrivning": run["beskrivning"], "startad": run["startad"]})
    elif reachable is True:
        card.update(status="ledig", statustext="Ledig")
    elif reachable is False:
        card.update(status="otillgänglig", statustext="Otillgänglig")
    else:
        card.update(status="okänd", statustext="Status okänd")
    if finished:
        card["senaste"] = finished[0]
        card["nytt"] = _just_ended(finished[0].get("avslutad"), now)
    return card


def overview(tasks, hermes, availability, hermes_reachable, hermes_waiting=0, now=None):
    now = now or now_utc()
    records = _records(tasks, now)
    agents = [_agent_card("codex", records, availability.get("codex"), now),
              _agent_card("claude", records, availability.get("claude"), now),
              _hermes_card(hermes, hermes_reachable, hermes_waiting, now)]
    working = sum(1 for card in agents if card["status"] in {"arbetar", "granskar", "research"})
    return {"uppdaterad": now.isoformat(), "arbetar": working, "agenter": agents}


def history(tasks, hermes, agent=None, project=None, status=None, now=None):
    now = now or now_utc()
    items = [_summary(task, proj, flow, now) for proj, task, flow in _records(tasks, now) if task]
    if agent in {"codex", "claude"}:
        items = [item for item in items if item["agent"] == agent]
    if project:
        items = [item for item in items if item["projekt"] == project]
    if status:
        groups = {"pågår": {"starting", "running"}, "klart": {"completed"},
                  "misslyckat": {"failed", "interrupted"}, "stoppat": {"stopped"},
                  "väntar": {"prepared"}, "inaktuellt": {"expired"}}
        items = [item for item in items if item["status"] in groups.get(status, {status})]
    active, finished = hermes.snapshot()
    hermes_runs = [] if agent in {"codex", "claude"} or project else [
        {"agent": "hermes", "agentnamn": "Hermes", **run, "status": "running"} for run in active
    ] + [{"agent": "hermes", "agentnamn": "Hermes", **run, "status": run["utfall"]} for run in finished]
    projects = [{"id": proj["id"], "namn": proj["name"]} for proj in _projects(tasks)]
    return {"uppdrag": items[:HISTORY_LIMIT], "hermes": hermes_runs, "projekt": projects}


def task_detail(tasks, task_id, now=None):
    """Everything the interface may show about one Codex or Claude Code task."""
    now = now or now_utc()
    project_id = tasks.find_task(task_id)
    project = tasks.manager.get_project(project_id)
    task = tasks.get(project_id, task_id)
    workflows = AgentWorkflows(tasks)
    flow = next((item for item in workflows.list(project_id) if task_id in item.get("tasks", [])), None)
    item = _summary(task, {"id": project_id, "name": project.get("name", project_id)}, flow, now)
    item["beskrivning"] = _description(tasks, project_id, task, flow)
    item["planversion"] = task.get("plan_version")
    item["mapp"] = task.get("target")
    item["fel"] = short(task.get("error"), 400) or None
    events = [("Förberett", task.get("created_at")), ("Godkänt och startat", task.get("started_at")),
              ("Stopp begärt", task.get("stop_requested_at")), ("Senaste puls", task.get("heartbeat_at")),
              ("Rättningsrunda startad", (task.get("correction") or {}).get("started")),
              ("Avslutat", task.get("finished_at")), ("Stängt efter kontroll", task.get("closed_at"))]
    item["rättning"] = correction_view(task)
    # Closing asks the server to prove that every process is gone before the project is released.
    item["kan_stängas"] = task["status"] == "interrupted"
    item["händelser"] = [{"vad": what, "när": when} for what, when in events if when]
    if flow:
        steps = []
        for number, step in enumerate(flow["steps"]):
            step_task = None
            if number < len(flow["tasks"]):
                try:
                    step_task = tasks.get(project_id, flow["tasks"][number])
                except ValueError:
                    step_task = None
            steps.append({"steg": STEP_NAMES.get(step, step),
                          "status": TASK_STATES.get(step_task["status"], step_task["status"]) if step_task else "Inte startat"})
        item["flödessteg"] = steps
        item["flödesstatus"] = flow["status"]
        # A finished workflow that needs your check can be dismissed (the existing dismiss route).
        item["kan_avfärdas"] = ((flow["status"] == "attention" or task["status"] == "interrupted")
                                and flow["status"] not in {"prepared", "running"} and not flow.get("dismissed_at"))
        item["flödessammanfattning"] = short(flow.get("summary"), 600) or None
    blockers = []
    if item.get("puls_saknas"):
        blockers.append("Ingen puls på över två minuter. Processen behöver kontrolleras.")
    if task["status"] == "interrupted" and not task.get("worker_lost"):  # A lost worker has its own explanation.
        blockers.append("Körningen avbröts och processerna behöver kontrolleras.")
    if item["fel"]:
        blockers.append(item["fel"])
    item["blockerare"] = blockers
    result = task.get("result")
    if result:
        item["resultat"] = _task_result(task)
        findings = result.get("findings") or []
        item["resultat"]["anmärkningar"] = [
            {"allvar": finding.get("severity"), "fil": short(finding.get("file"), 200), "rad": finding.get("line"),
             "problem": short(finding.get("problem"), 500), "förslag": short(finding.get("suggestion"), 500)}
            for finding in findings[:10]]
        item["resultat"]["utfall"] = result.get("outcome")
    return item
