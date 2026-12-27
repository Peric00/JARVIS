"""Checks of a coding agent's work before JARVIS commits it, always outside the agent's workspace.

A project can have a private, plan-bound acceptance profile (verification.json). Without one JARVIS uses its
own basic check: only ordinary project files changed, no deletions, no secrets, no agent settings, firmware or
deployment files, and valid Python and JSON syntax. The basic check is not a functional test and is never
described as one; the agent's own test report and an independent review say the rest.

A profile with scope "project" is for ongoing development: the basic check plus the project's own type checks,
tests and builds. JARVIS runs them on the exact Git version in a sandbox without network, logins or keys
(ops/server/jarvis-agent-check, in the service jarvis-check@). Only the private profile decides which commands run, never the agent.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from .agent_process import group_options, stop_tree
from .agent_user import agent_user, as_agent
from .check_outcome import failed_tests
from .codex_tasks import git_output, safe_text, set_aside_on, subscription_env
from .project_manager import timestamp

EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
COMMAND = ["-I", "-S", "contract_tests.py"]


BASIC_DIGEST = hashlib.sha256(b"jarvis-basic-check-1").hexdigest()
MAX_BASIC_FILES = 200
PROJECT_SCOPE = "projekttest"
NO_CHANGES = "Agenten ändrade inga filer."
SANDBOX_UNAVAILABLE = 69  # jarvis-agent-check: the sandbox did not start, so the code has not been judged.
CHECK_POLLS = 66  # Five seconds each; the sandbox helper itself stops a check after five minutes.
BASIC_MEDIA = re.compile(r"(?i)\.(png|jpe?g|webp|gif|ico|woff2?)$")
# Files that decide what runs, who may do it, or what is deployed. They always need the user's own review.
BASIC_PROTECTED = re.compile(
    r"(?i)(^|/)(\.git|\.github|\.claude|\.codex|\.vscode|node_modules|firmware|data|local)(/|$)"
    r"|(^|/)(\.env[^/]*|\.dev\.vars|\.mcp\.json|\.npmrc|\.gitmodules|\.gitattributes|wrangler\.[a-z]+)$"
    r"|\.(pem|key|pfx|p12|db|sqlite3?)$")
SECRET_VALUE = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:sk-|nvapi-|ghp_|github_pat_)[A-Za-z0-9_-]{12,}|AIza[\w-]{30,}"
    r"|(?:password|passwd|secret|token|api[_-]?key)[\"']?\s*[:=]\s*[\"'][^\"'\s${}]{12,}[\"']")


TEST_FILE = re.compile(r"(?i)(^|/)(tests?|specs?|__tests__|__snapshots__|e2e)/|[._-](test|spec)s?\.\w+$"
                       r"|(^|/)test_[^/]*\.py$")


def is_basic(digest):
    return digest == BASIC_DIGEST


def profile(manager, task):
    path = manager._path(task["project_id"]).with_name("verification.json")
    if not path.is_file():
        return {"basic": True, "digest": BASIC_DIGEST}
    if path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError("Invalid verification profile")
    raw = path.read_bytes()
    config = json.loads(raw)
    if config.get("scope") == "project":
        return project_profile(config, task, raw)
    paths = config["files"]
    checks = config["checks"]
    if (config["version"] != task["plan_version"] or config["target"] != task["target"]
            or not isinstance(paths, list) or not 1 <= len(paths) <= 64
            or not isinstance(checks, list) or not 1 <= len(checks) <= 100):
        raise ValueError("Verification scope mismatch")
    for name in paths:
        if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*", name) or ".." in name
                or "/." in name or name.endswith("/") or "//" in name
                or re.search(r"(?i)(^|/)(tests?|specs?|node_modules|data|local)(/|$)|\.(pem|key|db|env|sqlite3|pfx)$", name)):
            raise ValueError("Path outside acceptance scope")
    if {case["path"] for case in checks} != set(paths):
        raise ValueError("Every approved file needs a test")
    config["digest"] = hashlib.sha256(raw).hexdigest()
    return config


def project_profile(config, task, raw):
    """The project's own checks. Each covers one folder: {"name", "path": "web/", "run": ["npm", ...]}."""
    checks = config["checks"]
    if (config["version"] != task["plan_version"] or config["target"] != task["target"]
            or not isinstance(checks, list) or not 1 <= len(checks) <= 12):
        raise ValueError("Verification scope mismatch")
    for check in checks:
        if (set(check) != {"name", "path", "run"} or not check["name"].strip()
                or not re.fullmatch(r"([a-zA-Z0-9_][a-zA-Z0-9_.-]*/)*", check["path"])
                or check["run"][0] not in {"npm", "node"} or not all(isinstance(part, str) for part in check["run"])):
            raise ValueError("Invalid project check")
    return {"project": True, "checks": checks, "digest": hashlib.sha256(raw).hexdigest()}


def agent_note(config):
    """What the coding agent needs to know about the project's checks, or an empty text."""
    if not config or not config.get("project"):
        return ""
    names = "\n".join(f"- {check['name']}: {' '.join(check['run'])}" for check in config["checks"])
    return ("\n\nJARVIS runs these project checks itself on your result, before the local commit:\n" + names
            + "\nRun those that work in your sandbox. Tests that need a local port cannot run there: that is expected, "
              "so report them as not run and never as blocked, and do not work around the sandbox. If one of the "
              "checks fails, you get its output once and correct your change.\n")


def runs_project_tests(manager, task):
    return bool(profile(manager, task).get("project"))


def unchanged(target, tree):
    return (git_output(target, "write-tree") == tree
            and not git_output(target, "diff", "--no-ext-diff", "--name-only")
            and not git_output(target, "ls-files", "--others", "--exclude-standard"))


def nothing_changed(target, task):
    """True when the project is exactly the version the task started from."""
    return (bool(task["baseline_commit"]) and git_output(target, "rev-parse", "HEAD") == task["baseline_commit"]
            and not git_output(target, "status", "--porcelain"))


def changed_tests(target, task):
    """Tests from before the task that the agent has edited or removed. New tests are welcome."""
    names = git_output(target, "diff", "--no-renames", "--diff-filter=MDT", "--name-only", "-z",
                       task["baseline_commit"] or EMPTY, "--").split("\0")
    return [name for name in names if TEST_FILE.search(name)]


def refuse_unproven(target, task, config):
    """An agent that changed nothing has only claimed that the code is right already.

    The claim counts only when real checks can be run on the unchanged version. Changes that JARVIS set
    aside after an earlier attempt on the same version are not in the code, so the work is then not done."""
    if config.get("basic"):
        raise ValueError(NO_CHANGES + " Projektet saknar egna kontroller, så JARVIS kan inte bekräfta att koden "
                                      "redan är rätt.")
    if set_aside_on(target, task["baseline_commit"]):
        raise ValueError(NO_CHANGES + " Ett tidigare försöks osparade ändringar är undanlagda i Git (git stash) "
                                      "och ingår inte i koden.")


def snapshot(target, task, config):
    paths = config["files"]
    base = task["baseline_commit"] or EMPTY
    changed = git_output(target, "diff", "--no-renames", "--name-only", base, "--").splitlines()
    new = git_output(target, "ls-files", "--others", "--exclude-standard").splitlines()
    if not set(changed + new).issubset(paths):
        raise ValueError("Unexpected files outside acceptance scope")
    if changed or new:
        git_output(target, "add", "--", *paths)
    tree = git_output(target, "write-tree")
    staged = git_output(target, "diff", "--no-renames", "--name-only", base, tree).splitlines()
    if not set(staged).issubset(paths):
        raise ValueError("Unapproved staged paths")
    if not unchanged(target, tree):
        raise ValueError("Workspace changed")
    files = {}
    for name in paths:
        entry = git_output(target, "ls-tree", tree, "--", name)
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            raise ValueError("Only ordinary files can be tested")
        blob = entry.split()[2]
        if int(git_output(target, "cat-file", "-s", blob)) > 262144:
            raise ValueError("File too large for acceptance tests")
        result = subprocess.run(as_agent(["git", "-C", str(target), "cat-file", "blob", blob]),
                                capture_output=True, timeout=10, check=True)
        text = result.stdout.decode("utf8")
        if safe_text(text) != text or re.search(r"(?i)private key|(?:password|token|secret|api_key)\s*[:=]", text):
            raise ValueError("Manual review required")
        files[name] = text
    return tree, files


def new_secrets(target, base, name, text):
    """Values that look like secrets and that this change adds. Test placeholders already in Git are not new."""
    found = {match[0] for match in SECRET_VALUE.finditer(text)}
    if found and git_output(target, "ls-tree", base, "--", f":(literal){name}"):
        before = git_output(target, "show", f"{base}:{name}")
        found = {value for value in found if value not in before}
    return found


def basic_snapshot(target, task):
    """Stage the agent's changes and return (tree, files, checks) for the basic check."""
    base = task["baseline_commit"] or EMPTY
    names = set(git_output(target, "diff", "--no-renames", "--name-only", "-z", base, "--").split("\0"))
    names |= set(git_output(target, "ls-files", "--others", "--exclude-standard", "-z").split("\0"))
    names.discard("")
    if not names and not nothing_changed(target, task):
        raise ValueError(NO_CHANGES)
    if len(names) > MAX_BASIC_FILES:
        raise ValueError(f"Ändringen rör {len(names)} filer och behöver granskas manuellt.")
    protected = sorted(name for name in names if BASIC_PROTECTED.search(name))
    if protected:
        raise ValueError("Ändringen rör skyddade filer och behöver granskas manuellt: "
                         + safe_text(", ".join(protected[:3])))
    git_output(target, "add", "--all", "--", ".")
    tree = git_output(target, "write-tree")
    if not unchanged(target, tree):
        raise ValueError("Arbetskopian ändrades under kontrollen.")
    files, checks = {}, []
    for name in sorted(names):
        entry = git_output(target, "ls-tree", tree, "--", f":(literal){name}")
        if not entry:
            raise ValueError("Ändringen tar bort filer och behöver granskas manuellt: " + safe_text(name))
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            raise ValueError("Ändringen innehåller annat än vanliga filer: " + safe_text(name))
        blob = entry.split()[2]
        size = int(git_output(target, "cat-file", "-s", blob))
        if size > 2_000_000:
            raise ValueError("En ändrad fil är för stor: " + safe_text(name))
        if BASIC_MEDIA.search(name):
            continue
        result = subprocess.run(as_agent(["git", "-C", str(target), "cat-file", "blob", blob]),
                                capture_output=True, timeout=10, check=True)
        try:
            text = result.stdout.decode("utf8")
        except UnicodeDecodeError:
            raise ValueError("En ändrad fil är inte läsbar text: " + safe_text(name)) from None
        if new_secrets(target, base, name, text):
            raise ValueError("En ändrad fil kan innehålla en hemlighet: " + safe_text(name))
        files[name] = text
        kind = "python_syntax" if name.endswith(".py") else "json_syntax" if name.endswith(".json") else "text"
        checks.append({"type": kind, "path": name})
    return tree, files, checks


def failure_excerpt(output):
    """A few failing lines from a check, without colours or anything that looks like a secret."""
    lines = [line.strip() for line in re.sub(r"\x1b\[[0-9;]*m", "", output).splitlines()]
    telling = [line for line in lines if re.search(
        r"\bFAIL\b|^not ok\b|^✖|[Ee]rror\b|Expected|Received|expected|^actual\b", line)]
    return safe_text("\n".join(dict.fromkeys(line[:240] for line in telling or lines[-6:] if line)))[:2000]


def run_project_check(target, tree, check, progress):
    """Run one check in the sandbox. Returns None when it passes, otherwise what failed."""
    if not agent_user():
        raise ValueError("Projektets tester körs bara i serverns sandlåda.")
    process = subprocess.Popen(as_agent(["jarvis-agent-check", target, tree, *check["run"]]),
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace", env=subscription_env(),
                               **group_options())
    try:
        for _ in range(CHECK_POLLS):
            progress()  # Keeps the heartbeat fresh and raises when the user has asked for a stop.
            try:
                output, _ = process.communicate(timeout=5)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            raise ValueError(f"Kontrollen tog för lång tid: {check['name']}")
    finally:
        stop_tree(process)
    if process.returncode == 0:
        return None
    # A sandbox that cannot start says nothing about the code. Codex cannot correct it and must not try.
    if process.returncode == SANDBOX_UNAVAILABLE or output.startswith("bwrap: "):
        raise ValueError("Sandlådan för projektets kontroller kunde inte starta. "
                         "Koden är inte bedömd och inget är sparat i Git.")
    failure = {"name": check["name"], "exit": process.returncode, "excerpt": failure_excerpt(output)}
    number = failed_tests(output)
    return {**failure, "tests": number} if number else failure


def run_project_checks(target, task, tree, config, receipt, progress):
    """Add the project's own checks to a passed basic check. Everything is run, also after a failure."""
    changed = git_output(target, "diff", "--no-renames", "--name-only", task["baseline_commit"] or EMPTY, tree).splitlines()
    checks = config["checks"]
    failures = [failure for check in checks if (failure := run_project_check(target, tree, check, progress))]
    failed_names = {failure["name"] for failure in failures}
    first = receipt["total"]
    receipt.update(command="; ".join(" ".join(check["run"]) for check in checks), finished=timestamp(),
                   total=first + len(checks), exit_code=1 if failures else 0,
                   checks=[check["name"] for check in checks], failures=failures,
                   failed=[first + n for n, check in enumerate(checks, 1) if check["name"] in failed_names],
                   # Documentation needs no test. Other files outside every checked folder are untested.
                   uncovered=[safe_text(name) for name in changed if not name.lower().endswith((".md", ".txt"))
                              and not any(name.startswith(check["path"]) for check in checks)][:5])
    if failures:
        receipt.update(status="failed", reason=(NO_CHANGES + " " if receipt.get("unchanged") else "") + "Projektets egna kontroller misslyckades: "
                       + ", ".join(failure["name"] for failure in failures) + ".")
    elif not unchanged(target, tree):
        receipt["status"] = "stale"


def verify(manager, task, progress=lambda: None):
    config = profile(manager, task)
    if task.get("profile_digest") != config["digest"]:
        raise ValueError("Test configuration changed after approval")
    target = task["target"]
    no_changes = nothing_changed(target, task)
    if no_changes and task.get("kind") != "test":  # A test run is finished work also when nothing had to be changed.
        refuse_unproven(target, task, config)
    if config.get("basic") or config.get("project"):
        tree, files, checks = basic_snapshot(target, task)
    else:
        tree, files = snapshot(target, task, config)
        checks = config["checks"]
    receipt = {"command": "python " + " ".join(COMMAND), "tree": tree, "started": timestamp(),
               "profile": config["digest"], "scope": "grundkontroll" if config.get("basic")
               else PROJECT_SCOPE if config.get("project") else "acceptans",
               "status": "failed"}
    if no_changes:
        receipt["unchanged"] = True
    # This process runs only our fixed data tests, with no external commands or project imports.
    runner = Path(__file__).with_name(COMMAND[-1])
    result = subprocess.run([sys.executable, *COMMAND[:-1], str(runner)], cwd=runner.parent,
                            env={k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ},
                            input=json.dumps({"files": files, "checks": checks}).encode(),
                            timeout=20, capture_output=True)
    receipt.update(exit_code=result.returncode, finished=timestamp())
    if result.returncode in (0, 1) and result.stdout:
        counts = json.loads(result.stdout)
        receipt.update(total=counts["total"], failed=counts["failed"])
        if result.returncode == 0 and not counts["failed"] and counts["total"] == len(checks):
            receipt["status"] = "passed" if unchanged(target, tree) else "stale"
    if config.get("project") and receipt["status"] == "passed":
        run_project_checks(target, task, tree, config, receipt, progress)
    return receipt
