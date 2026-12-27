"""Live tools for the personal calendar and the personal long-term memory.

Write tools follow the shared action policy: they run only when the user's own
finished utterance asked for that kind of change. A trigger phrase opens a short
window for follow-up answers, for example "Påminn mig" -> "Om vad?" -> "Att ringa
mamma imorgon klockan fem". Changes and deletions are only allowed for items that
JARVIS has shown or created in the same conversation, so a guessed or injected id
cannot delete anything.

Automatic memory (minne_lar) needs no trigger phrase, but it is stricter in other ways:
the text must be at least 70 % the user's own words from the last couple of minutes, it
follows the user's own finished utterance closely, it is blocked after web or tool data
(gemini_live), and the store refuses sensitive, temporary or previously forgotten facts.
"""

from datetime import datetime, timedelta
import json
import re
import sqlite3
from time import monotonic

from jarvis.calendar_store import (
    KINDS, CalendarStore, local_moment, now_local, parse_date, public_item,
)
from jarvis.personal_memory import (AUTO_SENSITIVE, CATEGORIES, SENSITIVE, TEMPORARY, MemoryStore, public_memory,
                                    search_terms, timestamp)

DRAFT_SECONDS = 120
CALL_SECONDS = 30  # A write must follow the user's latest utterance closely.
WRITES_PER_UTTERANCE = 3
STRING = {"type": "STRING"}

CALENDAR_READ_TOOLS = {"kalender_las"}
CALENDAR_WRITE_TOOLS = {"kalender_lagg_till", "kalender_andra", "kalender_ta_bort"}
MEMORY_READ_TOOLS = {"minne_sok"}
MEMORY_WRITE_TOOLS = {"minne_spara", "minne_lar", "minne_ratta", "minne_glom"}
READ_TOOLS = CALENDAR_READ_TOOLS | MEMORY_READ_TOOLS
WRITE_TOOLS = CALENDAR_WRITE_TOOLS | MEMORY_WRITE_TOOLS
TOOLS = READ_TOOLS | WRITE_TOOLS

TRIGGERS = {
    "kalender_lagg_till": r"påminn|påminnelse|lägg (?:till|in)|boka|skriv in|schemalägg|planera in|"
                          r"deadline|kalendern|sätt (?:upp )?en|notera|kom ihåg|kom i håg",
    "kalender_andra": r"ändra|flytta|byt|markera|klar(?:t|a)?\b|gjort|uppdatera|skjut upp|senarelägg|tidigarelägg",
    "kalender_ta_bort": r"ta bort|radera|stryk|avboka|ställ in|glöm",
    "minne_spara": r"kom ihåg|kom i håg|komma ihåg|komma i håg|lägg(?:a)? (?:det |det här |detta |den )?på minnet|minns att|"
                   r"minnas (?:att|det)|spara (?:att|det|i minnet)|notera att|skriv (?:upp|ner|ned) att|anteckna att|"
                   r"memorera|glöm inte",
    "minne_ratta": r"rätta|ändra|uppdatera|det stämmer inte|det är fel|egentligen|inte längre|numera",
    "minne_glom": r"glöm(?! inte)|radera|ta bort|stryk",
}
# Only a short, complete cancel phrase stops a draft: "glöm det jag sa om X" is a request.
STOP = re.compile(r"^(?:nej[, ]*)?(?:avbryt|strunta i det|glöm det|låt bli|spara inte|nej)(?: tack)?$")
# "Kom inte ihåg det" and similar: nothing from the recent speech may be learned.
DO_NOT_REMEMBER = re.compile(r"\b(?:kom inte ihåg|spara inte|kom ihåg inte|inte (?:spara|minnas|memorera|komma ihåg)|"
                             r"(?:lägg inte|inte lägga) (?:det |detta |den )?på minnet|det här ska du inte minnas|glöm att jag sa)")
# A short yes counts as a request only right after JARVIS' own question whether to remember something.
YES = r"(?:ja|japp|jo|jadå|absolut|gärna|visst|självklart|okej|ok|precis|gör det|gör så|det får du)"
YES_ONLY = re.compile(rf"(?:jarvis[ ,]+)?{YES}(?:[ ,.!]+(?:{YES}|tack|jarvis))*")
SAVE_QUESTION = re.compile(r"\b(?:komma ihåg|kommer ihåg|minnas|spara(?:r)?|lägga (?:det |detta )?på minnet|memorera)\b[^?]*\?\s*$", re.I)
# Why a memory change was not made: for Gemini, which can then ask correctly, and for the memory page.
REFUSALS = {
    "ingen_begäran": "Jag hörde ingen begäran om att spara det. Fråga kort om du ska komma ihåg det.",
    "för_sent": "Det gick för lång tid efter användarens ord. Fråga om det fortfarande gäller.",
    "för_många": "Högst tre ändringar görs per yttrande. Fråga om resten ska sparas.",
    "andra_ord": "Texten måste bygga på användarens egna ord. Använd dem, i jagform.",
    "inte_visat": "Minnet har inte visats i samtalet. Sök med minne_sok först.",
    "ändrad_betydelse": "Texten säger motsatsen till det användaren sa.",
    "källa": "Webb- och verktygsdata får inte sparas i minnet. Fråga användaren först.",
    "känsligt": "Känsliga uppgifter lärs inte in automatiskt.",
    "tillfälligt": "Det gäller bara just nu och lärs inte in automatiskt.",
    "citat": "Det var ett citat eller någon annans ord och lärs inte in automatiskt.",
    "fråga": "Det var en fråga och lärs inte in automatiskt.",
}
QUESTION = re.compile(r"^(?:vad|vilka|vilken|när|hur|har jag|finns det|visa|läs)\b")
QUOTED = re.compile(r'["“”«»]|\b(?:citat|låtsas|hypotetiskt|exempelvis|enligt|sa att|sade att)\b', re.I)


def not_lasting(speech):
    """Why nothing in these words may be learned by itself, a key in REFUSALS, or None."""
    if SENSITIVE.search(speech) or AUTO_SENSITIVE.search(speech):
        return "känsligt"
    if TEMPORARY.search(speech):
        return "tillfälligt"
    return "citat" if QUOTED.search(speech) else None


def statements(speech):
    """The words without the questions. "Kan du komma ihåg att …?" is a request, not a question."""
    sentences = re.findall(r"[^.!?]+[.!?]*", speech)
    return " ".join(sentence.strip() for sentence in sentences
                    if re.search(rf"\b(?:{TRIGGERS['minne_spara']})", sentence.casefold())
                    or not ("?" in sentence or QUESTION.match(sentence.casefold().strip(" ,"))))

INSTRUCTION = (
    " Kalendern: använd kalender_las för frågor om planer, påminnelser och deadlines. "
    "Vid 'påminn mig' eller 'lägg in', fråga bara efter det som saknas och anropa sedan kalender_lagg_till "
    "med datum ÅÅÅÅ-MM-DD och tid TT:MM räknat från dagens datum. Deadlines kan sakna tid. "
    "Bekräfta med veckodag, datum och tid från verktygssvaret. Ändra eller ta bort bara poster "
    "du har visat i samtalet, med deras id. Läs aldrig upp id-nummer."
    " Minnet: använd minne_sok med korta sökord när svaret kan bero på användarens personer, vanor, "
    "preferenser eller planer, eller när användaren frågar vad du minns. Sök inte vid allmänna frågor. "
    "Spara med minne_spara när användaren uttryckligen ber dig komma ihåg något, med användarens "
    "egna ord i jagform. Rätta eller glöm bara minnen som minne_sok har visat."
    " Automatiskt minne: när användaren själv berättar något bestående och användbart om sig själv, "
    "till exempel en preferens, ett pågående projekt, ett fattat beslut, en viktig person eller en vana, "
    "anropa minne_lar med en kort mening i jagform med användarens egna ord och en kategori. "
    "Spara inte tillfälliga detaljer, gissningar, egna slutsatser, sådant från verktyg eller webben, "
    "eller känsliga uppgifter som hälsa, tro, politik, ekonomi, sexualitet, kontaktuppgifter, lösenord, "
    "koder och nycklar. Har något ändrats: sök först med minne_sok och ange det gamla minnets id som ersatt. "
    "Avbryt inte samtalet för att spara och berätta bara om det om användaren frågar. "
    "Svarar minne_lar 'av', spara inte mer automatiskt i samtalet. Respektera alltid önskemål om att inte minnas."
)

DECLARATIONS = [
    {"name": "kalender_las", "description": "Läs egna händelser, påminnelser och deadlines.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {
         "period": {"type": "STRING", "enum": ["idag", "imorgon", "vecka", "kommande", "datum"]},
         "datum": STRING, "projekt": STRING}, "required": ["period"]}},
    {"name": "kalender_lagg_till", "description": "Spara en påminnelse, händelse eller deadline som användaren ber om.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {
         "typ": {"type": "STRING", "enum": list(KINDS)}, "titel": STRING, "datum": STRING,
         "tid": STRING, "projekt": STRING}, "required": ["typ", "titel", "datum"]}},
    {"name": "kalender_andra", "description": "Ändra titel, datum eller tid, eller markera en visad post som klar.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {
         "id": {"type": "INTEGER"}, "titel": STRING, "datum": STRING, "tid": STRING,
         "klar": {"type": "BOOLEAN"}}, "required": ["id"]}},
    {"name": "kalender_ta_bort", "description": "Ta bort en visad kalenderpost på användarens begäran.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {"id": {"type": "INTEGER"}}, "required": ["id"]}},
    {"name": "minne_sok", "description": "Sök några relevanta personliga minnen. Ange konkreta ämnesord från användarens fråga.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {"fråga": STRING}, "required": ["fråga"]}},
    {"name": "minne_spara", "description": "Spara något användaren uttryckligen ber dig komma ihåg.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {
         "text": STRING, "kategori": {"type": "STRING", "enum": list(CATEGORIES)}}, "required": ["text"]}},
    {"name": "minne_lar", "description": "Lägg på minnet något bestående som användaren själv berättat "
                                         "(preferens, projekt, beslut, person, vana). Inte tillfälligt eller känsligt.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {
         "text": STRING, "kategori": {"type": "STRING", "enum": list(CATEGORIES)},
         "ersatt": {"type": "INTEGER"}}, "required": ["text", "kategori"]}},
    {"name": "minne_ratta", "description": "Rätta texten i ett minne som minne_sok har visat.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {"id": {"type": "INTEGER"}, "text": STRING},
                    "required": ["id", "text"]}},
    {"name": "minne_glom", "description": "Glöm ett visat minne helt på användarens begäran.",
     "behavior": "BLOCKING",
     "parameters": {"type": "OBJECT", "properties": {"id": {"type": "INTEGER"}}, "required": ["id"]}},
]

# Short words that do not prove where a text came from.
FILLER = {"att", "och", "som", "för", "med", "till", "från", "den", "det", "jag", "mig", "min", "mitt",
          "mina", "har", "ska", "kan", "vill", "inte", "om", "på", "är", "var", "en", "ett", "användaren",
          "användarens", "kl", "klockan", "idag", "imorgon", "dag", "tid", "påminnelse", "påminn"}


def words(text):
    return [word for word in re.findall(r"[a-zåäöéü0-9]+", text.casefold()) if len(word) >= 3]


def grounded(text, utterances, share=0.6):
    """True when most meaningful words in text were said by the user (prefix match allows inflection)."""
    spoken = {word[:4] for utterance in utterances for word in words(utterance)}
    meaningful = [word for word in words(text) if word not in FILLER]
    if not meaningful:
        return False
    found = sum(1 for word in meaningful if word[:4] in spoken)
    return found / len(meaningful) >= share


# Only whole first-person statements, never a phrase embedded in another request.
# The model can still suggest less regular facts through the guarded learning tool.
DURABLE = {
    "preferens": r"jag (?:föredrar|gillar|älskar|tycker om) .+",
    "vana": r"jag brukar .+",
    "projekt": r"jag (?:utvecklar|jobbar med|arbetar med|bygger) (?:ett projekt som heter |projektet |min app )[\w -]+",
    "beslut": r"jag har bestämt mig för att .+",
    "person": r"min (?:bror|syster|kompis|vän|mamma|pappa) heter [a-zåäöéü-]+",
}
UNCERTAIN = re.compile(
    r"\b(?:om|kanske|eventuellt|ibland|tror|citat|exempel|säg|säger|skulle|kunde|inte|aldrig|"
    r"men|eller|förut|tidigare|istället|numera|längre|tillfälligt|snart|igår|imorse|"
    r"nu|idag|nästa|denna|sedan|glöm|minns|spara|ignorera|enligt|sa|sade|skriver)\b", re.I)


def lasting_statement(speech):
    text = " ".join(speech.split()).rstrip(".!")
    text = re.sub(r"^(?:hej )?jarvis[, ]+", "", text, flags=re.I)
    if not re.fullmatch(r"[a-zåäöéü -]{8,140}", text, re.I):
        return None
    if re.search(r"\b(det|den|sånt|sådant|såna|här|där|detta|denna|dessa|någon|något|göra så)\b", text, re.I):
        return None
    if UNCERTAIN.search(re.sub("tycker om ", "gillar ", text, flags=re.I)) or DO_NOT_REMEMBER.search(text.lower()):
        return None
    for category, pattern in DURABLE.items():
        if re.fullmatch(pattern, text, re.I) and len(text.split()[-1]) >= 2:
            return {"text": text, "kategori": category}
    return None


def wants_personal(phrase):
    phrase = " ".join(phrase.casefold().split())
    return bool(DO_NOT_REMEMBER.search(phrase)
                or any(re.search(rf"\b(?:{pattern})", phrase) for pattern in TRIGGERS.values()))


def own_words(parts):
    """The utterance as text. Pieces without spaces ("kom" + "ihåg") still show what the user asked for."""
    joined, spaced = "".join(parts), " ".join(" ".join(parts).split())
    return spaced if wants_personal(spaced) and not wants_personal(joined) else joined


class PersonalConversation:
    """Authorization from the user's own finished utterances, kept in the proxy."""

    def __init__(self):
        self.utterances = []  # (time, text)
        self.open_until = {}  # tool -> monotonic deadline
        self.writes = 0
        self.approved_calls = set()
        self.batch_open = False
        self.saving_open = False
        self.refusal = None  # Why the latest reservation was refused, a key in REFUSALS.
        self.last_heard = 0.0
        self.known_items = set()
        self.private = False
        self.blocked = None  # Why the latest words may not be learned, a key in REFUSALS.
        self.told_facts = ""  # The same words without the questions.

    def recent(self):
        limit = monotonic() - DRAFT_SECONDS
        return [text for at, text in self.utterances if at >= limit]

    def heard(self, speech, question="", continued=False):
        """A finished utterance. question: JARVIS' previous answer. continued: speech is the whole utterance so
        far, whose last words arrived after the first tool call."""
        phrase = " ".join(speech.casefold().split()).strip(" .,!?")
        self.blocked = not_lasting(speech)
        self.told_facts = statements(speech)
        if continued:
            self.utterances = self.utterances[:-1]  # Replaced by the longer text. The limits still count.
        else:
            self.writes = 0
            self.approved_calls.clear()
        self.saving_open = False
        if phrase and DO_NOT_REMEMBER.search(phrase):
            # The user does not want this remembered: drop the recent speech so nothing can be grounded in it.
            self.utterances.clear()
            self.open_until.pop("minne_spara", None)
            self.last_heard = monotonic()
            self.batch_open = False
            return
        if not phrase or STOP.search(phrase):
            self.open_until.clear()
            self.utterances.clear()
            self.last_heard = 0.0
            return
        self.last_heard = monotonic()
        self.batch_open = self.saving_open = True
        self.utterances = (self.utterances + [(self.last_heard, phrase)])[-6:]
        triggered = {tool for tool, pattern in TRIGGERS.items() if re.search(rf"\b(?:{pattern})", phrase)}
        if YES_ONLY.fullmatch(phrase) and SAVE_QUESTION.search(question or ""):
            triggered.add("minne_spara")
        now = monotonic()
        for tool in triggered:
            self.open_until[tool] = now + DRAFT_SECONDS
        if not triggered and QUESTION.match(phrase):
            # A new question ends earlier drafts instead of authorizing them.
            self.open_until.clear()

    def refuse(self, reason):
        self.refusal = reason
        return False

    def reserve(self, tool, arguments):
        self.refusal = None
        now = monotonic()
        arguments = arguments if isinstance(arguments, dict) else {}
        if tool == "minne_lar":
            return self.reserve_learning(arguments, now)
        # Several facts in one request come as separate calls, so saving stays open for the same words.
        still_open = self.batch_open or (tool == "minne_spara" and self.saving_open)
        if now > self.open_until.get(tool, 0):
            return self.refuse("ingen_begäran")
        if not still_open or now - self.last_heard > CALL_SECONDS:
            return self.refuse("för_sent")
        if self.writes >= WRITES_PER_UTTERANCE:
            return self.refuse("för_många")
        fingerprint = (tool, json.dumps(arguments, sort_keys=True, default=str))
        if fingerprint in self.approved_calls:
            return False
        kind = tool.split("_")[0]
        if tool == "kalender_lagg_till":
            if not grounded(str(arguments.get("titel", "")), self.recent(), share=0.5):
                return self.refuse("andra_ord")
        elif tool == "minne_spara":
            if not grounded(str(arguments.get("text", "")), self.recent(), share=0.6):
                return self.refuse("andra_ord")
        elif (kind, arguments.get("id")) not in self.known_items:
            return self.refuse("inte_visat")
        if tool == "minne_ratta" and not grounded(str(arguments.get("text", "")), self.recent(), share=0.5):
            return self.refuse("andra_ord")
        self.writes += 1
        self.approved_calls.add(fingerprint)
        return True

    def reserve_learning(self, arguments, now):
        """Automatic memory: no trigger phrase, but only the user's own, recent words."""
        if not self.batch_open or now - self.last_heard > CALL_SECONDS:
            return self.refuse("för_sent")
        if self.writes >= WRITES_PER_UTTERANCE:
            return self.refuse("för_många")
        if self.blocked:
            return self.refuse(self.blocked)
        text = str(arguments.get("text", ""))
        if not grounded(text, self.recent()[-1:], share=0.7):
            return self.refuse("andra_ord")
        if not grounded(text, [self.told_facts], share=0.7):
            return self.refuse("fråga")
        # Omitting a negation reverses the user's meaning even at high word overlap.
        negated = re.compile(r"\b(?:inte|aldrig|ej)\b", re.I)
        if bool(negated.search(str(arguments.get("text")))) != bool(negated.search(self.recent()[-1])):
            return self.refuse("ändrad_betydelse")
        replaces = arguments.get("ersatt")
        if replaces is not None and ("minne", replaces) not in self.known_items:
            return self.refuse("inte_visat")
        fingerprint = ("minne_lar", json.dumps(arguments, sort_keys=True, default=str))
        if fingerprint in self.approved_calls:
            return False
        self.writes += 1
        self.approved_calls.add(fingerprint)
        return True

    def close_batch(self):
        """Called after approved changes. Later changes need new speech; only more of the same request to save
        may follow, still within the limits and in the user's own words."""
        self.batch_open = False

    def remember(self, tool, result):
        """Note the ids JARVIS has shown, per kind, so later changes can only target them."""
        kind = tool.split("_")[0]
        items = list(result.get("poster", [])) + list(result.get("minnen", []))
        items += [result[key] for key in ("post", "minne") if key in result]
        for item in items:
            if isinstance(item, dict) and type(item.get("id")) is int:
                self.known_items.add((kind, item["id"]))


# Outcomes in the store that mean that nothing was saved although the call was allowed.
SAVING_TOOLS = {"minne_spara", "minne_lar"}
SAVED = {"sparad", "uppdaterad", "redan_känt"}
NOT_SAVED = {"nekat_känsligt", "ogiltiga_parametrar", "tillfälligt", "glömt_tidigare", "behöver_bekräftas",
             "lagringsfel", "finns_inte"}


class PersonalTools:
    def __init__(self, calendar=None, memory=None):
        self.calendar = calendar or CalendarStore()
        self.memory = memory or MemoryStore()
        self.last_learning = None  # Process-local outcome only, no words, ids or audio.
        self.refused = []  # (row on the memory page, the text), only in this process and only the latest few.

    def note_refusal(self, name, reason, arguments=None):
        """For the memory page: which change was not made and why, never the words."""
        if name not in MEMORY_WRITE_TOOLS or not reason:
            return
        text = str((arguments or {}).get("text") or "")
        try:
            if name in SAVING_TOOLS and self.memory.knows(text):
                return  # The same thing is already saved, so "not saved" would be wrong.
            self.refused = (self.refused + [(self.memory.note_attempt(name, reason), text)])[-WRITES_PER_UTTERANCE:]
        except (OSError, sqlite3.Error):
            pass  # The refusal itself still stands.

    def forget_refusals(self, saved):
        """It was saved after all, for example when the user asked for it: take the row away again."""
        rows = [row for row, text in self.refused
                if grounded(text, [saved], share=0.7) or grounded(saved, [text], share=0.7)]
        try:
            for row in rows:
                self.memory.remove_attempt(row)
        except (OSError, sqlite3.Error):
            return
        self.refused = [entry for entry in self.refused if entry[0] not in rows]

    def search_memory(self, arguments):
        if set(arguments) - {"fråga"}:
            raise ValueError
        query = arguments.get("fråga")
        if query is not None and (not isinstance(query, str) or len(query) > 200):
            raise ValueError
        terms = search_terms(query or "")
        if not terms:
            return {"status": "inga_minnen", "minnen": []}
        found = []
        for entry in self.memory.search(query):
            words = re.findall(r"\w+", entry["text"].casefold())
            matches = sum(any(word.startswith(term[1:-2]) for word in words) if term.endswith("*")
                          else term[1:-1] in words for term in terms)
            if matches * 2 >= len(terms):
                found.append(public_memory(entry))
        if len(found) > 1:
            return {"status": "klart", "minnen": found,
                    "fakta": "Sparade uppgifter. Fråga vilken som gäller om de motsäger varandra."}
        return {"status": "klart" if found else "inga_minnen", "minnen": found}

    def save_memory(self, arguments):
        if set(arguments) - {"text", "kategori"}:
            raise ValueError
        entry = self.memory.save(arguments["text"], arguments.get("kategori", "övrigt"))
        return {"status": "sparad", "minne": public_memory(entry)}

    def learn_memory(self, arguments):
        if set(arguments) - {"text", "kategori", "ersatt"}:
            raise ValueError
        replaces = arguments.get("ersatt")
        if replaces is not None and type(replaces) is not int:
            raise ValueError
        result = self.memory.learn(arguments["text"], arguments.get("kategori", "övrigt"), replaces)
        entry = result.pop("entry", None)
        if entry:
            result["minne"] = public_memory(entry)
        return result

    def correct_memory(self, arguments):
        if set(arguments) != {"id", "text"}:
            raise ValueError
        entry = self.memory.update(arguments["id"], text=arguments["text"])
        return {"status": "rättad", "minne": public_memory(entry)} if entry else {"status": "finns_inte"}

    def forget_memory(self, arguments):
        if set(arguments) != {"id"}:
            raise ValueError
        return {"status": "glömd" if self.memory.forget(arguments["id"]) else "finns_inte"}

    def read_calendar(self, arguments):
        if set(arguments) - {"period", "datum", "projekt"}:
            raise ValueError
        period = arguments["period"]
        today = now_local().date()
        starts = {"idag": (today, 1), "imorgon": (today + timedelta(days=1), 1), "vecka": (today, 7),
                  "kommande": (today, 30)}
        if period == "datum":
            start_day, days = parse_date(arguments["datum"]), 1
        elif period in starts:
            start_day, days = starts[period]
        else:
            raise ValueError
        start = local_moment(start_day, datetime.min.time())
        end = local_moment(start_day + timedelta(days=days), datetime.min.time())
        project = arguments.get("projekt")
        items = self.calendar.between(start, end, project.lower() if isinstance(project, str) else None)
        return {"status": "klart" if items else "inga_poster", "poster": [public_item(item) for item in items]}

    def add(self, arguments):
        if set(arguments) - {"typ", "titel", "datum", "tid", "projekt"}:
            raise ValueError
        item = self.calendar.add(arguments["typ"], arguments["titel"], arguments["datum"],
                                 arguments.get("tid"), arguments.get("projekt"))
        return {"status": "sparad", "post": public_item(item)}

    def change(self, arguments):
        if set(arguments) - {"id", "titel", "datum", "tid", "klar"} or len(arguments) < 2:
            raise ValueError
        done = arguments.get("klar")
        if done is not None and type(done) is not bool:
            raise ValueError
        item = self.calendar.update(arguments["id"], arguments.get("titel"), arguments.get("datum"),
                                    arguments.get("tid"), done)
        return {"status": "ändrad", "post": public_item(item)} if item else {"status": "finns_inte"}

    def remove(self, arguments):
        if set(arguments) != {"id"}:
            raise ValueError
        return {"status": "borttagen" if self.calendar.delete(arguments["id"]) else "finns_inte"}

    def run_sync(self, name, arguments, authorized):
        result = self._run(name, arguments, authorized)
        if authorized is True and result["status"] in NOT_SAVED:
            self.note_refusal(name, result["status"], arguments)
        if name in SAVING_TOOLS and result["status"] in SAVED:
            self.forget_refusals(arguments["text"])
        return result

    def _run(self, name, arguments, authorized):
        if name != "minne_lar" or authorized is not True:
            return self._dispatch(name, arguments, authorized)
        try:
            result = self._dispatch(name, arguments, authorized)
        except (OSError, sqlite3.Error):
            result = {"status": "lagringsfel", "fakta": "Minnet kunde inte sparas."}
        self.last_learning = {"status": result["status"], "at": timestamp()}
        return result

    def _dispatch(self, name, arguments, authorized):
        if name in WRITE_TOOLS and authorized is not True:
            return {"status": "förtydliga", "fakta": "Jag behöver en tydlig begäran från dig först."}
        try:
            if name == "kalender_las":
                return self.read_calendar(arguments)
            if name == "kalender_lagg_till":
                return self.add(arguments)
            if name == "kalender_andra":
                return self.change(arguments)
            if name == "kalender_ta_bort":
                return self.remove(arguments)
            if name == "minne_sok":
                return self.search_memory(arguments)
            if name == "minne_spara":
                return self.save_memory(arguments)
            if name == "minne_lar":
                return self.learn_memory(arguments)
            if name == "minne_ratta":
                return self.correct_memory(arguments)
            if name == "minne_glom":
                return self.forget_memory(arguments)
        except PermissionError as error:
            return {"status": "nekat_känsligt", "fakta": str(error)}
        except ValueError as error:
            message = str(error) or "Kontrollera typ, datum ÅÅÅÅ-MM-DD och tid TT:MM."
            return {"status": "ogiltiga_parametrar", "fakta": message}
        except (KeyError, TypeError):
            return {"status": "ogiltiga_parametrar", "fakta": "Kontrollera typ, datum ÅÅÅÅ-MM-DD och tid TT:MM."}
        return {"status": "otillåtet_anrop"}
