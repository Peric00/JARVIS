"""How a test run went, in one or two short Swedish sentences for the voice and the notices.

The numbers and the result come from JARVIS' own run of the project's checks. In a project without own checks only
Codex can run the tests, and then the sentence says that it is Codex' word.
"""

import re

from .plain_text import short_summary

NUMBERS = ("noll", "ett", "två", "tre", "fyra", "fem", "sex", "sju", "åtta", "nio", "tio", "elva", "tolv")
# How the test runners write the number of failed tests: Vitest, Jest, Node's own, Playwright and Mocha.
FAILED_TESTS = (r"^\s*Tests\s+(\d+) failed", r"^Tests:\s+(\d+) failed", r"^(?:#|ℹ) fail (\d+)$", r"^\s+(\d+) failed$",
                r"^\s*(\d+) failing\b")


# The journal's own words for a Codex that never answered -> what the user is told.
NO_ANSWER = ((r"one-hour limit", "Codex blev inte klar inom en timme."),
             (r"Codex exited with code|Codex (?:did not return|report has)", "Codex avslutades utan ett användbart svar."))


def cause(task):
    error = task.get("error") or "Orsaken är okänd."
    return next((text for pattern, text in NO_ANSWER if re.search(pattern, error)), error)


def failed_tests(output):
    """The number of failed tests in a check's output, or None when it does not say (a type check, a build)."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", output or "")
    for pattern in FAILED_TESTS:
        match = re.search(pattern, text, re.M)
        if match and int(match[1]):
            return int(match[1])
    return None


def fallen(failures):
    """("Två tester", "felen"). Whole checks are counted when the number of tests is not known for all of them."""
    counts = [failure.get("tests") for failure in failures]
    tests = all(counts)
    number = sum(counts) if tests else len(failures)
    word = NUMBERS[number] if number < len(NUMBERS) else str(number)
    if number == 1:
        return "Ett test" if tests else "En kontroll", "felet"
    return f"{word.capitalize()} {'tester' if tests else 'kontroller'}", "felen"


def explained(result):
    """Why Codex could not repair it, in its own words and told as such. Empty when Codex claims that it did."""
    stuck = result.get("outcome") == "blocked" or result.get("tests_status") == "failed"
    reason = short_summary(result.get("summary") or "", 240).replace('"', "") if stuck else ""
    return f" Codex säger: {reason}" if reason else ""


def _own_run(project, task, result, proof):
    """JARVIS ran the project's checks himself."""
    first = (task.get("correction") or {}).get("failures") or []
    if proof.get("status") == "passed" and not first:
        return f"Alla tester i {project} är godkända, inget behövde ändras."
    if proof.get("status") == "passed" and proof.get("unchanged"):
        return f"{fallen(first)[0]} föll först i {project} men gick igenom vid nästa körning. Inget är ändrat."
    if proof.get("status") == "passed":
        # "Codex har rättat dem" was once told as "har rättat testerna": it is the code that is repaired.
        return (f"{fallen(first)[0]} föll i {project}, Codex har rättat koden och nu är allt grönt."
                + (" Delar av rättningen täcks inte av testerna." if proof.get("uncovered") else ""))
    failures = proof.get("failures") or []
    if failures and task.get("test_mode") == "report":
        return f"{fallen(failures)[0]} föll i {project}. Inget är ändrat."
    if failures:
        return (f"{fallen(failures)[0]} faller fortfarande i {project}. Codex har försökt rätta men lyckades inte, "
                "och inget är sparat i Git." + explained(result))
    return None


def _not_repaired(project, task, result, proof):
    """The checks fell, and the repair never got as far as a new run."""
    first = (task.get("correction") or {}).get("failures") or []
    if not first:
        return None
    what, faults = fallen(first)
    if proof.get("status") == "not_run":
        return (f"{what} föll i {project} och Codex kunde inte rätta {faults}, så inget är sparat i Git."
                + (explained(result) or f" {cause(task)}"))
    return f"{what} föll i {project} och rättningen blev inte klar. {cause(task)}"


def _codex_run(project, task, result):
    """The project has no checks of its own, so the result is what Codex reported."""
    if task["status"] != "completed":
        return None
    if result.get("tests_status") == "failed":
        return f"Codex säger att tester faller i {project}. Inget är ändrat."
    if result.get("git_commit"):
        return f"Codex har rättat det som föll i {project} och säger att testerna nu är godkända."
    return f"Codex säger att testerna i {project} är godkända, inget behövde ändras."


def check_outcome(project, task):
    """What the user is told when a test run has ended."""
    result = task.get("result") or {}
    proof = result.get("verification") or {}
    own = proof.get("scope") == "projekttest"
    text = _own_run(project, task, result, proof) if own else _codex_run(project, task, result)
    return text or _not_repaired(project, task, result, proof) or f"Testerna i {project} kunde inte slutföras. {cause(task)}"
