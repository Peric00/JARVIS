"""Run coding agents as a separate Unix user on the server.

On the server JARVIS runs as the user ``jarvis``. That user can read the private keys
(through systemd credentials) and the personal databases. Codex and Claude Code must
never be able to read them, so they run as a second user, for example ``jarvis-agent``.

The switch uses sudo with a narrow rule: ``jarvis`` may run exactly two helper scripts
as the agent user, without a password and with a clean environment:

- the runner, which starts one command (codex, claude, git or mkdir) as the agent user,
- the stopper, which stops every process in one process group that the agent user owns.

Git commands inside project folders also run as the agent user. A repository written by
an agent can contain Git settings that run programs (for example core.fsmonitor), and
those must never run as ``jarvis``.

Without JARVIS_AGENT_USER (Windows and local development) commands run unchanged.
"""

import os
from pathlib import Path
import shutil
import subprocess

DEFAULT_RUNNER = "/srv/jarvis/bin/jarvis-agent-run"
AGENT_TOOLS = {"codex", "claude", "git", "mkdir", "npm", "jarvis-agent-check"}  # Same list as ops/server/jarvis-agent-run.
DEFAULT_STOPPER = "/srv/jarvis/bin/jarvis-agent-stop"


def on_windows():
    return os.name == "nt"


def agent_user():
    """The configured agent user, or an empty string when agents run as the current user."""
    if on_windows():
        return ""
    return os.environ.get("JARVIS_AGENT_USER", "").strip()


def _sudo(helper, arguments):
    return ["sudo", "-n", "-u", agent_user(), "--", helper, *arguments]


def as_agent(command):
    """Return the command line that runs ``command`` as the agent user."""
    command = [str(part) for part in command]
    if not agent_user():
        return command
    # The runner only accepts the bare tool names above and finds them on the
    # agent user's own PATH. JARVIS finds tools with shutil.which, which gives absolute paths.
    if command and Path(command[0]).name in AGENT_TOOLS:
        command[0] = Path(command[0]).name
    runner = os.environ.get("JARVIS_AGENT_RUNNER", DEFAULT_RUNNER)
    return _sudo(runner, command)


def find_tool(name):
    """Where an agent tool is. On the server the agent user's own installation is used: the runner finds
    the bare name on that user's PATH, and JARVIS' own user may not even have the tool."""
    if agent_user():
        return name
    found = shutil.which(name)
    if not found or Path(found).suffix.lower() in {".cmd", ".bat", ".ps1"}:
        return None
    return str(Path(found).resolve())


def stop_agent_group(group_id):
    """Ask the stopper to end the agent user's processes in one process group.

    Returns True when the stopper confirms that no process is left in the group.
    """
    if not agent_user():
        return False
    stopper = os.environ.get("JARVIS_AGENT_STOPPER", DEFAULT_STOPPER)
    try:
        result = subprocess.run(_sudo(stopper, [str(int(group_id))]), capture_output=True,
                                text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return result.returncode == 0


def make_project_folder(target):
    """Create a new project folder. On the server the agent user owns it."""
    target = Path(target)
    if not agent_user():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.mkdir(exist_ok=False)
        return
    # mkdir without -p fails if the folder already exists, like mkdir(exist_ok=False).
    result = subprocess.run(as_agent(["mkdir", str(target)]), capture_output=True, text=True,
                            timeout=15, check=False)
    if result.returncode != 0:
        raise ValueError("The new project folder could not be created by the agent user")


def shared_file(name, text, fallback_folder):
    """Write a non-secret file that the agent user must be able to read.

    JARVIS' own data folder is closed to the agent user. On the server the file goes to
    JARVIS_AGENT_SHARE_DIR instead, readable by everyone. Locally it stays in fallback_folder.
    """
    share = os.environ.get("JARVIS_AGENT_SHARE_DIR", "").strip() if agent_user() else ""
    folder = Path(share) if share else Path(fallback_folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    if share:
        path.chmod(0o644)
    return path
