"""Detached worker for read-only Claude Code reviews and diagnoses. Started only by CodexTasks.start."""

import argparse
import os
from pathlib import Path
import subprocess

from .agent_process import StopRequested, group_options, stop_tree
from .agent_user import as_agent
from .claude_agent import billed_free_env, parse_review, review_command
from .codex_tasks import STOP_UNCONFIRMED, STOPPED_BY_USER, CodexTasks, git_output, safe_text
from .project_manager import ProjectManager, timestamp

POLL_ATTEMPTS = 180  # Ten-second heartbeats, thirty-minute limit.


def run_claude_task(tasks, project_id, task_id):
    process = None
    try:
        with tasks._start_lock():
            task = tasks.get(project_id, task_id)
            if task["status"] != "starting" or not task["approval_note"] or task.get("agent") != "claude":
                return
            tasks._check_request(task)
            tasks._update(project_id, task_id, status="running", worker_pid=os.getpid(), heartbeat_at=timestamp())
        target = Path(task["target"])
        process = subprocess.Popen(as_agent(review_command(task["claude"]["executable"])), cwd=target,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding="utf-8", errors="replace", env=billed_free_env(),
                                   **group_options())
        tasks._update(project_id, task_id, codex_pid=process.pid)
        for attempt in range(POLL_ATTEMPTS):
            try:
                output, _ = process.communicate(input=task["prompt"] if attempt == 0 else None, timeout=10)
                break
            except subprocess.TimeoutExpired:
                current = tasks._update(project_id, task_id, heartbeat_at=timestamp())
                if current.get("stop_requested_at"):
                    raise StopRequested from None
        else:
            raise TimeoutError("Claude Code exceeded the thirty-minute limit")
        # Verify read-only behavior: the repository must be exactly as before the review.
        if (git_output(target, "rev-parse", "HEAD") != task["baseline_commit"]
                or git_output(target, "status", "--porcelain")):
            tasks._update(project_id, task_id, status="failed", finished_at=timestamp(), heartbeat_at=timestamp(),
                          error="Claude Code changed the repository during a read-only task; inspect it manually")
        elif process.returncode != 0:
            tasks._update(project_id, task_id, status="failed", finished_at=timestamp(), heartbeat_at=timestamp(),
                          error=f"Claude Code exited with code {process.returncode}; no valid report")
        else:
            result = parse_review(output)
            tasks._update(project_id, task_id, status="completed", result=result,
                          finished_at=timestamp(), heartbeat_at=timestamp(), error=None)
    except StopRequested:
        stopped = stop_tree(process)
        tasks._update(project_id, task_id, status="stopped" if stopped else "interrupted",
                      finished_at=timestamp(), heartbeat_at=timestamp(),
                      error=STOPPED_BY_USER if stopped else STOP_UNCONFIRMED)
    except Exception as error:
        interrupted = process is not None and process.poll() is None
        if interrupted:
            stop_tree(process)
        tasks._update(project_id, task_id, status="interrupted" if interrupted else "failed",
                      finished_at=timestamp(), error=safe_text(str(error)), heartbeat_at=timestamp())
    from .agent_workflow import advance_after_task
    advance_after_task(tasks, project_id, task_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--task", required=True)
    args = parser.parse_args()
    run_claude_task(CodexTasks(ProjectManager(args.data_dir)), args.project, args.task)


if __name__ == "__main__":
    main()
