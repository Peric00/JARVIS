"""Start and stop agent processes (Codex, Claude Code) together with their child processes.

An agent can start its own helpers, for example test runs. Stopping only the agent would
leave them running, so the whole process tree is stopped. On Linux the agent gets its own
process group; on Windows taskkill stops the tree.
"""

import os
import signal
import subprocess

from .agent_user import agent_user, on_windows, stop_agent_group

STOP_WAIT_SECONDS = 5


class StopRequested(Exception):
    """The user asked JARVIS to stop the running agent task."""


def group_options():
    """Popen options that let stop_tree reach the agent's child processes."""
    # Windows keeps its earlier start options: taskkill /T finds the children by parent id.
    return {} if os.name == "nt" else {"start_new_session": True}


def _signal_tree(process, force):
    if on_windows():
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=15, check=False)
    elif agent_user():
        # The agent runs as another user. Only that user's stopper may signal its processes.
        # sudo leads the process group (start_new_session), so its id is the group id.
        stop_agent_group(process.pid)
    else:
        os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)


def stop_tree(process):
    """Stop the agent and its children. Returns True only when the agent has exited."""
    if process.poll() is not None:
        return True
    for force in (False, True):
        try:
            _signal_tree(process, force)
        except (OSError, subprocess.SubprocessError):
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=STOP_WAIT_SECONDS)
            break
        except subprocess.TimeoutExpired:
            continue
    return process.poll() is not None
