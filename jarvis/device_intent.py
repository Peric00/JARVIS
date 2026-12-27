"""Which device command the user's own words ask for. This decides whether NEXUS may be controlled.

No fixed phrases are needed. An utterance is read clause by clause, and a clause is a command when it has
a direction (on or off) and something to control: the PS5, the Govee lights or Gaming Mode. The user has
exactly one PS5 and one set of lights, so JARVIS never asks which one.

Words that refuse, postpone, quote, ask or set conditions give no permission. Neither does a clause with
unknown words between the verb and the device ("stäng av ljudet på konsolen").
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

# ── Spoken names ──

# Gemini transcribes the English name in many ways: "game mode", "gaming mood", "gejmingmode", "gaming läge".
GAMING = (r"\b(?:(?:gaming|gamings|gameing|gamming|game|games|gamer|gejming|gejmin|gejm|gäming|geming|spel)[ -]?"
          r"(?:mode|modes|moden|modet|mood|mooden|mod|modd|moud|mode:t|läge|läget)|speläget)\b")
PS5 = (r"\b(?:play ?station(?:en|ens|:en|s)?(?: ?(?:5|fem))?(?::?ans?)?|p ?s ?(?:5|fem)(?:[:-]?(?:an|ans|en))?"
       r"|pes ?5(?::?an)?)(?![\w-])")
LIGHTS = {"govee", "govees", "govi", "guvi", "govy", "goovee", "lampa", "lampan", "lampans", "lampor", "lamporna",
          "lampornas", "ljus", "ljuset", "ljusets", "ljusen", "belysning", "belysningen", "belysningens",
          "ledlampor", "ledlamporna", "ledslingan", "ledlisten", "ledlistan", "slingan", "ljusslingan",
          "govee-lampan", "govee-lamporna", "govee-lampornas", "govee-ljuset", "govee-belysningen"}
CONSOLE = {"ps5", "konsol", "konsolen", "konsolens", "spelkonsolen", "tv-spelet"}
# A slightly misheard name still counts ("lamborna", "konsulen"). Short words must match exactly.
SIMILAR_NAMES = {"lamporna": "govee", "belysningen": "govee", "konsolen": "ps5", "playstation": "ps5"}
SIMILARITY = 0.84

# ── Verbs and directions ──

ON_VERBS = {"starta", "startar", "start", "tänd", "tända", "tänder", "aktivera", "aktiverar", "boota", "bootar",
            "väck", "väcka", "väcker", "upplys", "activate"}
OFF_VERBS = {"stäng", "stänga", "stänger", "släck", "släcka", "släcker", "slack", "släkt", "avaktivera",
             "avaktiverar", "inaktivera", "inaktiverar", "deaktivera", "deaktiverar", "avsluta", "avslutar",
             "stoppa", "stoppar", "söv", "söva", "mörklägg", "mörklägga", "deactivate"}
# These verbs say nothing alone: "slå på", "sätt igång", "lägg i viloläge", "ha det mörkt".
CARRIERS = {"slå", "slår", "sätt", "sätta", "sätter", "dra", "drar", "knäpp", "knäppa", "koppla", "kopplar",
            "få", "gör", "göra", "ha", "kör", "köra", "gå", "går", "lägg", "lägga", "lägger", "låt", "låta",
            "ställ", "ställa", "ge", "fixa", "ordna", "byt", "byta", "växla", "lys", "lysa", "lämna", "lämnar",
            "turn", "switch"}
ON_WORDS = {"på", "igång", "tänt", "tända", "ljust", "aktivt", "aktiverat", "on"}
OFF_WORDS = {"av", "ur", "släckt", "släckta", "mörkt", "avstängd", "avstängt", "avstängda", "viloläge", "viloläget",
             "vila", "sova", "sömn", "standby", "off"}
SLEEP_WORDS = {"viloläge", "viloläget", "vila", "sova", "sömn", "standby", "söv", "söva", "väck", "väcka", "väcker"}
LIGHT_VERBS = {"tänd", "tända", "tänder", "släck", "släcka", "släcker", "slack", "släkt", "mörklägg", "mörklägga",
               "upplys", "lys", "lysa"}
LIGHT_WORDS = {"ljust", "mörkt", "tänt", "släckt"}
WISHES = {"ha", "få", "ge", "fixa", "ordna"}  # "Jag vill ha ljus", "ge mig ljus".

PRONOUNS = {"den", "det", "dem", "dom", "de"}
BOTH = {"båda", "bägge", "allt", "allting", "alltihop", "alltsammans"}
FILLERS = {"nu", "då", "igen", "åt", "mig", "oss", "tack", "gärna", "bara", "direkt", "genast", "snabbt", "fort",
           "är", "du", "snäll", "snälla", "bror", "boss", "brate", "akhi", "jarvis", "också", "med", "lite", "ju",
           "väl", "please", "okej", "ok", "min", "mitt", "mina", "vår", "vårt", "våra", "alla", "hela", "samtliga",
           "två", "både", "upp", "ner", "ned", "in", "ut", "i", "till", "över", "att", "vara", "enheter", "enheterna",
           "rummet", "för", "hej", "ja", "jo", "nej", "det", "här", "där", "men", "och", "så", "the", "va"}
KNOWN = (ON_VERBS | OFF_VERBS | CARRIERS | ON_WORDS | OFF_WORDS | PRONOUNS | BOTH | FILLERS | LIGHTS | CONSOLE
         | {"gamingmode"})
MAX_TRAILING_WORDS = 6

# What may come before the verb. "Jag släcker lamporna" or "filmen där de tänder lamporna" is no request.
LEAD = (r"(?:hej|hallå|hörru|hördu|jarvis|bror|boss|brate|akhi|okej|ok|ja|jo|japp|nej|nä|men|och|så|då|nu|sen|asså|"
        r"alltså|eh|öh|öhm|hm|aa|snälla|please|gärna|bara|också|tack|kom igen|vet du vad|du|"
        r"(?:kan|skulle|vill|kunde|orkar|hinner) du(?: (?:inte|kunna|vilja))?|du (?:kan|får|måste|ska)|"
        r"(?:kan|ska) vi|var (?:så )?snäll|vara (?:så )?snäll|"
        r"jag (?:vill|skulle vilja|behöver|önskar)(?: att du| att vi| att)?|"
        r"(?:det är )?dags att|se till att|hjälp mig(?: med)?(?: att)?|försök(?: att)?|prova(?: att)?|att)")

# ── Words that give no permission ──

REFUSAL = r"\b(?:inte|ej|aldrig|utan|sluta|undvik|låt bli)\b"
CANCEL = r"\b(?:vänta|avbryt|strunta|glöm|ångra)\b"
REPORTED = (r"\b(?:säg|säga|säger|sa|sade|sagt|skriv|skriver|skrev|står|heter|betyder|citera|citat|översätt|låtsas|"
            r"exempel|nyheten|artikeln)\b|[\"”“»«]")
CONDITION = (r"\b(?:om|ifall|när|medan|innan|efter|tills|såvida|så fort|så länge|senare|snart|sedan|i ?morgon|"
             r"i ?kväll|i ?natt|klockan|kl|minut|minuter|timme|timmar|sekunder|kanske|eventuellt)\b")
QUESTION = r"\b(?:varför|hur|vem|vad|vilken|vilka|vilket|brukar|borde)\b"
# NEXUS can only turn devices on and off. Dimming, colours and single lamps are other wishes.
UNSUPPORTED = (r"\b(?:dimma|dimra|sänk|sänka|höj|höja|svagare|starkare|ljusare|mörkare|halva|halvt|hälften|procent|"
               r"färg|färgen|rött|röda|röd|blått|blåa|blå|grönt|gröna|grön|vitt|vita|lila|rosa|gult|gula|blinka|"
               r"ena|en av)\b|\d+ ?%|(?<![\w])\d+")

PLACE = (r"\b(?:i|på) (?:(?:mitt|min|vårt|vår|hela) )?(?:\w*rummet|\w*rum|köket|hallen|kontoret|huset|lägenheten|"
         r"övervåningen|nedervåningen|balkongen)(?=\s|$|[.,!?])|\bhär inne\b|\bhemma\b")
RETRY = (r"(?:(?:okej|ok|ja|men|snälla|kan du|du kan) )*(?:försök|försöka|prova|testa|gör det|kör)"
         r"(?: (?:det|en gång till|på nytt|igen))*(?: (?:nu|då|tack))*")
YES = (r"(?:(?:ja|japp|jajamän|jo|jepp|yes|precis|exakt|absolut|gärna|okej|ok|visst|självklart|stämmer|korrekt|"
       r"tack|snälla|bror|jarvis|gör det|kör på det|kör|det stämmer|det vill jag|det får du) ?)+")


@dataclass(frozen=True)
class Command:
    device: str
    direction: str
    named: bool = True  # False when the device came from the conversation ("släck dem").

    @property
    def action(self):
        if self.device == "gaming":
            return "activate" if self.direction == "on" else "deactivate"
        return f"{self.device}_{self.direction}"


def command_for(action):
    if action in ("activate", "deactivate"):
        return Command("gaming", "on" if action == "activate" else "off")
    device, direction = action.split("_")
    return Command(device, direction)


def normalize(text):
    phrase = " ".join(text.casefold().split())
    phrase = re.sub(GAMING, "gamingmode", phrase)
    phrase = re.sub(PS5, "ps5", phrase)
    phrase = re.sub(r"\bi gång\b", "igång", phrase)
    phrase = re.sub(r"\bstand[ -]by\b", "standby", phrase)
    phrase = re.sub(r"\bled[ -](?=lamp|slinga|list)", "led", phrase)
    if "gamingmode" in phrase:
        phrase = re.sub(r"(?<=\w) på (?:min |mitt )?(?:ps5|konsolen)\b", "", phrase)
    return phrase


def device_of(word):
    """The device a single word names, or None."""
    if word in LIGHTS:
        return "govee"
    if word in CONSOLE:
        return "ps5"
    if word == "gamingmode":
        return "gaming"
    if word in KNOWN or len(word) < 7:
        return None
    for name, device in SIMILAR_NAMES.items():
        if abs(len(name) - len(word)) <= 2 and SequenceMatcher(None, word, name).ratio() >= SIMILARITY:
            return device
    return None


def words_in(clause):
    return re.findall(r"[\w:-]+", clause)


def named_devices(text):
    devices = {device_of(word) for word in words_in(normalize(text))} - {None}
    return {"gaming"} if "gaming" in devices else devices


def split_exceptions(phrase):
    """Take out what the user wants left alone: "men låt PS5 vara på", "utan att röra lamporna", "inte konsolen"."""
    kept = set()

    def keep(match):
        found = {device_of(word) for word in words_in(match[0])} - {None}
        kept.update(found or {"unknown"})
        return " "

    phrase = re.sub(r"[, ]*(?:\bmen )?\b(?:låt|lämna) (?:\w+ )?[\w:-]+ (?:vara|ifred|i fred)\b"
                    r"(?: (?:på|av|tända|släckta|igång|som (?:den|det|de) är))?", keep, phrase)
    phrase = re.sub(r"[, ]*\butan att (?:\w+ (?:på |av )?)(?:\w+ )?[\w:-]+", keep, phrase)
    phrase = re.sub(r"[, ]*(?:\bmen )?\brör inte [\w:-]+", keep, phrase)
    names = "|".join(sorted(LIGHTS | CONSOLE | {"gamingmode"}, key=len, reverse=True))
    # "Stäng av konsolen, inte lamporna". "Släck inte lamporna" stays, and is a refusal.
    phrase = re.sub(rf"(?:^|[,.] ?|\bmen |\boch |\bnej )inte (?:{names})(?![\w-])", keep, phrase)
    return phrase, kept


def refused(text):
    """True when the words refuse, quote, ask, postpone or set a condition."""
    phrase, _ = split_exceptions(normalize(text))
    phrase = re.sub(r"\bvet du vad\b", " ", phrase)
    phrase = re.sub(r"\b(kan|skulle|vill|kunde) du inte\b", r"\1 du", phrase)  # A polite request in Swedish.
    if any(re.search(pattern, phrase) for pattern in (CANCEL, REPORTED, CONDITION, QUESTION, UNSUPPORTED)):
        return True
    asked = False
    for _, clause, _ in clauses(phrase):
        words = words_in(clause)
        about_devices = any(device_of(word) or word in ON_VERBS | OFF_VERBS | PRONOUNS for word in words)
        if re.search(REFUSAL, clause) and (asked or about_devices or len(words) < 3):
            return True  # "Jag kan inte se, tänd lamporna" is fine: that refusal is about something else.
        asked = asked or about_devices
    return False


def clauses(phrase):
    """(separator before, clause, is a question) for each part of the utterance."""
    parts = re.split(r"([.,!?;]+|\boch\b|\bmen\b)", phrase)
    result, separator = [], ""
    for index in range(0, len(parts), 2):
        after = parts[index + 1] if index + 1 < len(parts) else ""
        if parts[index].strip():
            result.append((separator, parts[index].strip(), "?" in after))
            separator = after
        else:
            separator = after or separator
    return result


def allowed_for(device, words, verb):
    """Swedish that does not fit the device is not a command: lamps do not sleep, and only a mode is left."""
    if words & SLEEP_WORDS and device != "ps5":
        return False
    return verb not in {"lämna", "lämnar", "gå", "går"} or device == "gaming"


def main_verb(words):
    """The word that carries the action, or None. "Ha lamporna tända": there "tända" only describes the lamps."""
    verbs = [word for word in words if word in ON_VERBS | OFF_VERBS | CARRIERS]
    if not verbs or (verbs[0] in CARRIERS and set(verbs[1:]) <= {"tända"}):
        return verbs[0] if verbs else None
    return next((word for word in verbs if word in ON_VERBS | OFF_VERBS), verbs[0])


def spoken_directions(words, verb, gaming):
    """"on" and/or "off" from the verb and the small words around it."""
    spoken = set(words)
    directions = {"on" for _ in spoken & ON_WORDS} | {"off" for _ in spoken & OFF_WORDS}
    if verb in ON_VERBS:
        directions.add("on")
    elif verb in OFF_VERBS:
        directions.add("off")
    elif verb in {"lys", "lysa"} and "upp" in spoken:
        directions.add("on")
    elif gaming and not directions:
        if verb in {"kör", "köra"} or verb in CARRIERS and spoken & {"in", "till"}:
            directions.add("on")
        elif verb in {"lämna", "lämnar"}:
            directions.add("off")
    elif "ljus" in spoken and verb in WISHES and not directions:
        directions.add("on")
    return directions


def allowed_lead(words):
    """True when nothing but politeness (or the device itself) comes before the verb."""
    lead = " ".join(word for word in words if not device_of(word))
    return bool(re.fullmatch(rf"(?:{LEAD}(?:\s+|$))*", lead))


def read_clause(clause, question, previous, separator=""):
    """A Command, "unclear" for device talk that cannot be read safely, or None for other talk."""
    words = words_in(re.sub(PLACE, " ", clause))
    named = {device_of(word) for word in words} - {None}
    if "gaming" in named:
        named = {"gaming"}
    verb = main_verb(words)
    directions = spoken_directions(words, verb, "gaming" in named)
    if verb is None:
        # "Lamporna av", "PS5 på nu". "Lamporna på?" asks, and "lamporna är på" tells.
        if not named or not directions or question or "är" in words or set(words) - KNOWN - named_words(words):
            return "unclear" if directions and set(words) <= KNOWN else None
    elif not allowed_lead(words[:words.index(verb)]):
        return "unclear" if named else None
    elif verb == "ha" and words[0] == "ha" and separator:
        return "unclear"  # "Jag vill spela men ha det mörkt" is a wish that needs a question.
    if len(directions) != 1:
        return "unclear" if named and (verb or directions) else None
    direction, = directions
    return read_target(words[words.index(verb):] if verb else words, named, verb, direction, previous)


def named_words(words):
    return {word for word in words if device_of(word)}


def read_target(words, named, verb, direction, previous):
    """Who the direction is meant for, or "unclear". words begin with the verb."""
    devices = [device_of(word) for word in words]
    unknown = [index for index, word in enumerate(words) if word not in KNOWN and not devices[index]]
    if named:
        # "Lamporna kan du släcka": the device came before the verb.
        first = next((index for index, device in enumerate(devices) if device in named), 0)
        # "Stäng av ljudet på konsolen": the unknown word is what the user means, not the console.
        if any(index < first for index in unknown) or sum(index > first for index in unknown) > MAX_TRAILING_WORDS:
            return "unclear"
        device = "gaming" if named == {"govee", "ps5"} else next(iter(named))
        return Command(device, direction) if allowed_for(device, set(words), verb) else "unclear"
    if unknown:
        return None  # "Starta musiken", "stäng av timern": something NEXUS does not control.
    spoken = set(words)
    if spoken & BOTH and verb not in LIGHT_VERBS:
        return Command("gaming", direction)
    if spoken & LIGHT_WORDS or verb in {"mörklägg", "mörklägga", "lys", "lysa", "upplys"} or (
            verb in LIGHT_VERBS and (spoken & BOTH or "rummet" in spoken)):
        return Command("govee", direction)
    device = previous or ("govee" if verb in LIGHT_VERBS else None)
    if not device or not allowed_for(device, spoken, verb):
        return "unclear"
    return Command(device, direction, named=False)


def bare_device(clause):
    """The device when a clause only names it ("och konsolen också")."""
    words = words_in(clause)
    named = {device_of(word) for word in words} - {None}
    if len(named) == 1 and not set(words) - KNOWN - named_words(words) and not (
            set(words) & (ON_VERBS | OFF_VERBS | CARRIERS | ON_WORDS | OFF_WORDS | {"är"})):
        return next(iter(named))
    return None


def read_commands(phrase, previous):
    """All commands in the utterance, or None when any part of the device talk is unclear."""
    commands, waiting = [], []
    context = previous
    for separator, clause, question in clauses(phrase):
        if re.match(r"(?:nej|nä|förresten|jag menar)\b", clause) and commands:
            commands, waiting = [], []  # "Släck lamporna, nej, tänd dem": the correction counts.
        alone = bare_device(clause)
        if alone:
            if separator == "och" and commands:
                commands.append(Command(alone, commands[-1].direction))
            else:
                waiting.append(alone)
            context = alone
            continue
        command = read_clause(clause, question, context, separator)
        if command == "unclear":
            return None
        if command:
            if separator == "och" and waiting:  # "Lamporna och konsolen av."
                commands.extend(Command(device, command.direction) for device in waiting)
            waiting = []
            commands.append(command)
            context = command.device
    return commands


def combine(commands):
    """One NEXUS action for the commands. Both devices in the same direction is what Gaming Mode does."""
    directions = {command.direction for command in commands}
    if len(directions) != 1:
        return None
    devices = {command.device for command in commands}
    device = next(iter(devices)) if len(devices) == 1 else "gaming"
    return Command(device, directions.pop()).action


def status_question(text, previous=None):
    """Which status a question is about. Reading is always allowed; this only sets what "den" means next."""
    phrase = " ".join(re.sub(PLACE, " ", normalize(text)).split()).strip(" ,.!?")
    phrase = re.sub(r"^(?:(?:hej|jarvis|bror|okej|men|och)[, ]+)*(?:(?:kan|skulle|vill) du (?:kunna )?)?", "", phrase)
    if re.fullmatch(r"vad är (?:på|igång)(?: just nu)?", phrase):
        return "status"
    if re.fullmatch(r"är det (?:tänt|släckt|mörkt|ljust)", phrase):
        return "govee_status"
    if not re.match(r"(?:är|lyser|står|kör|vad är status|hur är|kolla|kontrollera|checka|visa)\b", phrase) or (
            re.match(r"(?:står|kör)\b", phrase) and not re.search(r"\b(?:på|igång|av)$", phrase)):
        return None
    if re.match(r"är (?:både )?\S+ och \S+", phrase) and len(named_devices(phrase)) == 2:
        return "status"
    devices = named_devices(phrase)
    if len(devices) == 1:
        return f"{next(iter(devices))}_status"
    if len(devices) == 2:
        return "status"
    if previous and re.fullmatch(r"är (?:den|det|dem|dom|de) (?:på|av|igång|tänd|tända|släckt|släckta|i viloläge)", phrase):
        return f"{previous}_status"
    return None


def corrected_device(text):
    """The device in "nej, jag menade lamporna"."""
    phrase = normalize(text).strip(" ,.!?")
    match = re.fullmatch(r"(?:nej|nä)[, ]+(?:inte (?P<wrong>[\w:-]+)[, ]+)?(?:utan )?(?:jag men(?:ade|ar) )?(?P<a>[\w:-]+)"
                         r"|jag men(?:ade|ar) (?P<b>[\w:-]+)", phrase)
    return device_of(match["a"] or match["b"]) if match else None


def device_intent(text, previous=None, direction=None):
    """The NEXUS action the user's words ask for, or None. previous and direction come from the conversation."""
    phrase = normalize(text)
    question = status_question(text, previous)
    if question:
        return question
    correction = corrected_device(text)
    if correction:
        return Command(correction, direction).action if direction else None
    if refused(text):
        return None
    phrase, kept = split_exceptions(phrase)
    bare = phrase.strip(" ,.!?")
    if previous and direction and re.fullmatch(RETRY, re.sub(r"[,.!?]", "", bare)):
        return Command(previous, direction).action
    also = re.fullmatch(r"(?:och )?(?:samma (?:sak )?med )?([\w:-]+)(?: (?:också|med|likaså))", bare)
    if also and direction and device_of(also[1]):
        return Command(device_of(also[1]), direction).action
    commands = read_commands(phrase, previous)
    if not commands and not re.search(r"\b(?:nej|nä|förresten|jag menar)\b", phrase):
        commands = read_commands(phrase.replace(",", " "), previous)  # A pause heard as a comma: "slå på, lamporna".
    if not commands:
        return None
    action = combine(commands)
    if not action:
        return None
    command = command_for(action)
    # Starting the PS5 or Gaming Mode also changes the lights, so then nothing can be left alone.
    if kept and (command.device in kept | {"gaming"} or "unknown" in kept or action == "ps5_on"):
        return None
    return action


def takes_back(text):
    """True when the user regrets a command that is still waiting."""
    phrase = normalize(text)
    return bool(re.search(CANCEL, phrase) or re.match(r"(?:nej|nä|stopp|stoppa|låt bli)\b", phrase))


def is_yes(text):
    return bool(re.fullmatch(YES, re.sub(r"[^\w\s]", "", " ".join(text.casefold().split()))))


DESCRIPTIONS = {
    "activate": "aktivera Gaming Mode", "deactivate": "stänga av Gaming Mode",
    "ps5_on": "starta PS5", "ps5_off": "lägga PS5 i viloläge",
    "govee_on": "tända lamporna", "govee_off": "släcka lamporna",
}
CONTEXT_UTTERANCES = 4


class DeviceTalk:
    """What the conversation is about: the last device, its direction and a question JARVIS has asked."""

    def __init__(self):
        self.device = None
        self.direction = None
        self.left = 0
        self.offer = None  # An action JARVIS has asked about: "ska jag släcka lamporna?"

    def understood(self, parts):
        """The action in the user's transcribed words. Chunks sometimes lack the space between words, so
        both joins are read. A refusal in either one wins."""
        joins = ("".join(parts), " ".join(parts))
        for speech in joins:
            action = device_intent(speech, self.device, self.direction)
            if action and not (action.endswith("_status") or action == "status") and any(map(refused, joins)) \
                    and not corrected_device(speech):
                return None
            if action:
                return action
        return None

    def heard(self, parts, answer=""):
        """Read a finished utterance and remember what "den" or "också" refers to next."""
        speech = " ".join(parts)
        action = self.understood(parts)
        if action is None and self.offer and is_yes(speech) and asked_about(answer, self.offer):
            action = self.offer
        if speech.strip():
            self.offer = None
        self.remember(speech, action)
        return action

    def remember(self, speech, action):
        if action in DESCRIPTIONS:
            command = command_for(action)
            self.device, self.direction, self.left = command.device, command.direction, CONTEXT_UTTERANCES
            return
        named = named_devices(speech)
        if len(named) == 1:
            if self.device != next(iter(named)) or action:
                self.direction = None
            self.device, self.left = next(iter(named)), CONTEXT_UTTERANCES
        elif action == "govee_status":
            self.device, self.direction, self.left = "govee", None, CONTEXT_UTTERANCES
        elif speech.strip():
            self.left -= 1
            if self.left <= 0:
                self.device = self.direction = None


def asked_about(answer, action):
    """True when JARVIS' last answer really was the question about this action."""
    question = answer.strip()
    if not question.endswith("?"):
        return False
    question = re.split(r"(?<=[.!?])\s+", question)[-1]
    device = command_for(action).device
    return device in named_devices(question)


def same_direction(first, second):
    return first in DESCRIPTIONS and second in DESCRIPTIONS and (
        command_for(first).direction == command_for(second).direction)


CLAIM = (r"\b(?:är|har|nu)\b[^.!?]*\b(?:släckt|släckta|tänd|tända|tänt|avstängd|avstängda|avstängt|igång|på|av|aktivt|"
         r"aktiverat|avaktiverat|startat|startad|stängt|viloläge|klart|fixat)\b|\b(?:klart|fixat|så där|såja)\b")
HEDGE = (r"\b(?:inte|ingen|inget|ännu|väntar|väntan|okänd|okänt|kunde|försök|försöker|fel|misslyckades|skickat|"
         r"upptagen|upptaget|bekräftelse|oklart|osäker|strax|köat|snart|sekunder|håller på)\b")


def claims_success(answer):
    """True when an answer says that a device changed, without any reservation."""
    text = " ".join(answer.casefold().split())
    return any(re.search(CLAIM, sentence) and not sentence.endswith("?") for sentence in
               re.split(r"(?<=[.!?])\s+", text)) and not re.search(HEDGE, text)
