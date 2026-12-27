"""Understands when the user asks for a project's own tests to be run, and nothing more.

"Kör testerna", "testa Nexus", "kolla så allt funkar i Nexus" and "är testerna gröna?" mean the same: run the project's
checks and let Codex repair what fails. "Bara kör" or "ändra inget" means that the failures are only reported.

Every word must be known here. With one unknown word, a quote or a condition ("om du hinner", "i morgon") it is not a
plain test request, and the usual rules for agent work decide.
"""

import re

REPAIR, REPORT = "repair", "report"

# A project's name is replaced with this word, so that every sentence below can be written once.
PLACE_WORD = "projektet"
PLACE = rf"(?:(?:i|på|för|åt|hos) )?(?:projekt )?{PLACE_WORD}"

WHICH = (r"(?:(?:alla|samtliga|hela|de|dom|mina|våra|ett|en|projektets|webbens|api:ets|apiets|appens|kodens|automatiska|"
         rf"befintliga|vanliga|egna|{PLACE_WORD}) )*")
TESTS = (WHICH + r"(?:enhets|webb|api|api-|integrations|regressions|system|gränssnitts)?"
                 r"test(?:er|erna|en|et|ena|arna|s|svit|sviten|sviterna)?")
CODE = rf"(?:hela )?(?:{PLACE_WORD}|koden|appen|webben|webbappen|bygget|api:et|apiet|api)"
RUN = r"(?:kör|köra|kör om|köra om|kör igenom|köra igenom|starta|testkör|testköra)"
FINE = (r"(?:fortfarande |verkligen )?(?:funkar|fungerar|passerar|stämmer|håller|går igenom|ser bra ut|"
        r"är (?:helt )?(?:grönt|gröna|grön|godkänt|godkända|ok|okej|okay|bra|rätt))(?: som (?:det|de|den) ska)?")
LOOK = r"(?:kolla|kontrollera|verifiera|säkerställ|säkerställa|se|se till|titta|testa)"

# Sentences that are about tests by themselves.
ABOUT_TESTS = (
    rf"{RUN} {TESTS}",
    r"(?:gör|göra) testerna",
    rf"(?:kör|köra|kör om|köra om) {WHICH}(?:kontroller|kontrollerna)",
    rf"testa (?:igenom )?{CODE}",
    rf"(?:kolla|kolla igenom|kontrollera|verifiera) {TESTS}",
    rf"{LOOK}(?: så| att| om| ifall)+ (?:{TESTS}|{CODE})(?: {PLACE})? {FINE}",
    rf"är {TESTS}(?: {PLACE})?(?: fortfarande)? (?:gröna|grönt|godkända|ok|okej|okay|bra)",
    rf"(?:funkar|fungerar|passerar|går|håller) {TESTS}(?: {PLACE})?(?: fortfarande)?(?: igenom)?(?: som de ska)?",
)
# "Allt" can just as well be the lamps, so these need the project's name.
ABOUT_EVERYTHING = (
    r"testa (?:igenom )?(?:allt|allting)",
    rf"{LOOK}(?: så| att| om| ifall)+ (?:allt|allting)(?: {PLACE})? {FINE}",
    rf"(?:funkar|fungerar|är) (?:allt|allting)(?: {PLACE})?(?: fortfarande)?(?: grönt| okej| ok| bra| som det ska)?",
)

# The first word is sometimes lost before the speech is written down. Gemini must still ask for the work itself.
LOST_FIRST_WORD = (r"(?:alla )?testerna",)

BEFORE = (r"(?:(?:hej|okej|ok|okay|ja|japp|jo|bra|perfekt|toppen|snälla|vänligen|då|nu|och|sen|sedan|gärna|direkt|"
          r"(?:kan|skulle|vill) du(?: kunna| vilja)?|(?:jag|vi) (?:vill|skulle vilja|behöver) att du|vill (?:jag|vi) att du|"
          r"jag vill|du (?:kan|får|ska)|hjälp mig(?: att)?|(?:be|låt|låta) codex(?: att)?|säg (?:åt|till) codex(?: att)?|codex) )*")
AFTER = (rf"(?: (?:{PLACE}|nu|igen|direkt|genast|också|tack|snälla|är du snäll|åt mig|en gång till|en gång|först|på nytt|"
         r"från början|jarvis))*")

CHANGE = r"(?:ändra|ändrar|rätta|rättar|fixa|fixar|åtgärda|åtgärdar|laga|lagar|röra|rör|göra|gör)"
SOMETHING = r"(?:något|nåt|någonting|nånting|några ändringar|koden|felen|filerna|det|dem|dom|någon kod)"
LINK = r"(?:och |men |fast |så |utan |sen |sedan |du (?:ska |får |behöver )?)*"
# "Ändra inget", "rör inte koden", "utan att fixa något", "inga ändringar".
NO_CHANGE = re.compile(
    rf"\b{LINK}(?:"
    rf"{CHANGE} (?:absolut )?(?:inget|ingenting|inga (?:fel|filer|ändringar|saker)|inte(?: {SOMETHING})?)"
    rf"|(?:absolut )?(?:inte|aldrig) {CHANGE}(?: {SOMETHING})?"
    rf"|utan att {CHANGE}(?: {SOMETHING})?"
    r"|utan (?:några )?(?:kodändringar|ändringar|rättningar)|inga (?:kodändringar|ändringar|rättningar)"
    r")(?: (?:i koden|annat|än|ännu|själv))*(?= |$)")
FIX = r"(?:rätta|rättar|fixa|fixar|åtgärda|åtgärdar|laga|lagar)"
WRONG = (r"(?:som (?:är |går |blir )?(?:fel|sönder|snett|trasigt|rött|faller|föll|fallerar|misslyckas|kraschar)|"
         r"som inte (?:funkar|fungerar|stämmer|passerar|går igenom|är rätt)|"
         r"felen|felet|fel|eventuella fel|alla fel|buggarna|buggar|problemen|det|dem|dom|de|allt|resten|själv|direkt)")
IF_WRONG = (r"(?:(?:om|ifall) (?:du hittar|det finns|det är|det blir|något|nåt|någon|några|någonting)"
            r"(?: (?:något|nåt|några|är|blir|går|test|tester))*(?: (?:fel|sönder|snett|trasigt|rött|faller|föll|misslyckas))? )")
# "Och rätta det som är fel": the usual way, said out loud.
DO_REPAIR = re.compile(rf"\b(?:och |sen |sedan |samt )*{IF_WRONG}?(?:så )?{FIX}(?: {WRONG})*(?= |$)")
TELL = re.compile(
    r"\b(?:och |sen |sedan )*(?:rapportera|berätta|säg|säga|visa|meddela)(?: (?:för|till|åt))?(?: mig)?(?: sen| sedan)?"
    r"(?: (?:resultatet|svaret|felen|hur det (?:går|gick|ser ut)|vad som (?:är fel|faller|föll|gick fel)|"
    r"om (?:något|nåt) (?:är fel|faller|föll)|om det (?:går|gick) bra))?(?= |$)")
ONLY = re.compile(r"\b(?:bara|endast|enbart)\b")


def name_pattern(name):
    """Matches a project's name in speech, also when it is heard in parts ("Fuel Tracker"), or None."""
    letters = [re.escape(letter) for letter in re.sub(r"[\s_-]", "", name)]
    ending = "(?:s|t|et|n|en)?" if len(letters) > 4 else "s?"
    return rf"(?<![\w-]){r'[\s-]?'.join(letters)}{ending}(?!\w)" if letters else None


def without_address(text):
    """The words without "Hej Jarvis" or a final "Jarvis": the assistant's name is not a project here."""
    text = re.sub(r"^\s*(?:(?:hej|okej|ok|ja|du)[,.!]? )?jarvis\b[,.!? ]+(?=\w)", "", text, flags=re.I)
    return re.sub(r"[,.!?]\s*(?:tack )?jarvis[\s.!?]*$", "", text, flags=re.I)


def _plain(text, projects):
    """Lower case words with single spaces, and every project name written as PLACE_WORD."""
    phrase = " ".join(without_address(str(text)).casefold().split())
    for name in sorted({part for project in projects for part in project if part}, key=len, reverse=True):
        phrase = re.sub(name_pattern(name) or r"(?!)", PLACE_WORD, phrase, flags=re.I)
    phrase = phrase.replace(PLACE_WORD + "-", PLACE_WORD + " ")
    return " ".join(re.sub(r"[,.!?…]+", " ", phrase).split())


def test_request(text, projects=()):
    """REPAIR or REPORT when the words only ask for the tests to be run, otherwise None.

    projects is [(id, name)] of the projects that can be named."""
    if re.match(r"\s*codex kör\b", str(text), re.I):
        return None  # Told about Codex, not asked of it.
    phrase = _plain(text, projects)
    without_change = NO_CHANGE.sub(" ", phrase)
    forbidden = without_change != phrase
    only = bool(ONLY.search(without_change))  # "Kör bara testerna", "säg bara hur det gick".
    words = " ".join(ONLY.sub(" ", without_change).split())
    without_repair = DO_REPAIR.sub(" ", words)
    repair = without_repair != words
    rest = " ".join(TELL.sub(" ", without_repair).split())
    sentences = ABOUT_TESTS + (ABOUT_EVERYTHING if PLACE_WORD in rest.split() else ())
    if rest == words:  # "Rätta testerna" is not "testerna".
        sentences += LOST_FIRST_WORD
    if not any(re.fullmatch(BEFORE + sentence + AFTER, rest) for sentence in sentences):
        return None
    if forbidden and repair:
        return None  # "Rätta felen men ändra inget" cannot be followed, so nothing starts by itself.
    return REPORT if forbidden or (only and not repair) else REPAIR


def forbids_changes(text):
    """True for an addition such as "men ändra inget" to a request that is already open."""
    return bool(NO_CHANGE.search(_plain(text, ())))


test_request.__test__ = False  # The name is what it finds. It is not a test for a test runner.
