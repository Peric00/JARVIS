"""Finite server-side actions exposed to the Live conversation."""

import asyncio
from datetime import datetime
from difflib import SequenceMatcher
import platform
import re

from threading import Lock
from zoneinfo import ZoneInfo

from jarvis.codex_tasks import CodexTasks, safe_text
from jarvis.codex_feedback import collect_codex_notifications, notice_for
from jarvis.notifications import Notifications
from jarvis.public_search import PublicSearch, public_snippet
from jarvis.nexus import CONTROL_ACTIONS, READ_ACTIONS, NexusClient
from jarvis.fueltracker import FuelTracker, READ_TOOLS as FUEL_READ_TOOLS, TOOLS as FUEL_TOOLS
from jarvis.project_manager import ProjectManager, timestamp
from jarvis.action_policy import runs_directly
from jarvis import project_context
from jarvis.agent_results import start_workflow
from jarvis.agent_routing import (
    AGENT_LIMITS, REPAIR, TEST_RUN, agent_task_limited, asks_for_code_work, plan_work,
)
from jarvis.agent_workflow import STEP_NAMES, AgentWorkflows
from jarvis.check_request import REPORT, forbids_changes, name_pattern, test_request, without_address
from jarvis.plain_text import DETAILS, without_code
from jarvis.web_research import MAX_QUESTION, ResearchDesk
from jarvis.personal_tools import (
    DECLARATIONS as PERSONAL_DECLARATIONS, READ_TOOLS as PERSONAL_READ_TOOLS,
    TOOLS as PERSONAL_TOOLS, PersonalTools,
)

DIRECT = {
    "klockslag": ("vad är klockan", "aktuellt klockslag", "vad är klockan nu"),
    "datum": ("vad är dagens datum", "dagens datum", "vilket datum är det", "vad är det för datum"),
    "status": ("jarvis status", "järvis status", "visa jarvis status", "visa systemstatus"),
}


BACKGROUND_TOOLS = {"hermes_forslag", "forbered_codex", "bevaka_codex", "leta_vidare"}
NOTICE_SOURCES = ("alla", "hermes", "codex", "agent", "kalender", "nexus", "dagsbrief", "sökning")
READ_TOOLS = ({"direktkommando", "projektfakta", "aktuella_fakta", "leta_vidare", "egna_steg", "las_notiser", "codex_status", "agentflode_status"}
              | FUEL_READ_TOOLS | PERSONAL_READ_TOOLS)


def declaration(name, description, properties, required):
    tool = {
        "name": name, "description": description,
        "behavior": "NON_BLOCKING" if name in BACKGROUND_TOOLS else "BLOCKING",
    }
    if properties:
        tool["parameters"] = {"type": "OBJECT", "properties": properties, "required": required}
    return tool


STRING = {"type": "STRING"}
TOOLS = [
    declaration("fuel_biluppslag", "Hitta bilar i FuelTracker med namn eller registreringsnummer.",
                {"bil": STRING}, []),
    declaration("fuel_registrera", "Spara en uttryckligen uppgiven tankning i FuelTracker.",
                {"bil": STRING, "liter": {"type": "NUMBER"}, "kostnad": {"type": "NUMBER"},
                 "datum": STRING}, ["bil", "liter", "kostnad"]),
    declaration("fuel_aterstall", "Kontrollera väntande tankning, eller försök igen på uttrycklig begäran.",
                {}, []),
    declaration("fuel_statistik", "Läs tankningar, kostnad och viktat literpris i FuelTracker. Utan vem: "
                "användarens egna. vem=gruppen: hela gruppens, med vem som tankade. vem=<medlemsnamn>: den "
                "medlemmens. vy=medlemmar listar gruppens medlemmar. per_medlem=true summerar per medlem.",
                {"vy": {"type": "STRING", "enum": ["summering", "senaste", "historik", "medlemmar"]},
                 "bil": STRING, "period": {"type": "STRING", "enum": ["alla", "denna_månad", "datumintervall"]},
                 "från": STRING, "till": STRING, "vem": STRING, "per_medlem": {"type": "BOOLEAN"},
                 "antal": {"type": "INTEGER"}}, ["vy"]),
    declaration("direktkommando", "Hämta aktuellt klockslag, datum eller JARVIS-status direkt.",
                {"fält": {"type": "STRING", "enum": list(DIRECT)}}, ["fält"]),
    declaration("projektfakta", "Vid var slutade vi, använd översikt. Utelämna projekt om inget nämns. Vid flera möjliga projekt fråga vilket. "
                "Git gäller bara angiven miljö. Uppströms är en lokal referens, publicering okänd. "
                "För studiepass ange användarens minuter. Research är sparade uppgifter med obekräftade källor.",
                {"fält": {"type": "STRING", "enum": ["lista", "status", "senaste", "beslut", "översikt", "research", "studiepass"]},
                 "projekt": STRING, "minuter": {"type": "INTEGER"}}, ["fält"]),
    declaration("aktuella_fakta", "Snabb sökning efter färska offentliga fakta: matcher, dagspriser, aktuella "
                "versioner, släppstatus och nyheter som användaren ber om. Ger bara korta utdrag. "
                "Behåll tidskravet och använd bara offentliga sökord. Ange källadress när användaren ger en offentlig artikel.",
                {"sökfras": STRING, "källadress": STRING}, ["sökfras"]),
    declaration("leta_vidare", "Letar i bakgrunden tills svaret är hittat: provar flera sökningar, öppnar sidor i en "
                "webbläsare och följer länkar. Använd när aktuella_fakta inte gav hela svaret, och direkt för resultat, "
                "tabeller, scheman, öppettider och annat som står på en viss sida. Skriv hela frågan med namn, plats och "
                "datum utskrivna, bara offentliga uppgifter. Använd den igen för följdfrågor om samma sak: den minns sidorna. "
                "Säg kort att du letar vidare; svaret kommer av sig självt.",
                {"fråga": STRING}, ["fråga"]),
    declaration("egna_steg", "Läs vad JARVIS faktiskt har gjort i samtalet. Använd alltid när användaren frågar varför "
                "du sa eller gjorde något, eller var något kom ifrån.", {}, []),
    declaration("las_notiser", "Läs sparade notiser: Hermes, Codex, påminnelser, NEXUS och dagsbrief. Använd senaste "
                "vid 'läs upp den', olästa vid 'vad har hänt', senaste_flera vid flera senaste och färdiga för avslutade uppdrag.",
                {"källa": {"type": "STRING", "enum": list(NOTICE_SOURCES)},
                 "urval": {"type": "STRING", "enum": ["senaste", "senaste_flera", "olästa", "färdiga"]}}, ["urval"]),
    declaration("hermes_forslag", "Ge Hermes en uppgift för research, jämförelser, planering eller skills. "
                "Uttryckligen begärd läsande research startar direkt i bakgrunden; annat granskar användaren först. "
                "Vid undersök och implementera i namngivet projekt, använd detta verktyg en gång. "
                "JARVIS förbereder sedan kodflödet. Skriv uppgiften nära användarens egna ord.",
                {"uppgift": STRING}, ["uppgift"]),
    declaration("codex_status", "Visa sparad status för ett angivet Codex-uppdrag.",
                {"projekt": STRING, "uppdrag": STRING}, ["projekt", "uppdrag"]),
    declaration("bevaka_codex", "Bevaka ett befintligt Codex-uppdrag när användaren ber om återkoppling.",
                {"projekt": STRING, "uppdrag": STRING}, ["projekt", "uppdrag"]),
    declaration("nexus", "Läs eller styr lampor, Playstation eller Gaming Mode. För naturliga följdkommandon "
                "som släck dem eller lägg den i viloläge, använd enheten från samtalet. "
                "Stäng av konsolen betyder ps5_off (viloläge). Användaren behöver inga särskilda ord: anropa direkt när "
                "avsikten är klar. activate och deactivate gäller Gaming Mode och båda enheterna samtidigt. "
                "ps5_on använder webbpanelens start, som även tänder Govee och ändrar belysningen. "
                "Hoppa över styrning om användaren vill lämna lamporna orörda. Bekräfta bara verifierade lägen.",
                {"action": {"type": "STRING", "enum": sorted(READ_ACTIONS | CONTROL_ACTIONS)}}, ["action"]),
    *PERSONAL_DECLARATIONS,
    declaration("forbered_agentflode", "Starta agentarbete i ett projekt. Anropa direkt när användaren själv ber om "
                "utveckling, felsökning, granskning eller en ändring, utan projektfakta först och utan att fråga om "
                "bekräftelse: JARVIS avgör om det startar direkt eller behöver godkännas. Utelämna version, då "
                "gäller projektets senaste godkända plan. projekt är projektets id med små bokstäver, eller tomt när "
                "testerna ska köras och användaren inte nämner något projekt. "
                "Använd typ ändra för önskemål om ett befintligt resultat, till exempel gör knapparna mindre, "
                "med användarens önskemål som beskrivning och projektet från det aktiva resultatet. "
                "Codex kodar som standard. Claude Code felsöker eller granskar skrivskyddat. Ange agent bara om "
                "användaren själv namnger den. Research och planering går till hermes_forslag.",
                {"projekt": STRING, "version": {"type": "INTEGER"},
                 "typ": {"type": "STRING", "enum": ["implementera", "ändra", "felsöka", "granska"]},
                 "agent": {"type": "STRING", "enum": ["auto", "codex", "claude"]},
                 "uppfoljning": {"type": "BOOLEAN"}, "beskrivning": STRING},
                ["projekt", "typ", "beskrivning"]),
    declaration("agentflode_status", "Läs hur det går för agenterna. Utelämna flode för projektets senaste flöde, "
                "och även projekt för det senaste av alla.",
                {"projekt": STRING, "flode": STRING}, []),
    declaration("stoppa_agentuppdrag", "Stoppa pågående Codex- eller Claude Code-arbete i ett projekt. "
                "Använd bara när användaren själv ber dig stoppa eller avbryta agentens arbete. "
                "Inga fler steg i flödet startas och arbetsmappen lämnas som den är.",
                {"projekt": STRING}, ["projekt"]),
]

VOICE_APPROVAL_NOTE = "Startat på användarens uttryckliga röstbegäran"

STOP_VERB = r"stoppa|stopp|avbryt|avsluta|sluta|stäng av"
STOP_TARGET = r"codex|claude|agent\w*|uppdrag\w*|flöde\w*|granskning\w*|felsökning\w*|kodning\w*|kodandet|jobbet|arbetet"


RESEARCH_VERB = (r"undersök\w*|kolla upp|kollar upp|kolla vilken|kolla vilka|ta reda på|tar reda på|"
                 r"researcha\w*|gör research|göra research|research om|jämför\w*|utred\w*|leta upp|"
                 r"sök upp|be hermes|låt hermes|fråga hermes")
# Words that make a task more than reading and comparing. Such a task is shown for review first.
SENSITIVE = (r"radera\w*|ta bort|tar bort|delete|avinstaller\w*|installer\w*|deploy\w*|driftsätt\w*|"
             r"publicer\w*|pusha\w*|push|commit\w*|merge\w*|betal\w*|köp\w*|beställ\w*|prenumer\w*|"
             r"lösenord\w*|nyckel\w*|nycklar\w*|token\w*|hemlig\w*|credential\w*|inloggning\w*|"
             r"mejla\w*|skicka\w*|e-post|sms|posta\w*|ändra\w*|redigera\w*|skriv över|skriv till|"
             r"uppdatera\w*|sudo|admin\w*|root|behörighet\w*|codex|claude|starta om|stäng av|godkänn\w*")


def sensitive_task(text):
    """True when a task asks for more than reading, searching, comparing and summarizing."""
    phrase = " ".join(str(text).casefold().split())
    return bool(re.search(rf"(?<![\w-])(?:{SENSITIVE})(?![\w-])", phrase))


# A negation that only describes the problem ("menyn som inte öppnas", "knappen syns inte") is not a refusal.
DESCRIBED_FAULT = (r"\b(?:som|varför|eftersom|att|när|där|medan)\b(?!\s+(?:jag|du|vi|ni)\b)"
                   r"(?:\s+(?!(?:inte|ej|aldrig)\b)[\w-]+){0,6}\s+(?:inte|ej|aldrig)\b"
                   r"|\b(?:fungerar|funkar|syns|laddar|laddas|svarar|stämmer|visas|startar|öppnas|uppdateras|sparas|"
                   r"hittas|händer)(?:\s+\w+){0,2}\s+(?:inte|ej|aldrig)\b"
                   # A second sentence about the fault: "Fixa räknaren. Den ökar inte när man trycker."
                   r"|[.!]\s+(?:den|de|dom|\w{3,}(?:en|et|na))\s+(?!(?:ska|får|behöver|behövs|gäller)\b)\w+r"
                   r"(?:\s+(?!(?:jag|du|vi|ni)\b)\w+){0,2}\s+(?:inte|ej|aldrig)\b"
                   # "... och om du hittar något fel, rätta det": the condition only describes what to repair.
                   r"|\b(?:om|ifall)\s+(?:du\s+(?:hittar|ser|får|upptäcker)|det\s+(?:finns|är|blir)|något|någon|några|någonting)"
                   r"(?:\s+(?!(?:inte|ej|aldrig)\b)\w+){0,3}?\s+(?:fel|felen|buggar?|trasigt|rött|röda|faller|misslyckas|kraschar)\b")
NOT_A_REQUEST = (r"""["'”„“»«’\n;]|:(?!\w)|\b(?:inte|aldrig|ej|om du|ifall|kanske|hypotetiskt|citat|exempelvis|låtsas|"""
                 r"""ångra|vänta|utan att|istället|i stället)\b"""
                 # A later sentence may add detail, but not take the request back.
                 r"""|[.!?]\s+(?:nej|strunta|glöm|avbryt|stopp|sluta|skojar?|men|fast)\b""")
POLITE_START = (r"^(?:(?:hej |okej |ok )?jarvis[,.! ]+|(?:ja|okej|ok|bra|perfekt|toppen)[,.! ]+|snälla |vänligen |"
                r"då |kan du |skulle du kunna |skulle du vilja |jag vill att du |vill jag att du |jag skulle vilja att du |"
                r"jag behöver att du |du får gärna |hjälp mig (?:att )?|"
                r"jag (?:vill|skulle vilja|behöver) (?:att )?(?=(?:be |låta )?(?:codex|claude)\b)|kan (?=(?:codex|claude)\b))+")
# How Gemini writes the agents' names when it hears Swedish: "kodex", "b-kodex" (be Codex), "klåd".
CODEX_HEARD = r"[ck]od[aeiy](?:x|ks|cs|cks)(?:en)?"
SPOKEN_AGENTS = ((r"^(?:jarvis[,! ]+)?be?[- ]kod\w{0,3}(?= att )", "be codex"), (rf"\bb[- ](?={CODEX_HEARD}\b)", "be "), (rf"\b{CODEX_HEARD}\b", "codex"),
                 (r"\b(?:klod|klåd|clod|klaud|klaude|klåde|cloud(?= code| kod| att| granska))\b", "claude"))


def direct_request(text):
    """Only an instruction at the start of the complete speaker turn can grant authority."""
    phrase = " ".join(text.casefold().split()).strip(" .!?")
    for heard, name in SPOKEN_AGENTS:
        phrase = re.sub(heard, name, phrase)
    if re.search(NOT_A_REQUEST, re.sub(DESCRIBED_FAULT, " ", phrase)):
        return ""
    if re.search(r"\?\s", phrase) and not re.match(POLITE_START, phrase):
        return ""
    return re.sub(POLITE_START, "", phrase)


def research_intent(text):
    phrase = direct_request(text)
    if not re.match(rf"(?:{RESEARCH_VERB})\s+\S", phrase) or sensitive_task(text):
        return False
    # The optional coding half is parsed locally and never delegated to Hermes.
    parts = re.split(r"\s+och\s+(?=implementera\b|bygg\b)", phrase, maxsplit=1)
    if len(parts) == 2 and agent_task_limited(text):
        return False
    if re.search(r"\b(?:implementera|bygg|programmera|koda|fixa|kör|starta|spara|skapa|ladda ned|exekvera)\b", parts[0]):
        return False
    if re.match(r"(?:be|låt) hermes\b", parts[0]):
        return bool(re.match(r"(?:be|låt) hermes (?:att )?(?:undersöka?|jämföra?|söka?|leta|hitta|läsa?|kolla|analysera|sammanfatta|föreslå|planera|utreda?|göra? (?:en )?research|ta reda på)\b", parts[0]))
    return True


# Words for work an agent may start on the user's own explicit request, within the project's limits.
COMMANDS = {
    "granska": r"granska|kodgranska|granskar|gå igenom koden i",
    "felsöka": r"felsök|felsöka|felsöker|debugga|hitta felet",
    "implementera": r"implementera|implementerar|utveckla|utvecklar|bygg|bygga|bygger|koda|programmera|skapa",
    "ändra": (r"fixa|fixar|åtgärdar|ändrar|förbättrar|uppdaterar|åtgärda|laga|rätta|ändra|förbättra|lägg till|lägga till|refaktorera|uppdatera|justera|byt|byta|"
              # "Se till att testerna fungerar", "få bygget att gå igenom": only about code, never about a device.
              r"(?:se till att|få(?=.+ att ))(?!.*\b(?:inte|ej|aldrig)\b)(?= (?:[\w-]+ ){0,2}?(?:\w*test(?:er|erna|et)?|\w*bygget|typkontroll\w*|koden|"
              r"appen|api(?:et|:et)|\w*sidan|menyn|\w*knapp(?:en|ar|arna)|formuläret)\b)|"
              rf"{TEST_RUN}|"
              r"flytta|optimera|snygga till|lösa?|ta bort|göra?(?! (?:det|så|research|en jämförelse|ett försök)\b)"),
}
WRITING = {"implementera", "ändra"}

WORK_VERB = r"bygg|bygga|implementera|ändra|skapa|utveckla|lägg till|förbättra|uppdatera|flytta|byt|byta|gör|göra"
AGENT_NAME = r"(?:codex|claude(?: code)?)"
AGENT_START = (rf"^(?:(?:be|låta?|säga? (?:åt|till)|sätta?|starta|använda?) )?{AGENT_NAME}(?: och {AGENT_NAME})?,? "
               r"(?:(?:på |för |med )?att |och )?")


def agent_work_intent(text, projects=()):
    if agent_task_limited(text):
        return None
    if test_request(text, projects):
        return "ändra"  # Codex repairs what fails, so it is work that may change the code.
    phrase = direct_request(text)
    if not phrase:
        return None
    # Told about an agent, not asked of it: "Codex fixar menyn", "Codex kör testerna".
    if (re.match(r"(?:(?:codex|claude) )?(?:bygger|granskar|implementerar|utvecklar|felsöker|fixar|åtgärdar|ändrar|"
                 rf"förbättrar|uppdaterar)\b|{AGENT_NAME} kör\b", phrase)
            and not re.search(r"\b(?:jag (?:vill|skulle vilja)|vill jag) att\b", text, re.I)):
        return None
    if re.search(r"\b(?:vore|ifall|förutsatt|tänk om|som exempel|sade|sa|menade|menar|exempel på)\b", phrase):
        return None
    phrase = re.sub(AGENT_START, "", phrase)
    for kind, verbs in COMMANDS.items():
        match = re.match(rf"(?:{verbs})\s+(.+)", phrase)
        if match and match[1].strip() and not match[1].startswith(("man ", "du ", "vi ", "jag ", "hon ", "han ", "de ")):
            # "Hitta felet och rätta det" is a repair, so it is work for Codex.
            return "ändra" if kind == "felsöka" and asks_for_code_work(phrase) else kind
    return None


def review_request(text):
    """The user's own words ask for a review and nothing else. A review is read-only, so words such as "publicera"
    or "servern" only describe what to look at."""
    phrase = direct_request(text)
    if not phrase or asks_for_code_work(phrase):
        return False
    if re.search(r"\b(?:vore|förutsatt|tänk om|som exempel|sade|sa|menade|menar|exempel på|eller|annars)\b", phrase):
        return False
    phrase = re.sub(AGENT_START, "", phrase)
    if re.search(rf"(?:\boch|\bsedan|[,.])\s+(?:\w+\s+)?(?:{AGENT_LIMITS}|{WORK_VERB})(?!\w)", phrase):
        return False  # "Granska koden och publicera sidan" asks for more than a review.
    return bool(re.match(r"(?:(?:göra?|starta|köra?)\s+(?:en\s+)?(?:ny\s+)?(?:kod)?granskning|(?:kod)?granska|"
                         r"kontrollera koden|(?:kika|titta|kolla|gå)\s+(?:på|igenom|genom)\s+(?:\w+\s+){0,2}?"
                         r"(?:kod\w*|ändring\w*|commit\w*))\b", phrase))


def codex_work(kind, text):
    """The model sometimes calls a test run or a repair a review. Reviews read only, so that work goes to Codex."""
    text = str(text).casefold()
    if kind in {"granska", "felsöka"} and asks_for_code_work(text) and "gransk" not in text:
        return "ändra"
    return kind


def spoken_review(text, arguments, request):
    """The call for a pure review the user asked for in their own words, or None. It is read-only and starts without
    an approval, but only in a project the user has named."""
    if not review_request(text):
        return None
    project = as_spoken(text, arguments, request.projects)["projekt"]
    if not isinstance(project, str) or not (mentions(text, project) or request.project == project.strip().casefold()):
        return None
    return {"projekt": project, "typ": "granska", "agent": "auto", "uppfoljning": False, "beskrivning": text}


def request_gap(text, projects=()):
    """Why the user's words did not start agent work, as one general word for the log. Never the words themselves."""
    if not text.strip():
        return "no_speech"
    if agent_task_limited(text):
        return "limit"
    if test_request(text, projects):
        return "project"
    return "wording" if direct_request(text) else "negated_or_quoted"


def requested_review(text):
    """Only explicit final clauses grant a review or a subsequent repair."""
    phrase = direct_request(text)
    if re.search(r"\b(?:om|eller|annars|men|fast|såvida|enbart|endast|bara|utan|förutsatt|kanske)\b", phrase):
        return None
    match = re.fullmatch(
        r".+ och (?:sedan )?(?:(?:låta?|be) claude(?: code)? (?:att )?)?granska (?:resultatet|ändringarna|koden)"
        r"( och (?:(?:låta?|be) codex (?:att )?)?(?:åtgärda|fixa|rätta) (?:fynden|problemen|felen))?", phrase)
    if match and agent_work_intent(text) in {"implementera", "ändra"}:
        return "repair" if match[1] else "review"
    return None


def mentions(text, name):
    """True when the words contain a project's name, also when it is heard in parts ("Fuel Tracker")."""
    pattern = name_pattern(name)
    return bool(pattern and re.search(pattern, text, re.I))


def as_spoken(text, arguments, projects, session_project=None):
    """The model's call corrected to what the user actually said: work type, agent and project spelling.

    The user's words are the authority, so a wrong choice by the model must not stop a clear request."""
    if test_request(text, projects):
        return tests_as_spoken(text, arguments, projects, session_project)
    kind = agent_work_intent(text)
    project = resolve_project(arguments.get("projekt"), projects)
    if project is None:
        # A misheard word ("Hallowood-testet i Nexus") is not a project when the user names exactly one real one.
        named = [identity for identity, name in projects
                 if mentions(direct_request(text), identity) or mentions(direct_request(text), name)]
        project = named[0] if len(named) == 1 else arguments.get("projekt")
    corrected = {**arguments, "projekt": project}
    if kind and not {kind, arguments.get("typ")} <= WRITING:
        corrected["typ"] = kind
    # Only "be Claude ..." chooses who does the work; a later "låt Claude granska" is the review step.
    asked = re.match(AGENT_START, direct_request(text))
    if not asked or str(arguments.get("agent")) not in asked[0]:
        corrected["agent"] = "auto"
    if kind in WRITING:
        # The review step follows the user's words, whether the model remembered to ask for it or not.
        corrected["uppfoljning"] = requested_review(text) is not None
    return corrected


def tests_as_spoken(text, arguments, projects, session_project):
    """The call for "kör testerna". The project is the one the user named, or else the one being talked about."""
    words = without_address(text)
    named = [identity for identity, name in projects if mentions(words, identity) or mentions(words, name)]
    project = named[0] if len(named) == 1 else None if named else session_project
    return {**arguments, "projekt": project, "typ": "ändra", "agent": "auto", "uppfoljning": False}


def voice_refusal(text, arguments, session_project=None, projects=()):
    """Why the user's own words do not cover this call, or None when they do.

    A model can select a tool but cannot change the target, work type or request. session_project is the
    one registered project the user named earlier in this conversation; it only counts when the request
    itself names no project."""
    kind = agent_work_intent(text, projects)
    project = arguments.get("projekt")
    if kind and test_request(text, projects):
        return None if project else "project"  # tests_as_spoken took it from the user's words.
    if not kind:
        return "no_request"
    # Building and changing are the same authority: Codex writes in the same folder.
    if kind != arguments.get("typ") and not {kind, arguments.get("typ")} <= WRITING:
        return "work_type"
    if not isinstance(project, str) or not project.strip():
        return "project"
    if not mentions(text, project) and session_project != project.strip().casefold():
        return "project"
    if re.search(r"\b(?:eller|annars|såvida|enbart|endast|bara om|bara läs|utan ändringar)\b", text, re.I):
        return "condition"
    if agent_task_limited(arguments.get("beskrivning", "")):
        return "limit"
    if arguments.get("uppfoljning") and not requested_review(text):
        return "review"
    expected = "claude" if kind in {"felsöka", "granska"} else "codex"
    phrase = re.sub(AGENT_START, "", direct_request(text))
    if kind in WRITING and "gransk" not in phrase:
        # "Kör testerna och rätta det som är fel" is one job for Codex.
        phrase = re.sub(rf"\boch (?:sedan )?(?=(?:{REPAIR})\b)", "", phrase)
    if requested_review(text):
        phrase = re.split(r" och (?:sedan )?(?:(?:låta?|be) claude|granska )", phrase)[0]
    elif re.search(r"\boch (?:låt |granska|åtgärda|fixa|rätta)", phrase):
        return "several_steps"
    if arguments.get("agent", "auto") not in ("auto", expected):
        return "agent"
    if re.search(r"\b(codex|claude|hermes)\b", phrase.replace(expected, "")):
        return "agent"
    return None


def voice_matches(text, arguments, session_project=None):
    return voice_refusal(text, arguments, session_project) is None


CONFIRMATION = (r"(?:ja|japp|jajamän|jo|okej|ok|absolut|gärna|visst|precis|exakt|kör|starta|sätt igång|kör på|kör igång|"
                r"gör det|gör så|ja tack|det stämmer|bekräftar|jag bekräftar|nu|tack|direkt|bara|då|så|på)")


def resolve_project(value, projects):
    """The registered project id for a name written by the model from speech ("Agent prov", "nexsus").

    Returns None unless exactly one registered project fits. This only corrects spelling: whether the
    user asked for that project is still decided from their own words."""
    def plain(text):
        return re.sub(r"[\W_]+", "", str(text).casefold())

    wanted = plain(value)
    exact = {identity for identity, name in projects if wanted and wanted in (plain(identity), plain(name))}
    if exact:
        return exact.pop() if len(exact) == 1 else None
    close = {identity for identity, name in projects
             if len(wanted) >= 4 and max(SequenceMatcher(None, wanted, plain(word)).ratio()
                                         for word in (identity, name)) >= 0.8}
    return close.pop() if len(close) == 1 else None


class SpokenAgentRequest:
    """The user's own open request for agent work in one conversation.

    When JARVIS asks something back ("Vilket projekt?", "Ska jag starta?"), the short answer completes the
    request the user already made, so it never has to be repeated. Only the user's words are kept, and only
    for the next two replies. Requests past a limit are never stored: they need the approval in JARVIS."""

    def __init__(self, projects):
        self.projects = projects  # [(id, name)] of the registered projects.
        self.project = None
        self.request = None
        self.replies_left = 0

    def named(self, speech):
        return [identity for identity, name in self.projects
                if mentions(speech, identity) or mentions(speech, name)]

    def heard(self, speech):
        """Return the request the user's words authorize right now, or False."""
        if not speech.strip():
            return False
        named = self.named(without_address(speech))
        if named:
            self.project = named[0] if len(named) == 1 else None
        if agent_work_intent(speech, self.projects):
            self.request, self.replies_left = speech, 2
            return speech
        if not self.request or not self.replies_left:
            return False
        self.replies_left -= 1
        words = re.sub(r"[^\w\s-]", " ", speech.casefold()).split()
        if (len(words) <= 6 and not {"nej", "strunta", "avbryt", "vänta", "glöm"} & set(words)
                and forbids_changes(speech) and test_request(self.request, self.projects)):
            self.request = self.request.rstrip(" .!?") + ", ändra inget"  # "Nexus, men ändra inget."
            return self.request
        if re.fullmatch(rf"{CONFIRMATION}(?: {CONFIRMATION})*", " ".join(words)):
            return self.request
        if len(named) == 1 and len(words) <= 4 and not {"inte", "nej", "ej"} & set(words):
            return self.request
        if {"nej", "inte", "strunta", "avbryt", "vänta", "glöm"} & set(words):
            self.request = None
        return False

    def started(self):
        self.request = None


def agent_stop_intent(text):
    """True when the user's own words ask to stop agent work, for example "stoppa Codex"."""
    phrase = direct_request(text)
    return bool(re.match(rf"(?:{STOP_VERB})\b", phrase) and re.search(rf"\b(?:{STOP_TARGET})\b", phrase))


def is_read_tool(name, arguments):
    # The shared policy decides; READ_TOOLS stays for existing imports.
    return runs_directly(name, arguments)


def matches(arguments, required, optional=()):
    return set(required) <= arguments.keys() <= set(required) | set(optional)


def short_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError
    return value.strip()


MISSING_PLAN = ("Inget har startat. {} saknar en godkänd plan, så agenterna har inget mandat där än. Öppna projektet i JARVIS och välj "
                "Godkänn löpande utveckling en gång. Därefter startar uppdrag direkt på begäran.")
OBSTACLES = (
    ("clean Git repository", "Projektets arbetsmapp har osparade ändringar från ett tidigare uppdrag. De behöver "
                             "granskas innan nästa uppdrag kan starta."),
    ("ingen färdig kodmapp", "Projektets kod finns inte på den dator där JARVIS kör, så agenterna har inget att arbeta i."),
    ("overlaps", "Ett annat uppdrag pågår redan i projektet, eller avbröts och behöver stängas på agentsidan."),
    ("Two active", "Två agenter arbetar redan."),
    ("ChatGPT subscription", "Codex är inte inloggad med ChatGPT-abonnemanget på servern."),
    ("claude.ai subscription", "Claude Code är inte inloggad med claude.ai-abonnemanget på servern."),
    ("plan changed", "Projektplanen har ändrats. Begär uppdraget igen."),
    ("approved plan version", "Den planversionen är inte godkänd."),
)


def shown_workflow(workflow, project_name, state):
    """What the conversation shows about a workflow: its steps, folder, plan version and round limit, never the
    instruction. That one can hold a whole diff and is only shown on the approval card."""
    lines = [f"{project_name}: " + ", sedan ".join(STEP_NAMES[step] for step in workflow["steps"]) + ".",
             f"Mapp: {workflow['target']}. Plan {workflow['plan_version']}, högst {workflow['rounds']} granskning(ar)."]
    if workflow.get("research"):
        lines.append("Hermes har lämnat research som behöver verifieras.")
    if workflow.get("set_aside"):
        lines.append("Osparade ändringar från förra försöket är undanlagda i Git och finns kvar.")
    return "\n".join([*lines, state, DETAILS])


def obstacle(error):
    """A plain Swedish explanation, so JARVIS never answers with a guess about parameters."""
    text = str(error)
    for part, explanation in OBSTACLES:
        if part.casefold() in text.casefold():
            return "Inget har startat. " + explanation
    return "Inget har startat. " + safe_text(text)[:200]


class LocalRouter:
    def __init__(self, manager=None, tasks=None, hermes_status=None, nexus=None, search=None, fuel=None,
                 personal=None, desk=None):
        self.manager = manager or (tasks.manager if tasks else ProjectManager())
        self.tasks = tasks or CodexTasks(self.manager)
        self.hermes_status = hermes_status
        self.preparation_lock = Lock()
        self.nexus = nexus or NexusClient()
        self.search = search or PublicSearch()
        self.fuel = fuel or FuelTracker()
        self.personal = personal or PersonalTools()
        self.desk = desk or ResearchDesk(Notifications(self.manager.data_dir))
        self.release = None

    def registered_projects(self):
        return [(project["id"], project["name"]) for project in self.manager.list_projects()]

    async def direct(self, text):
        phrase = " ".join(text.lower().split()).rstrip("?!. ")
        command = next((name for name, phrases in DIRECT.items() if phrase in phrases), None)
        if command is None:
            return None
        return await self.direct_fact(command)

    async def direct_fact(self, command):
        if command == "status":
            reachable = await self.hermes_status() if self.hermes_status else False
            return {"jarvis": "ansluten", "hermes": "ansluten" if reachable else "ej verifierad",
                    "system": platform.system()}
        now = datetime.now(ZoneInfo("Europe/Stockholm"))
        return {"tidszon": "Europe/Stockholm", command: now.strftime(
            "%H:%M" if command == "klockslag" else "%Y-%m-%d")}

    def resume_summary(self, identity):
        facts = self.project_facts("översikt", identity)
        if "projekt" in facts:
            choices = ", ".join(item["namn"] for item in facts["projekt"])
            return {"projekt": f"Vilket menar du? {choices}" if choices else "Inga registrerade projekt."}
        git = facts["git"]
        summary = {"projekt": facts["name"]}
        if facts["progress"]:
            summary["senast sparat"] = facts["progress"]["at"][:10] + " · " + facts["progress"]["text"]
        if facts["latest"]:
            item = facts["latest"]
            summary["senaste uppdrag"] = f"{item['agent']} · {item['state']} · {item['at'][:10]}"
        if facts["next"]:
            summary["nästa steg"] = facts["next"]
        summary[git["source"]] = (f"{git['branch']} · {git['head'][:8]} · {git['changes']} ändrade poster"
                                  if git.get("head") else "Ingen verifierad arbetskopia")
        summary["kontrollerat"] = git["checked"]
        if facts.get("release"):
            summary["JARVIS på servern"] = facts["release"]
        if facts.get("client_scope"):
            summary["åtkomst"] = facts["client_scope"]
        return summary

    def project_facts(self, field, identity):
        if field == "lista" and identity is None:
            return {"projekt": [{"id": p["id"], "namn": safe_text(p["name"])[:100]}
                                for p in self.manager.list_projects()[:20]]}
        if field == "översikt":
            if not identity:
                projects = self.manager.list_projects()
                notes = [p for p in projects if project_context.current_note(p)]
                choices = notes or projects
                if len(choices) != 1:
                    return self.project_facts("lista", None)
                identity = choices[0]["id"]
            info = project_context.overview(self.tasks, short_text(identity, 64).lower())
            if info["id"] == "jarvis":
                info["release"] = self.release
            if info["git"]["source"] == "Git på servern":
                info["client_scope"] = "Datorns lokala Git-status är inte tillgänglig från servern."
            return {k: v for k, v in info.items() if k not in {"flows", "research", "mandate"}}
        if field == "research":
            project = self.manager.get_project(short_text(identity, 64).lower())
            return {"källa": "Hermes · sparad research, länkar ej verifierade",
                    "post": project_context.research_note(project)}
        if field not in {"status", "beslut", "senaste"}:
            raise ValueError
        project = self.manager.get_project(short_text(identity, 100).lower())
        if field == "status":
            plan = project["approved_plan"]
            return {"status": safe_text(project["status"] or "")[:500] or None,
                    "godkänd_planversion": plan["version"] if plan else None}
        kind = "decision" if field == "beslut" else "progress"
        entry = next((item for item in reversed(project["entries"]) if item["kind"] == kind), None)
        return {"post": {"text": safe_text(entry["text"])[:700], "datum": entry["created_at"]}
                if entry else None}

    def prepare(self, project, version):
        with self.preparation_lock:
            self.manager.export_plan(project, version)
            latest = self.manager.get_plan(project)["version"]
            for task in self.tasks.list_tasks(project):
                if (task["status"] == "prepared" and not task["existing"]
                        and task["plan_version"] == version and task["reviewed_latest_version"] == latest):
                    return task
            return self.tasks.prepare(project, version)

    def workflow_status(self, project, identity=None):
        """One workflow, or the latest in the project, or the latest of all."""
        workflows = AgentWorkflows(self.tasks)
        if identity is None:
            projects = [project] if project else [item["id"] for item in self.manager.list_projects()]
            flows = [flow for item in projects for flow in workflows.list(item)]
            if not flows:
                return None
            latest = max(flows, key=lambda flow: flow["created_at"])
            project, identity = latest["project_id"], latest["id"]
        return {"projekt": project, **workflows.status(project, identity)}

    def recent_project(self):
        """The project the agents last worked in. "Kör testerna" without a name means that one."""
        flows = [flow for project in self.manager.list_projects() for flow in AgentWorkflows(self.tasks).list(project["id"])
                 if flow.get("started_at")]
        return max(flows, key=lambda flow: flow["started_at"])["project_id"] if flows else None

    def stop_agent_tasks(self, project):
        """Request a stop for every starting or running agent task in the project."""
        self.manager.get_project(project)  # Unknown projects are refused as ValueError.
        stopped = []
        for task in self.tasks.list_tasks(project):
            if task["status"] in {"starting", "running"}:
                self.tasks.request_stop(project, task["id"])
                stopped.append(task["id"])
        return stopped

    async def research_plan(self, speech, delegate, display):
        """Split only the user's completed request. Research cannot grant a write."""
        parts = re.split(r"\s+och\s+(?=implementera\b|bygg\b)", speech.strip(), maxsplit=1, flags=re.I)
        if len(parts) != 2 or not research_intent(parts[0]) or agent_task_limited(speech):
            return await delegate(speech)
        query, change = parts
        projects = await asyncio.to_thread(self.manager.list_projects)
        matches = [p for p in projects if re.search(rf"(?<![\w-]){re.escape(p['id'])}(?![\w-])", speech, re.I)]
        if (len(matches) != 1 or agent_work_intent(change) != "implementera"
                or not re.search(rf"(?<![\w-]){re.escape(matches[0]['id'])}(?![\w-])", query, re.I)):
            return {"status": "förtydliga", "fakta": "Ange ett registrerat projekt och en tydlig ändring."}
        project = matches[0]
        project_id = project["id"]
        plan = project.get("approved_plan")
        started = timestamp()
        # Two independent reads. Never send local repository information to the researcher.
        answer, observed = await asyncio.gather(delegate(query), asyncio.to_thread(
            project_context.overview, self.tasks, project_id))
        if answer.get("status") != "slutsvar":
            return answer
        if not plan or project["plan"]["version"] != plan["version"]:
            return {"status": "plan_saknas", "fakta": "Research klar. Godkänd aktuell plan saknas. Ingen kod startad."}
        evidence = answer.get("fakta")
        if (not isinstance(evidence, str) or not evidence.strip() or safe_text(evidence) != evidence
                or "enbart lokalt" in evidence or re.search(r"AIza[\w-]{30,}|PRIVATE KEY", evidence)):
            return {"status": "begränsad", "fakta": "Underlaget kan inte delas. Ingen kod startad."}
        current = await asyncio.to_thread(self.manager.get_plan, project_id)
        if current["version"] != plan["version"]:
            return {"status": "inaktuellt", "fakta": "Planen ändrades under undersökningen."}
        if observed["git"]["state"] == "observed" and observed["git"]["changes"]:
            return {"status": "inaktuellt", "fakta": "Arbetskopian innehåller ändringar. Kontrollera projektet."}
        args = {"projekt": project_id, "version": plan["version"], "beskrivning": change,
                "typ": "ändra" if observed["git"]["state"] == "observed" else "implementera",
                "uppfoljning": bool(re.search(r"\boch granska\b", change, re.I))}
        context = {"agent": "hermes", "mandate": "research", "question": query,
                   "summary": evidence[:1600], "start": started, "end": timestamp(),
                   "head": observed["git"].get("head"), "verified": False}
        single_step = not re.search(r"\boch (?:låt |be |granska|åtgärda|fixa|rätta)", change, re.I)
        authorized = bool((requested_review(change) or single_step) and direct_request(speech)
                          and not re.search(r"\b(?:om|eller|men|bara|endast|utan|annars|enbart|såvida)\b", query, re.I))
        return await self.prepare_workflow(args, display, authorized=authorized, research=context)

    async def prepare_workflow(self, arguments, display, authorized=False, research=None):
        projects = await asyncio.to_thread(self.registered_projects)
        project = resolve_project(short_text(arguments["projekt"], 100), projects)
        if project is None:
            return {"status": "okänt_projekt", "fakta": "Inget har startat. Projektet finns inte i JARVIS. Registrerade "
                    "projekt: " + ", ".join(safe_text(name) for _, name in projects) + ". Fråga vilket som menas."}
        arguments = {**arguments, "projekt": project}
        saved = await asyncio.to_thread(self.manager.get_project, project)
        version = arguments.get("version")
        if version is None or authorized:
            # The model does not choose the version: only the current approved plan can start work.
            if not saved["approved_plan"]:
                return {"status": "plan_saknas", "projekt": project, "fakta": MISSING_PLAN.format(saved["name"])}
            version = saved["approved_plan"]["version"]
        follow_up = arguments.get("uppfoljning", False)
        agent = arguments.get("agent", "auto")
        if type(version) is not int or version < 1 or type(follow_up) is not bool or agent not in {"auto", "codex", "claude"}:
            raise ValueError
        description = short_text(arguments["beskrivning"], 2000) if arguments.get("beskrivning") else ""
        if codex_work(arguments["typ"], description) != arguments["typ"]:
            arguments, agent = {**arguments, "typ": "ändra"}, "auto"
        scope = requested_review(description) if authorized or research else None
        kind = short_text(arguments["typ"], 20)
        if scope:
            follow_up = True
            if authorized and not research:
                projects = await asyncio.to_thread(self.manager.list_projects)
                mentioned = [p["id"] for p in projects if mentions(description, p["id"])]
                authorized = mentioned in ([], [project]) and voice_matches(description, arguments, project)
        if kind == "implementera" and description and (self.tasks.projects_dir / project).is_dir():
            kind = "ändra"  # The project folder exists, so the work continues in it.
        if authorized and agent == "auto":
            # The words "låt Claude granska" name the reviewer, not who writes the code.
            agent = "claude" if kind in {"felsöka", "granska"} else "codex"
        try:
            prepared = await asyncio.to_thread(
                AgentWorkflows(self.tasks).prepare, project, version, kind,
                None if agent == "auto" else agent, follow_up, description, research=research, review_scope=scope)
        except ValueError as error:
            if "Hermes" in str(error) or "Claude Code" in str(error) or "Codex" in str(error):
                return {"status": "annat_val", "fakta": str(error)}
            return {"status": "hinder", "projekt": project, "fakta": obstacle(error)}
        workflow_id = prepared["workflow"]["id"]
        workflow = prepared["workflow"]
        target = self.tasks.projects_dir / project
        # A review only reads, so words in the plan about publishing or firmware do not limit it.
        read_only = workflow["steps"] == ["claude:granska"]
        if (authorized and str(target) == workflow["target"] and not target.is_symlink()
                and self.manager.get_plan(project)["version"] == version
                and (read_only or not agent_task_limited(plan_work(saved["approved_plan"]["content"])))
                and (len(workflow["steps"]) == 1 or (scope and workflow["mandate"]["checks"]))):
            # The user's own explicit request is the start approval, as the Godkänn button would be.
            try:
                await display({"event": "router_result", "text": shown_workflow(
                    workflow, saved["name"], "Startar på din begäran.")})
                await asyncio.to_thread(start_workflow, self.tasks, project, workflow_id, VOICE_APPROVAL_NOTE)
            except ValueError as error:
                reason = obstacle(error)
                return {"status": "flöde_förberett", "projekt": project, "flode": workflow_id,
                        "fakta": "Flödet är förberett men kunde inte starta direkt: " + reason
                                 + " Det väntar på agentsidan."}
            if workflow["steps"] == ["codex:testa"]:
                return {"status": "startat", "projekt": project, "flode": workflow_id,
                        "fakta": f"Testerna i {saved['name']} körs nu i bakgrunden. "
                                 + ("Inget ändras, du får bara veta vad som faller."
                                    if test_request(description, projects) == REPORT else
                                    "Faller något rättar Codex det och testar igen.")}
            return {"status": "startat", "projekt": project, "flode": workflow_id,
                    "fakta": (("Codex" if workflow["steps"][0].startswith("codex:") else "Claude Code")
                              + " arbetar nu i bakgrunden"
                              + (", och därefter granskar Claude Code resultatet" if "claude:granska" in workflow["steps"][1:] else "")
                              + (". Det förra försökets osparade ändringar är undanlagda i Git" if workflow.get("set_aside") else "")
                              + ". Det syns på agentsidan. Inget pushas, publiceras eller raderas.")}
        await display({"event": "router_result", "text": shown_workflow(
            workflow, saved["name"], "Väntar på ditt godkännande på agentsidan.")})
        return {"status": "flöde_förberett", "projekt": project, "flode": prepared["workflow"]["id"],
                "fakta": prepared["workflow"]["reason"] + " Inget har startats. Flödet visas i JARVIS och "
                         "startar först efter ditt uttryckliga godkännande."}

    def read_notices(self, source, scope, preferred):
        inbox = collect_codex_notifications(self.tasks)
        notices = []
        for entry in inbox.for_voice(source, scope, preferred):
            result = entry["result"]
            if entry["source"] == "codex":
                try:
                    task = self.tasks.status(entry["project"], entry["task"])
                except ValueError:
                    task = None
                notice = notice_for(task) if task and task["status"] == entry["state"] else None
                result = notice[1] if notice else result
            # The morning brief holds the calendar and the news with sources, so it may be longer.
            if entry["source"] in {"agent", "codex", "hermes"}:
                result = without_code(result)
            clean = public_snippet(result, 6000 if entry["source"] == "dagsbrief" else 1400)
            notices.append({
                "id": entry["id"], "källa": entry["source"], "status": entry["state"],
                "datum": entry["created_at"], "resultat": clean or None,
            })
        return {"status": "klart" if notices else "inga_notiser", "notiser": notices}

    async def run(self, name, arguments, display, delegate=None, preferred_notice=None,
                  authorized_nexus=None, authorized_fuel=None, authorized_personal=None, authorized_agent=False,
                  authorized_research=False):
        if not isinstance(arguments, dict):
            return {"status": "ogiltiga_parametrar"}
        if name in FUEL_TOOLS:
            return await self.fuel.run(name, arguments, authorized_fuel)
        if name in PERSONAL_TOOLS:
            return await asyncio.to_thread(self.personal.run_sync, name, arguments, authorized_personal)
        try:
            if name == "aktuella_fakta" and matches(arguments, ("sökfras",), ("källadress",)):
                query = short_text(arguments["sökfras"], 180)
                address = short_text(arguments["källadress"], 500) if "källadress" in arguments else None
                # The hits are shown behind the answer's own "Källor" button (see LiveTools), never as text in the call.
                return await self.search.search(query, address) if address else await self.search.search(query)
            if name == "leta_vidare" and matches(arguments, ("fråga",)):
                return await self.desk.find(short_text(arguments["fråga"], MAX_QUESTION))
            if name == "las_notiser" and matches(arguments, ("urval",), ("källa",)):
                source, scope = arguments.get("källa", "alla"), arguments["urval"]
                if source not in NOTICE_SOURCES or scope not in ("senaste", "senaste_flera", "olästa", "färdiga"):
                    raise ValueError
                return await asyncio.to_thread(self.read_notices, source, scope, preferred_notice)
            if name == "nexus" and matches(arguments, ("action",)):
                action = short_text(arguments["action"], 30)
                if action in CONTROL_ACTIONS and authorized_nexus != action:
                    return {"status": "förtydliga", "fakta": "Jag behöver ett tydligt kommando för enheten."}
                return await self.nexus.run(action, display)
            if name == "direktkommando" and matches(arguments, ("fält",)):
                field = short_text(arguments["fält"], 20)
                if field not in DIRECT:
                    raise ValueError
                return {"status": "klart", "fakta": await self.direct_fact(field)}
            if name == "direktkommando" and matches(arguments, ("fras",)):
                facts = await self.direct(short_text(arguments["fras"], 200))
                return {"status": "klart", "fakta": facts} if facts else {"status": "förtydliga"}
            if name == "projektfakta" and arguments.get("fält") == "studiepass" and "minuter" in arguments:
                advice = await asyncio.to_thread(project_context.study, self.tasks,
                                                  self.personal.calendar, arguments["minuter"])
                return {"status": "klart", "fakta": advice}
            if name == "projektfakta" and matches(arguments, ("fält",), ("projekt",)):
                result = await asyncio.to_thread(
                    self.project_facts, short_text(arguments["fält"], 20), arguments.get("projekt"))
                return {"status": "klart", "fakta": result}
            if name == "hermes_forslag" and matches(arguments, ("uppgift",)):
                text = short_text(arguments["uppgift"], 2000)
                if delegate and authorized_research and research_intent(text):
                    return await self.research_plan(text, delegate, display)
                if delegate:
                    return await delegate(text)
                await display({"event": "hermes_review", "text": text})
                return {"status": "väntar_på_granskning", "fakta": "Uppgiften visas för granskning i textläget."}
            if name == "forbered_codex" and matches(arguments, ("projekt", "version")):
                project = short_text(arguments["projekt"], 100).lower()
                version = arguments["version"]
                if type(version) is not int or version < 1:
                    raise ValueError
                task = await asyncio.to_thread(self.prepare, project, version)
                await display({"event": "router_result", "text": (
                    f"Uppdrag {task['id']} · planversion {version}\nMålmapp: {task['target']}\n\n{without_code(task['prompt'])}"
                )})
                return {"status": "förberett", "projekt": project, "uppdrag": task["id"],
                        "fakta": "Instruktion och målmapp visas i JARVIS. Codex har inte startats."}
            if name == "forbered_agentflode" and matches(arguments, ("projekt", "typ"),
                                                          ("version", "agent", "uppfoljning", "beskrivning")):
                return await self.prepare_workflow(arguments, display, authorized_agent is True)
            if name == "agentflode_status" and matches(arguments, (), ("projekt", "flode")):
                project = short_text(arguments["projekt"], 100).lower() if arguments.get("projekt") else None
                identity = short_text(arguments["flode"], 32) if arguments.get("flode") else None
                if identity and (not project or not re.fullmatch("[a-f0-9]{32}", identity)):
                    raise ValueError
                status = await asyncio.to_thread(self.workflow_status, project, identity)
                if status is None:
                    return {"status": "inget_uppdrag", "fakta": "Inget agentuppdrag finns sparat."}
                return {"status": "status_hämtad",
                        "fakta": {**status, "sammanfattning": without_code(status.get("sammanfattning")) or None}}
            if name == "stoppa_agentuppdrag" and matches(arguments, ("projekt",)):
                project = short_text(arguments["projekt"], 100).lower()
                stopped = await asyncio.to_thread(self.stop_agent_tasks, project)
                if not stopped:
                    return {"status": "inget_aktivt", "fakta": "Inget agentuppdrag pågår i det projektet."}
                return {"status": "stoppas", "uppdrag": stopped,
                        "fakta": "Agenten stoppas inom några sekunder. Inga fler steg startas."}
            if name in {"codex_status", "bevaka_codex"} and matches(arguments, ("projekt", "uppdrag")):
                project = short_text(arguments["projekt"], 100).lower()
                identity = short_text(arguments["uppdrag"], 32)
                if not re.fullmatch("[a-f0-9]{32}", identity):
                    raise ValueError
                task = await asyncio.to_thread(self.tasks.status, project, identity)
                if name == "bevaka_codex":
                    return {"status": "bevakas", "projekt": project, "uppdrag": identity,
                            "uppdragsstatus": task["status"]}
                notice = notice_for(task)
                if notice:
                    await display({"event": "router_result", "text": f"{without_code(notice[1])}\n{DETAILS}"})
                return {"status": "status_hämtad", "uppdragsstatus": task["status"],
                        "fakta": notice[1] if notice else None}
        except ValueError:
            return {"status": "nekat", "fakta": "Inget har startat eller ändrats. Uppgifterna i anropet stämmer inte med "
                                                "sparade projekt och uppdrag."}
        return {"status": "otillåtet_anrop"}
