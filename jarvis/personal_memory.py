"""JARVIS personal long-term memory in SQLite.

Separate from the per-project memory and from Hermes' own memory. Entries are
short facts in the user's own words: either something the user asked JARVIS to
remember, or something JARVIS learned automatically from the user's own speech
(preferences, projects, decisions, people, habits). Automatic learning can be
turned off, never stores temporary details or sensitive personal data, skips
near-duplicates and never relearns something the user asked JARVIS to forget.

Search returns only a few relevant entries, so Gemini never receives the whole
memory. Forgetting deletes the text for real: secure_delete overwrites it and the
full-text index is optimized. Only a one-way fingerprint of the forgotten words is
kept, so the same thing is not learned again; the text cannot be read back from it.
"""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import re
import sqlite3

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PATH = REPO / "data" / "personal" / "memory.sqlite3"
CATEGORIES = ("preferens", "projekt", "beslut", "person", "vana", "plan", "fakta", "övrigt")
MAX_TEXT = 500
MAX_ENTRIES = 1000
RESULT_LIMIT = 5
SPOKEN_TEXT = 300

SENSITIVE = re.compile(
    r"lösen|password|pinkod|pin-kod|\bpin\b|cvc|kortnummer|bankkort|personnummer|bankid|"
    r"api[- ]?nyckel|\btoken\b|hemlig nyckel|"
    r"\b\d{6}[-+]?\d{4}\b|\b(?:\d[ -]?){13,19}\b|AIza[\w-]{20,}|\bsk-[\w-]{16,}|-----BEGIN",
    re.IGNORECASE,
)
# Never learned automatically, even when the user says it: health, beliefs, sexuality,
# politics, finances and contact details. The user can still ask explicitly or add it by hand.
AUTO_SENSITIVE = re.compile(
    r"sjuk|diagnos|medicin|tablett|terapi|psykolog|depression|ångest|adhd|autism|gravid|"
    r"religi|troende|sexuell|politisk|röstar på|etnisk|fackförening|skuld|lån\b|lönen?\b|inkomst|"
    r"adress|gatan|telefonnummer|mobilnummer|e-?post|@|hälsa|sjukhus|läkare|allerg|migrän|"
    r"religion|kristen|muslim|judisk|kyrka|moské|gud\b|tro på|politik|partiet|demokrat|"
    r"sexual|homosex|bisex|heterosex|sex\b|ekonomi|budget|pengar|kronor|aktier|investera|"
    r"bank|konto|betal|kodord|nyckel|hemlig|telefon|mejl|kontaktuppgift|\b\d{7,}\b",
    re.IGNORECASE,
)
# Details that only matter now belong in the calendar or the conversation, not in long-term memory.
TEMPORARY = re.compile(
    r"\b(?:idag|i dag|imorgon|i morgon|ikväll|i kväll|i natt|inatt|just nu|nyss|om en stund|"
    r"den här veckan|i helgen|klockan \d|kl\.? ?\d)\b",
    re.IGNORECASE,
)
AUTO_SOURCE = "automatiskt"
MAX_ATTEMPTS = 30  # Attempts that were not saved, kept without the words.
ATTEMPTS_SHOWN = timedelta(hours=1)  # Then the memory page no longer mentions them.
SIMILAR = 0.7  # Share of common word stems that makes two memories the same fact.
STOPWORDS = {"att", "och", "som", "för", "med", "till", "från", "den", "det", "jag", "mig", "min", "mitt",
             "mina", "har", "ska", "kan", "vill", "inte", "vad", "vem", "när", "hur", "var", "minns",
             "kommer", "ihåg", "om", "du", "dig", "din", "något", "alla", "allt"}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_text(value):
    if not isinstance(value, str):
        raise ValueError("Texten saknas.")
    text = " ".join(value.split())
    if not text or len(text) > MAX_TEXT:
        raise ValueError(f"Texten ska vara 1–{MAX_TEXT} tecken.")
    if SENSITIVE.search(text):
        raise PermissionError("Känsliga uppgifter som lösenord, koder, personnummer och nycklar sparas inte.")
    return text


def stems(text):
    return {word[:5] for word in re.findall(r"[a-zåäöéü0-9]+", text.casefold())
            if len(word) >= 3 and word not in STOPWORDS}


def similarity(first, second):
    a, b = stems(first), stems(second)
    return len(a & b) / len(a | b) if a and b else 0.0


def fingerprint(text):
    """One-way fingerprint of a forgotten memory's words. The text cannot be recovered from it."""
    return hashlib.sha256(" ".join(sorted(stems(text))).encode("utf-8")).hexdigest()


# Common question verbs do not identify a topic. For short words use an exact
# token so "te" cannot select unrelated entries about "teknik".
SEARCH_FILLER = {"gillar", "föredrar", "älskar", "tycker", "brukar", "heter", "sagt", "säger",
                 "vilken", "vilka", "vilket", "minns", "minne", "berätta", "vet", "egentligen"}
SHORT_TOPICS = {"te", "ai", "vr", "it", "ui", "ux", "öl", "gå"}


def search_terms(query):
    words = re.findall(r"[a-zåäöéü0-9]+", query.casefold())
    terms = []
    for word in words:
        if word in SHORT_TOPICS:
            terms.append(f'"{word}"')
        elif len(word) >= 3 and word not in STOPWORDS and word not in SEARCH_FILLER:
            terms.append(f'"{word[:max(4, len(word) - 2)]}"*')
    return list(dict.fromkeys(terms))[:8]


class MemoryStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_PATH

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA secure_delete = ON")
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY,
                        text TEXT NOT NULL,
                        category TEXT NOT NULL,
                        voice INTEGER NOT NULL DEFAULT 1,
                        source TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )""")
                connection.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS memory_index USING fts5("
                    "text, tokenize='unicode61 remove_diacritics 0')")
                connection.execute("CREATE TABLE IF NOT EXISTS memory_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                connection.execute("CREATE TABLE IF NOT EXISTS forgotten (fingerprint TEXT PRIMARY KEY, forgotten_at TEXT NOT NULL)")
                connection.execute("CREATE TABLE IF NOT EXISTS memory_attempts "
                                   "(id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL)")
                yield connection
        finally:
            connection.close()

    def save(self, text, category="övrigt", source="röst"):
        text = clean_text(text)
        if category not in CATEGORIES:
            category = "övrigt"
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._insert(connection, text, category, source)

    def _insert(self, connection, text, category, source):
        now = timestamp()
        if connection.execute("SELECT count(*) FROM memories").fetchone()[0] >= MAX_ENTRIES:
            raise ValueError("Minnet är fullt. Glöm något först.")
        same = connection.execute("SELECT * FROM memories WHERE lower(text) = lower(?)", (text,)).fetchone()
        if same:
            return dict(same)
        # Asking explicitly overrides an earlier "forget" of the same thing.
        connection.execute("DELETE FROM forgotten WHERE fingerprint = ?", (fingerprint(text),))
        cursor = connection.execute(
            "INSERT INTO memories (text, category, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (text, category, source, now, now))
        connection.execute("INSERT INTO memory_index (rowid, text) VALUES (?, ?)", (cursor.lastrowid, text))
        return self.get(cursor.lastrowid, connection)

    def note_attempt(self, action, reason):
        """Remember that something was not saved, and why. Never what was said."""
        with self.connect() as connection:
            row = connection.execute("INSERT INTO memory_attempts (at, action, reason) VALUES (?, ?, ?)",
                                     (timestamp(), action, reason)).lastrowid
            connection.execute("DELETE FROM memory_attempts WHERE id NOT IN "
                               "(SELECT id FROM memory_attempts ORDER BY id DESC LIMIT ?)", (MAX_ATTEMPTS,))
        return row

    def remove_attempt(self, row):
        with self.connect() as connection:
            connection.execute("DELETE FROM memory_attempts WHERE id = ?", (row,))

    def close_attempts(self):
        """The user has closed the row on the memory page. Later attempts are shown again."""
        with self.connect() as connection:
            connection.execute("INSERT OR REPLACE INTO memory_settings (key, value) "
                               "SELECT 'attempts_closed', COALESCE(MAX(id), 0) FROM memory_attempts")

    def attempts(self):
        """What was not saved lately, newest first. Repeats of the same attempt are counted together."""
        if not self.path.is_file():
            return []
        since = (datetime.now(timezone.utc) - ATTEMPTS_SHOWN).isoformat(timespec="seconds")
        with self.connect() as connection:
            closed = connection.execute("SELECT value FROM memory_settings WHERE key = 'attempts_closed'").fetchone()
            rows = [dict(row) for row in connection.execute(
                "SELECT at, action, reason FROM memory_attempts WHERE id > ? AND at >= ? ORDER BY id DESC",
                (int(closed["value"]) if closed else 0, since))]
        found = []
        for row in rows:
            last = found[-1] if found else None
            if last and (last["action"], last["reason"], last["at"][:16]) == (row["action"], row["reason"], row["at"][:16]):
                last["count"] += 1
            else:
                found.append({**row, "count": 1})
        return found[:10]

    def knows(self, text):
        """True when the same thing is already saved, in other words or not."""
        return any(similarity(entry["text"], text) >= SIMILAR
                   and ("inte" in entry["text"].casefold().split()) == ("inte" in text.casefold().split())
                   for entry in self.search(limit=MAX_ENTRIES, voice_only=False)) if text else False

    def auto_enabled(self):
        if not self.path.is_file():
            return True
        with self.connect() as connection:
            row = connection.execute("SELECT value FROM memory_settings WHERE key = 'auto'").fetchone()
        return row is None or row["value"] == "on"

    def set_auto(self, enabled):
        with self.connect() as connection:
            connection.execute("INSERT OR REPLACE INTO memory_settings (key, value) VALUES ('auto', ?)",
                               ("on" if enabled else "off",))
        return self.auto_enabled()

    def learn(self, text, category="övrigt", replaces=None):
        """Store something learned from the user's own speech. Returns a status dict.

        Statuses: sparad, uppdaterad, redan_känt, av, tillfälligt, glömt_tidigare.
        Raises PermissionError for sensitive text and ValueError for invalid text.
        """
        if not self.auto_enabled():
            return {"status": "av"}
        text = clean_text(text)
        if category not in CATEGORIES:
            category = "övrigt"
        if AUTO_SENSITIVE.search(text):
            raise PermissionError("Känsliga personuppgifter sparas inte automatiskt.")
        if TEMPORARY.search(text):
            return {"status": "tillfälligt"}
        with self.connect() as connection:
            # Settings, tombstones and duplicates must be checked under the same
            # write lock as insertion. Two devices can finish a turn together.
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM memory_settings WHERE key='auto' AND value!='on'").fetchone():
                return {"status": "av"}
            if connection.execute("SELECT 1 FROM forgotten WHERE fingerprint = ?", (fingerprint(text),)).fetchone():
                return {"status": "glömt_tidigare"}
            if replaces is not None:
                old = self.get(replaces, connection)
                if not old or not old["voice"]:
                    return {"status": "finns_inte"}
                entry = self._update(connection, replaces, text, None, category if category in CATEGORIES else None)
                return {"status": "uppdaterad", "entry": entry}
            for existing in connection.execute("SELECT * FROM memories"):
                if similarity(existing["text"], text) >= SIMILAR:
                    if ("inte" in existing["text"].casefold().split()) != ("inte" in text.casefold().split()):
                        return {"status": "behöver_bekräftas"}
                    if not existing["voice"]:
                        return {"status": "redan_känt"}
                    return {"status": "redan_känt", "entry": dict(existing)}
            return {"status": "sparad", "entry": self._insert(connection, text, category, AUTO_SOURCE)}

    def get(self, identity, connection=None):
        if connection is None:
            with self.connect() as fresh:
                return self.get(identity, fresh)
        row = connection.execute("SELECT * FROM memories WHERE id = ?", (identity,)).fetchone()
        return dict(row) if row else None

    def search(self, query=None, limit=RESULT_LIMIT, voice_only=True):
        if not self.path.is_file():
            return []
        terms = search_terms(query or "")
        if query is not None and not terms:
            return []
        voice = "AND m.voice = 1" if voice_only else ""
        with self.connect() as connection:
            if terms:
                rows = connection.execute(
                    f"SELECT m.* FROM memory_index JOIN memories m ON m.id = memory_index.rowid "
                    f"WHERE memory_index MATCH ? {voice} ORDER BY bm25(memory_index), m.updated_at DESC LIMIT ?",
                    (" OR ".join(terms), limit))
            else:
                rows = connection.execute(
                    f"SELECT m.* FROM memories m WHERE 1 = 1 {voice} ORDER BY m.updated_at DESC LIMIT ?", (limit,))
            return [dict(row) for row in rows]

    def update(self, identity, text=None, voice=None, category=None):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._update(connection, identity, text, voice, category)

    def _update(self, connection, identity, text, voice, category):
        if not self.get(identity, connection):
            return None
        if text is not None:
            text = clean_text(text)
            old = self.get(identity, connection)
            if fingerprint(old["text"]) != fingerprint(text):
                connection.execute("INSERT OR REPLACE INTO forgotten VALUES (?, ?)",
                                   (fingerprint(old["text"]), timestamp()))
            connection.execute("UPDATE memories SET text = ?, updated_at = ? WHERE id = ?",
                               (text, timestamp(), identity))
            connection.execute("DELETE FROM memory_index WHERE rowid = ?", (identity,))
            connection.execute("INSERT INTO memory_index (rowid, text) VALUES (?, ?)", (identity, text))
        if voice is not None:
            connection.execute("UPDATE memories SET voice = ?, updated_at = ? WHERE id = ?",
                               (int(bool(voice)), timestamp(), identity))
        if category is not None:
            if category not in CATEGORIES:
                raise ValueError("Okänd kategori.")
            connection.execute("UPDATE memories SET category = ? WHERE id = ?", (category, identity))
        if text is not None:
            connection.execute("INSERT INTO memory_index (memory_index) VALUES ('optimize')")
        return self.get(identity, connection)

    def forget(self, identity):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            entry = self.get(identity, connection)
            if entry:
                # Keep only a one-way fingerprint, so automatic memory never learns it again.
                connection.execute("INSERT OR REPLACE INTO forgotten (fingerprint, forgotten_at) VALUES (?, ?)",
                                   (fingerprint(entry["text"]), timestamp()))
            deleted = connection.execute("DELETE FROM memories WHERE id = ?", (identity,)).rowcount == 1
            connection.execute("DELETE FROM memory_index WHERE rowid = ?", (identity,))
            connection.execute("INSERT INTO memory_index (memory_index) VALUES ('optimize')")
        if deleted:
            with self.connect() as connection:
                connection.execute("VACUUM")
        return deleted


def public_memory(entry):
    return {"id": entry["id"], "text": entry["text"][:SPOKEN_TEXT], "kategori": entry["category"],
            "källa": entry["source"], "sparad": entry["updated_at"][:10], "automatiskt": entry["source"] == AUTO_SOURCE}
