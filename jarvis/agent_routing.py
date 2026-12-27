"""Choose the right agent for a task, without using two coding agents when one is enough.

- Codex is the default coding agent and the only agent that writes code.
- Hermes handles research and planning.
- Claude Code handles advanced debugging and independent review, read-only.
An explicit choice by the user wins when it is allowed.
"""

import re

KINDS = ("implementera", "ändra", "testa", "felsöka", "granska", "research")
AGENTS = ("codex", "claude", "hermes")

KIND_WORDS = (
    ("research", r"undersök|research|ta reda på|jämför|sammanfatta|planera|planering|omvärld|vilka alternativ"),
    ("granska", r"granska|granskning|kodgranskning|review|gå igenom koden|kontrollera koden"),
    ("felsöka", r"felsök|hitta felet|buggen|bugg|kraschar|fungerar inte|varför går|felet i|debugga"),
)
# "Kör testerna", "köra alla enhetstester", "testa koden": running tests is work for Codex, never a review.
TEST_RUN = (r"(?:kör|köra|kör om|köra om|kör igenom|köra igenom|starta|testkör|testköra)"
            r"(?= (?:[\w-]+ ){0,3}?\w*test(?:er|erna|en|et|svit|sviten|sviterna)?\b)|"
            r"testa(?= (?:koden|projektet|appen|webben|bygget|api|api:et|apiet)\b)")
REPAIR = r"rätta|rättar|fixa|fixar|åtgärda|åtgärdar|laga|lagar"
AGENT_WORDS = {"codex": r"codex", "claude": r"claude(?: code)?|klod", "hermes": r"hermes"}


def detect_kind(text):
    phrase = (text or "").casefold()
    if asks_for_tests(phrase):
        return "ändra"
    for kind, pattern in KIND_WORDS:
        if re.search(rf"\b(?:{pattern})", phrase):
            return kind
    return "implementera"


def asks_for_tests(text):
    """True when the text asks an agent to run tests."""
    return bool(re.search(rf"(?<![\w-])(?:{TEST_RUN})", " ".join(str(text).casefold().split())))


def asks_for_code_work(text):
    """True when the text asks for tests to be run or something to be repaired, which only Codex does."""
    phrase = " ".join(str(text).casefold().split())
    return asks_for_tests(phrase) or bool(re.search(rf"(?<![\w-])(?:{REPAIR})(?![\w-])", phrase))


def explicit_agent(text):
    """The agent the user named, if exactly one agent is named."""
    phrase = (text or "").casefold()
    named = [agent for agent, pattern in AGENT_WORDS.items() if re.search(rf"\b(?:{pattern})\b", phrase)]
    return named[0] if len(named) == 1 else None


def route(kind=None, description="", agent=None, follow_up=False):
    """Return the agent steps for a task. Raises ValueError for a choice that is not allowed.

    follow_up adds the natural next step: a review after new code or a fix, or a Codex fix after a review.
    """
    kind = kind or detect_kind(description)
    agent = agent if agent in AGENTS else explicit_agent(description)
    if kind not in KINDS:
        raise ValueError("Okänd uppdragstyp.")
    if kind == "research" or agent == "hermes":
        return {"agent": "hermes", "steg": ["hermes:research"],
                "skäl": "Research och planering sköts av Hermes."}
    if kind == "implementera":
        if agent == "claude":
            raise ValueError("Claude Code skriver ingen kod ännu. Codex implementerar, och Claude Code kan granska.")
        steps = ["codex:implementera"] + (["claude:granska", "codex:åtgärda"] if follow_up else [])
        return {"agent": "codex", "steg": steps, "skäl": "Codex är standard för kodning."
                + (" Claude Code granskar eftersom du bad om det." if follow_up else "")}
    if kind == "ändra":
        # A change to an existing result, for example "gör knapparna mindre" while looking at it.
        if agent == "claude":
            raise ValueError("Claude Code skriver ingen kod ännu. Codex gör ändringen, och Claude Code kan granska.")
        steps = ["codex:ändra"] + (["claude:granska"] if follow_up else [])
        return {"agent": "codex", "steg": steps, "skäl": "Codex ändrar det befintliga resultatet i samma projekt."}
    if kind == "testa":
        return {"agent": "codex", "steg": ["codex:testa"],
                "skäl": "JARVIS kör projektets tester. Codex rättar bara det som faller."}
    if kind == "felsöka":
        if agent == "codex":
            raise ValueError("Claude Code felsöker skrivskyddat. Begär en ändring separat för Codex.")
        return {"agent": "claude", "steg": ["claude:felsöka"],
                "skäl": "Claude Code undersöker orsaken. Ingen ändring ingår."}
    if agent == "codex":
        raise ValueError("Oberoende granskning görs av Claude Code, inte av Codex som skrev koden.")
    steps = ["claude:granska"] + (["codex:åtgärda"] if follow_up else [])
    return {"agent": "claude", "steg": steps, "skäl": "Claude Code granskar oberoende och skrivskyddat."}


# Removing something visible is ordinary interface work that Git can undo. Files and data are not.
VISIBLE_PART = (r"\bta bort (?:(?:den|det|de|alla|en|ett|extra|onödiga|dubbla|gamla|lilla|stora)\s+)*"
                r"\w*(?:knapp|rubrik|ikon|skugg|animation|marginal|mellanrum|etikett|menyval)\w*")

# Limits that always need an approval in JARVIS: destructive changes, push and publishing, production,
# payments and secrets. The coding agents never get these by voice alone.
AGENT_LIMITS = (r"rader[ai]\w*|ta bort|tar bort|borttag\w*|rensa\w*|rensning\w*|återställ\w*|reset\w*|skriv över|delete|"
                r"pusha\w*|push|merge\w*|publicer\w*|deploy\w*|driftsätt\w*|release\w*|produktion\w*|prod|"
                r"server(?:n|ns)?|vps|firmware\w*|esp32\w*|cloudflare\w*|wrangler\w*|betal\w*|köp\w*|beställ\w*|prenumer\w*|lösenord\w*|"
                r"nyckel\w*|nycklar\w*|token\w*|hemlig\w*|credential\w*|sudo|root|admin\w*|"
                r"behörighet\w*|mejla\w*|skicka\w*|e-post|sms|posta\w*")


def agent_task_limited(text):
    """True when a coding task touches something that always needs an approval in JARVIS.

    Naming a project (NEXUS, FuelTracker) is not a limit: the agent works in an isolated copy without
    keys or network. Controlling the devices, the server or production is."""
    return bool(limits_in(text))


def limits_in(text):
    """The words in a coding task that need a separate approval, in the order they are used."""
    phrase = re.sub(VISIBLE_PART, " ", " ".join(str(text).casefold().split()))
    return list(dict.fromkeys(re.findall(rf"(?<!\w)(?:{AGENT_LIMITS})(?![\w-])", phrase)))


def plan_work(content):
    """What the approved plan asks for. Its description may name limits without asking for them."""
    steps = [text for step in content["steps"] for text in (step["title"], *step["tasks"])]
    return "\n".join([*content["goals"], *content["features"], *steps])
