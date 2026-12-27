"""Find coding tasks whose background process has died, and report each one once.

A worker normally reports its own result. If the process is killed nobody does: the task would stay
"running" and the project locked, without a word. Only a process that is proven gone counts. A missing
heartbeat is not enough, because a long preview build sends none.

Nothing is restarted, and the project stays reserved until the user closes the task. That is only possible
when both the worker and the agent's own processes are proven gone.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from .agent_user import stop_agent_group
from .agent_workflow import AgentWorkflows
from .codex_tasks import WORKERS
from .project_manager import timestamp

PROC = Path("/proc")  # Linux only. On Windows nothing can be proven here, so nothing is reported.
START_LIMIT = timedelta(minutes=2)
WORKING = {"starting", "running"}
NEXT = "Uppdraget blev inte klart och inget startas om."
LOCKED = " Projektet är spärrat tills du stänger uppdraget på agentsidan."
NOT_PROVEN = "Det går inte att bekräfta att alla processer är avslutade. Projektet är fortfarande spärrat."


def process_gone(task, proc=PROC):
    """True only when the task's own process is proven gone. False also when that cannot be decided."""
    if not proc.is_dir():
        return False
    pid = task.get("worker_pid")
    if not pid:
        started = task.get("started_at")
        return bool(started) and datetime.now(timezone.utc) - datetime.fromisoformat(started) > START_LIMIT
    try:
        command = (proc / str(pid) / "cmdline").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return True
    except OSError:
        return False
    # A finished process that nobody has collected has an empty command line, and another program
    # may have been given the same number. Every worker is started with its own task id.
    return task["id"].encode() not in command.split(b"\0")


def restarted_since(started, proc=PROC):
    """True when the computer has started again after the task did."""
    try:
        lines = (proc / "stat").read_text().splitlines()
        boot = next(int(line.split()[1]) for line in lines if line.startswith("btime "))
        return datetime.fromisoformat(started).timestamp() < boot
    except (OSError, ValueError, TypeError, IndexError, StopIteration):
        return False


def cause(task, exit_code, proc=PROC):
    """Why the process ended, in plain Swedish. States only what can be seen, never a guess."""
    if not task.get("worker_pid"):
        return "Arbetsprocessen kom aldrig igång."
    if restarted_since(task.get("started_at"), proc):
        return "Servern startades om medan uppdraget pågick."
    if exit_code == -9:
        return "Arbetsprocessen dödades av systemet (signal 9). Det händer till exempel när minnet tar slut."
    if exit_code and exit_code < 0:
        return f"Arbetsprocessen stoppades utifrån (signal {-exit_code})."
    if exit_code:
        return f"Arbetsprocessen kraschade (felkod {exit_code})."
    return "Arbetsprocessen försvann utan att lämna besked. Den exakta orsaken är okänd."


def mark_lost(tasks, project_id, seen, proc=PROC):
    """Record a dead process. A worker saves its result before it exits, so the task is read again afterwards."""
    with tasks._start_lock():
        task = tasks.get(project_id, seen["id"])
        if task["status"] not in WORKING or task.get("worker_pid") != seen.get("worker_pid"):
            return False
        worker = WORKERS.pop(task["id"], None)
        reason = cause(task, worker.poll() if worker else None, proc)
        tasks._update(project_id, task["id"], status="interrupted", worker_lost=True,
                      finished_at=timestamp(), error=f"{reason} {NEXT}{LOCKED}")
        return True


def agent_gone(tasks, task, proc=PROC):
    """True only when no process is left in the agent's own process group. Leftovers are stopped first."""
    group = task.get("codex_pid")
    if not group or restarted_since(task.get("started_at"), proc):
        return True
    for project in tasks.manager.list_projects():
        if any(other["status"] in WORKING and other.get("codex_pid") == group for other in tasks.list_tasks(project["id"])):
            return False  # The number now belongs to another task. Never touch that one.
    return stop_agent_group(group)


def close_lost(tasks, project_id, task_id, proc=PROC):
    """Close an interrupted task and release the project, on the user's request in the interface.

    The working folder is left as it is. Unsaved changes are set aside in Git, never deleted, when the user
    asks for the next task (CodexTasks.set_aside_unfinished).
    """
    task = tasks.get(project_id, task_id)
    if task["status"] != "interrupted":
        raise ValueError("Bara ett avbrutet uppdrag kan stängas.")
    if not process_gone(task, proc) or not agent_gone(tasks, task, proc):
        raise ValueError(NOT_PROVEN)
    with tasks._start_lock():
        if tasks.get(project_id, task_id)["status"] != "interrupted":
            raise ValueError("Bara ett avbrutet uppdrag kan stängas.")
        tasks._update(project_id, task_id, status="closed", closed_at=timestamp(),
                      error=(task.get("error") or "").replace(LOCKED, ""))
    workflows = AgentWorkflows(tasks)
    if task.get("workflow") and workflows.get(project_id, task["workflow"])["status"] not in {"prepared", "running"}:
        workflows.dismiss(project_id, task["workflow"])
    return tasks.status(project_id, task_id)


def handover_lost(flow, by_id, proc=PROC):
    """True when a running workflow waits for its next step but the process that would start it is gone."""
    steps = [by_id[identity] for identity in flow["tasks"] if identity in by_id]
    if flow["status"] != "running" or not steps or steps[-1]["status"] in WORKING:
        return False
    started = [task for task in steps if task.get("worker_pid")]
    return bool(started) and process_gone(started[-1], proc)


def check_workers(tasks, proc=PROC):
    """Mark tasks with a dead process and close their workflows. Returns the ids of the lost tasks."""
    workflows, lost, handover = AgentWorkflows(tasks), [], False
    for project in tasks.manager.list_projects():
        found = tasks.list_tasks(project["id"])
        for task in found:
            if task["status"] not in WORKING:
                WORKERS.pop(task["id"], None)
            elif process_gone(task, proc) and mark_lost(tasks, project["id"], task, proc):
                lost.append(task["id"])
        by_id = {task["id"]: task for task in found}
        handover = handover or any(handover_lost(flow, by_id, proc) for flow in workflows.list(project["id"]))
    if lost or handover:
        workflows.reconcile()  # The same recovery as at startup: one notice per workflow, no work is replayed.
    return lost
