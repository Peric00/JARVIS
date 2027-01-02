"""Which agent a notice is about and how it went, in a few fixed Swedish words.

headline() is safe on a locked phone: it names the agent and the outcome, never the project, the request or the result.
spoken_result() is what JARVIS may say in a call: the agent, the project, the tests and one short summary without code.
"""

import re

from .agent_workflow import AgentWorkflows
from .check_outcome import check_outcome
from .notice_text import tests_sentence
from .plain_text import short_summary, split_sources
from .verification import PROJECT_SCOPE

NAMES = {"codex": "Codex", "claude": "Claude Code", "hermes": "Hermes"}
FAILED = {"failed", "interrupted"}
# How Gemini is asked to say an outcome: the result itself, not that there is something to read.
SAY_THE_RESULT = ("Börja med hur det gick, som i uppgifterna, till exempel: \"Codex är klar med NEXUS. Alla tester är "
                  "godkända.\" eller \"Alla tester i NEXUS är godkända, inget behövde ändras.\" Nämn aldrig notiser eller att något är oläst eller väntar, och börja aldrig med "
                  "\"förresten\" eller någon annan inledning. ")
# State of a finished workflow, task or Hermes run -> what it means for the user.
MEANING = {"completed": "klar", "completed_with_findings": "anmärkningar", "failed": "misslyckades",
           "interrupted": "misslyckades", "stopped": "stoppades", "closed": "stoppades", "cancelled": "stoppades"}


def _workflow_outcome(tasks, notice):
    workflow = AgentWorkflows(tasks).get(notice["project"], notice["task"])
    steps = [tasks.get(notice["project"], identity) for identity in workflow["tasks"]]
    last = steps[-1]
    if notice["state"] in {"completed", "completed_with_findings"}:
        agents = list(dict.fromkeys(step.get("agent", "codex") for step in steps))
        return agents, MEANING[notice["state"]]
    if notice["state"] == "attention" and (last["status"] in FAILED or last.get("worker_lost")):
        return [last.get("agent", "codex")], "misslyckades"
    return [last.get("agent", "codex")], MEANING.get(notice["state"], "behöver dig")


def outcome_of(tasks, notice):
    """(agent ids, meaning) for a Codex, Hermes or workflow notice. Everything unclear means that it needs the user."""
    meaning = MEANING.get(notice["state"], "behöver dig")
    try:
        if notice["source"] == "agent":
            return _workflow_outcome(tasks, notice)
        if notice["source"] == "codex":
            return [tasks.get(notice["project"], notice["task"]).get("agent", "codex")], meaning
    except (ValueError, KeyError, IndexError, OSError):
        return [], meaning
    return [notice["source"]] if notice["source"] in NAMES else [], meaning


def headline(tasks, notice, project=""):
    """For example "Claude Code är klar.". With a project: "Codex är klar med NEXUS.", only for the voice."""
    if notice["source"] == "sökning":
        return "JARVIS har letat klart."
    agents, meaning = outcome_of(tasks, notice)
    names = " och ".join(NAMES[agent] for agent in agents if agent in NAMES) or "Ett uppdrag"
    done = "är klara" if len(agents) > 1 else "är klar" if agents else "är klart"
    about = {"klar": f" med {project}", "anmärkningar": f" med {project}", "misslyckades": f" med {project}"}.get(
        meaning, f" i {project}") if project else ""
    return {"klar": f"{names} {done}{about}.", "anmärkningar": f"{names} {done}{about}, med anmärkningar."}.get(
        meaning, f"{names} {meaning}{about}.")


def spoken_tests(result):
    """One sentence about the tests. What JARVIS has run himself is a fact; the rest is the agent's own report."""
    proof = result.get("verification") or {}
    if proof.get("scope") == PROJECT_SCOPE and proof.get("checks"):
        if proof.get("status") != "passed":
            return "Alla tester godkändes inte."
        return "Testerna är godkända, men de täcker inte allt." if proof.get("uncovered") else "Alla tester är godkända."
    return {"passed": "Codex säger att testerna är godkända.", "failed": "Testerna misslyckades.",
            "not_run": "Testerna har inte körts."}.get(result.get("tests_status"), "")


def _code_result(tasks, notice):
    """What Codex reported in this task or workflow, or {} when no code was written."""
    if notice["source"] == "agent":
        workflows = AgentWorkflows(tasks)
        return workflows.latest_codex_result(workflows.get(notice["project"], notice["task"])) or {}
    if notice["source"] == "codex":
        return tasks.get(notice["project"], notice["task"]).get("result") or {}
    return {}


def _test_run(tasks, notice):
    """The task of a finished test run, or None when the notice is about something else."""
    if notice["source"] not in {"agent", "codex"} or notice["state"] in {"approval", "stopped"}:
        return None
    identity = notice["task"]
    if notice["source"] == "agent":
        identity = AgentWorkflows(tasks).get(notice["project"], identity)["tasks"][-1]
    task = tasks.get(notice["project"], identity)
    return task if task.get("kind") == "test" and task["status"] not in {"prepared", "starting", "running"} else None


def is_test_run(tasks, notice):
    """True when the outcome is JARVIS' own sentence about the tests, which is said word for word."""
    try:
        return _test_run(tasks, notice) is not None
    except (ValueError, KeyError, IndexError, OSError):
        return False


def _summary(notice, project, result):
    """What was done, without the greeting, the test report and the commit number in the saved notice."""
    text = notice.get("result") or (result.get("summary") if notice["source"] == "codex" else "") or ""
    if project and f"{project}: " in text:
        text = text.split(f"{project}: ", 1)[1]
    if result:
        text = text.replace(tests_sentence(result), "")
    return short_summary(re.sub(r"Commit \w+ bekräftad i Git\.|^(?:Codex|Hermes): ", "", text))


def spoken_result(tasks, notice):
    """The facts JARVIS may use when he tells one outcome in a call. The most important comes first."""
    project, result = "", {}
    if notice["source"] == "sökning":
        return "JARVIS har letat klart efter det användaren frågade om. " + split_sources(notice["result"] or "")[0]
    try:
        if notice["project"]:
            project = tasks.manager.get_project(notice["project"])["name"]
        tests = _test_run(tasks, notice)
        if tests:
            return check_outcome(project, tests)  # The whole answer: nobody has to be told that Codex is done.
        result = _code_result(tasks, notice)
    except (ValueError, KeyError, IndexError, OSError):
        pass  # The outcome itself can still be told.
    if notice["state"] == "approval":
        return headline(tasks, notice, project) + " Frågan visas i JARVIS."
    tests = "" if notice["state"] == "stopped" else spoken_tests(result)
    if not tests and notice["source"] == "codex" and notice["state"] == "completed":
        tests = "Det finns inga uppgifter om tester."
    summary = _summary(notice, project, result)
    facts = [headline(tasks, notice, project), tests, f"Kort om arbetet: {summary}" if summary else ""]
    return " ".join(fact for fact in facts if fact)
