"""Short, personal notice texts built locally from saved data, without AI calls.

The opening words come from the existing personality settings. Lock-screen push
messages never show these texts: they only carry a notice id (see service-worker.js).
"""

from datetime import timedelta

from jarvis.calendar_store import from_utc_text, spoken_moment

LATE_AFTER = timedelta(minutes=15)
FALLBACK_OPENINGS = {"reminder": "Påminnelse.", "agent_completed": "Klart.",
                     "agent_findings": "Klart, men något återstår.", "agent_attention": "Det här behöver din koll.",
                     "agent_stopped": "Stoppat."}


def opening(personality, event):
    """A personal opening phrase, or a neutral one if the personality cannot be read."""
    if personality is not None:
        try:
            return personality.phrase(event)["text"]
        except (OSError, ValueError, KeyError):
            pass
    return FALLBACK_OPENINGS[event]


def short_when(moment, has_time, now):
    clock = f" kl. {moment:%H.%M}" if has_time else ""
    days = (moment.date() - now.date()).days
    if days == 0:
        return "idag" + clock
    if days == 1:
        return "imorgon" + clock
    if days == -1:
        return "igår" + clock
    return spoken_moment(moment, has_time=False) + clock


def reminder_notice(item, now, personality=None):
    """Return (state, text) for a due calendar item: event and its relevant time."""
    moment = from_utc_text(item["due_at"])
    when = short_when(moment, bool(item["has_time"]), now)
    title = f"Deadline: {item['title']}" if item["kind"] == "deadline" else item["title"]
    if now - moment > LATE_AFTER:
        return "missed", f"Missad medan JARVIS var avstängd: {title} – {when}."
    return "due", f"{opening(personality, 'reminder')} {title} – {when}."


def tests_sentence(result):
    """Test results exactly as reported by Codex, with their source stated."""
    if not result:
        return "Inga testuppgifter finns."
    tests = [test for test in result.get("tests") or [] if isinstance(test, str)][:3]
    listed = f" ({'; '.join(tests)})" if tests else ""
    status = {"passed": "godkända", "failed": "misslyckades", "not_run": "kördes inte"}.get(
        result.get("tests_status"), "okända")
    receipt = result.get("verification") or {}
    if receipt.get("scope") == "projekttest" and receipt.get("checks"):
        if receipt.get("status") != "passed":
            return "JARVIS körde projektets egna kontroller och alla godkändes inte."
        code = " på den oförändrade koden" if receipt.get("unchanged") else ""
        return (f"JARVIS körde projektets egna kontroller{code} och de godkändes: {', '.join(receipt['checks'])}."
                + (" Delar av ändringen täcks inte av dem." if receipt.get("uncovered") else ""))
    if receipt.get("status") == "passed" and receipt.get("scope") == "grundkontroll":
        return (f"Tester {status} enligt Codex{listed}. JARVIS har kontrollerat filer och syntax, "
                "men inte kört testerna själv.")
    if receipt.get("status") == "passed" and receipt.get("commit"):
        return (f"Tester {status} enligt Codex. JARVIS verifierade {receipt['total']} "
                f"acceptanskontroller på {receipt['commit'][:8]}.")
    if receipt.get("status") == "failed":
        return "JARVIS egna acceptanskontroller misslyckades. Granska resultatet på agentsidan."
    return f"Tester {status} enligt Codex{listed}. JARVIS har inte kört om dem."


def agent_notice(project_name, state, detail, codex_result=None, personality=None):
    event = {"completed": "agent_completed", "completed_with_findings": "agent_findings",
             "stopped": "agent_stopped"}.get(state, "agent_attention")
    parts = [opening(personality, event), f"{project_name}: {detail.strip()}"]
    if codex_result:
        parts.append(tests_sentence(codex_result))
        if codex_result.get("git_commit"):
            parts.append(f"Commit {codex_result['git_commit'][:7]} bekräftad i Git.")
    return " ".join(part if part.endswith((".", "!", "?")) else part + "." for part in parts)
