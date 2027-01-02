"""What a search on the web has read so far, and which pages it can go on to (used by jarvis/web_research.py).

Every link on a page that was read gets a short number, so that the menu of a whole site fits in one message to the
model. Seen 2027-01-01: a cup's "Målskyttar" was link 55 of 60, and only the first 35 were shown.
"""

import re
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

MAX_LINKS_SHOWN = 90
# Before this much has been tried, "I did not find it" is not accepted.
FEWEST_SEARCHES = 2
FEWEST_PAGES = 4
# Never an answer by themselves, and heavy or closed to a reader without an account.
ASIDE = re.compile(r"(?:^|\.)(?:youtube|youtu|facebook|instagram|linkedin|tiktok|twitter|x|pinterest|apple)\.(?:com|be)$"
                   r"|^(?:maps|play|www)\.google\.", re.I)
FILES = re.compile(r"\.(?:pdf|jpe?g|png|gif|webp|svg|zip|docx?|xlsx?|mp[34]|ics|pkg|exe|msi|dmg|iso|apk|deb|rpm|tar|t?gz|t?[bx]z2?"
                   r"|json|xml|csv)$", re.I)
COMMON = frozenset("""vilken vilket vilka eller efter innan under mellan hade have with from that this vara varit blev
    gjorde gjort göra finns fanns skulle kunde många mycket andra något några också denna detta dessa deras hans hennes
    idag igår matchen matcherna lag laget senaste nästa just hela kommer spelade spelar slutade vann datum""".split())
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
START = re.compile(r"^(?:start|startsida|startsidan|hem|home|översikt|huvudsida|overview)$", re.I)
# What a page is about, in the words of its link or address. The left side is what sites call it, the right side is the
# only text that is ever shown to the user: words from a page never reach the screen as JARVIS' own.
TOPICS = tuple((re.compile(pattern, re.I), name) for pattern, name in (
    (r"skytte|målskytt|målgörar|poängliga|scorer", "målskyttar"),
    (r"tabell|standings|ställning", "tabellen"),
    (r"statisti|\bstats", "statistik"),
    (r"slutspel|playoff|kvartsfinal|semifinal", "slutspelet"),
    (r"vinnare|segrare|winner|medalj", "vinnare"),
    (r"popupgame|match-?(?:info|fakta|center|rapport)|gameinfo", "matchinfo"),
    (r"resultat|result|cupres|\bgroup|grupp", "resultat"),
    (r"spelschema|schema|schedule|fixtures|calend|kalender|program", "schemat"),
    (r"trupp|spelare|roster|squad|laguppst|cupteam", "lagen"),
    (r"öppettid|oppettid|opening|hours", "öppettider"),
    (r"kontakt|contact|hitta-?\s?hit|om-oss|about", "kontaktuppgifter"),
    (r"pris(?:er|lista)?\b|pricing|price|avgift|biljett|ticket", "priser"),
    (r"nyhet|news|artik|article", "nyheter"),
    (r"release|changelog|versions?\b|download", "versioner"),
))

# What a question asks for, in the names above: "vem vann" is answered on the page with the winners.
ASKED_FOR = tuple((re.compile(pattern, re.I), names) for pattern, names in (
    (r"\b(?:vann|vinnare|vunnit|segrare|mästare|guld)", ("vinnare", "slutspelet")),
    (r"\bmål(?:en|et|skytt\w*|görare\w*)?\b|skytteliga|poängliga", ("målskyttar",)),
    (r"\bmot\b|\bmatch", ("resultat", "matchinfo")),
    (r"adress|telefon|\bligger\b|hittar? (?:jag|man|vi)|kontakt", ("kontaktuppgifter",)),
    (r"öppe[tn]|öppnar|stänger|öppettid", ("öppettider",)),
    (r"kosta|\bpris|avgift|biljett", ("priser",)),
    (r"tabell|placering", ("tabellen",)),
    (r"\bnästa\b|\bnär (?:spelar|börjar|är)\b", ("schemat",)),
    (r"version", ("versioner",)),
    (r"resultat|slutade", ("resultat",)),
))


def key(address):
    """The same page under two spellings: with and without www, a final slash or https."""
    parts = urlsplit(address)
    return ((parts.hostname or "").removeprefix("www."), parts.path.rstrip("/"), parts.query)


def site(address):
    return (urlsplit(address).hostname or "").removeprefix("www.")


def topic(label, address):
    """What the page is about in a fixed word, or None."""
    parts = urlsplit(address)
    for text in (label, f"{parts.path} {parts.query}"):
        for pattern, name in TOPICS:
            if pattern.search(text or ""):
                return name
    return None


def asked_for(question):
    """The kinds of pages that usually answer this question."""
    return {name for pattern, names in ASKED_FOR if pattern.search(question) for name in names}


def telling_words(text):
    """The words that say what a question is about: names, places and things, without small words."""
    return {word for word in re.findall(r"[^\W_]{4,}", text.casefold()) if word not in COMMON}


def names(question):
    """The words in a question that have a capital letter without being its first."""
    return {word.casefold() for word in re.findall(r"[^\W_]{3,}", question)[1:] if word[0].isupper()}


def wrong_year(hit, question):
    """0 for a hit about the year in the question, 1 when it cannot be told and 2 when it is mostly about another year."""
    wanted = set(YEAR.findall(question))
    years = YEAR.findall(f"{f'{hit['title']} ' * 3}{hit['body']} {hit.get('published') or ''}")
    if not wanted or not years:
        return 1
    return 0 if max(years, key=years.count) in wanted else 2


def same_word(one, other):
    """True for "målen" and "målskyttar", "Göta" and "götas": the same beginning is enough."""
    size = min(len(one), len(other), 6)
    return size >= 3 and one[:size] == other[:size]


def focused(text, question, limit):
    """A long page cut to its beginning and the lines around the words in the question."""
    if len(text) <= limit:
        return text
    lines, words = text.split("\n"), telling_words(question)
    chosen, used = set(), 0
    for index, line in enumerate(lines):  # The beginning says what the page is.
        if used > limit // 4:
            break
        chosen.add(index)
        used += len(line) + 1
    places = [(-sum(word in line.casefold() for word in words), index) for index, line in enumerate(lines)]
    for hits, index in sorted(places):
        if not hits or used >= limit:
            break
        for near in range(max(0, index - 2), min(len(lines), index + 5)):
            if near not in chosen and used < limit:
                chosen.add(near)
                used += len(lines[near]) + 1
    parts, before = [], -1
    for index in sorted(chosen):
        if index != before + 1:
            parts.append("…")
        parts.append(lines[index][:600])
        before = index
    return "\n".join(parts)[:limit + 200]


class Trail:
    """What has been read so far, and which addresses may be opened next."""

    def __init__(self):
        self.searches = []
        self.pages = {}  # address -> title, for pages that were really read
        self.hits = {}  # address -> title, for search hits
        self.tried = set()  # key(address) of every page that was asked for
        self.hosts = set()
        self.closed = []  # Sites with a page that could not be read.
        self.text = ""
        self.read = {}  # address -> the whole text, for the check of the answer
        self.links = {}  # number -> (label, address)
        self.numbers = {}  # key(address) -> number
        self.parents = {}  # number -> the page the link was first seen on
        self.named = []  # Addresses of pages the model has seen, which it calls S1, S2 ...
        self.shown = set()  # The numbers the model has seen.
        self.kept = {}  # address -> (moment, page), so that the next question can begin here

    def add_hits(self, hits):
        for item in hits:
            self.hits.setdefault(item["href"], item["title"])
            self.hosts.add(urlsplit(item["href"]).hostname)
            text = f"{item['title']}\n{item['body']}\n{item.get('published') or ''}"
            self.read.setdefault(item["href"], text)
            self.text += "\n" + text

    def add_page(self, asked, page, moment=None):
        for address in (asked, page["url"]):
            self.pages[address] = page["title"] or self.hits.get(asked) or urlsplit(address).hostname
            self.read[address] = f"{page['title']}\n{page['text']}"
            self.tried.add(key(address))
            self.hosts.add(urlsplit(address).hostname)
        self.text += f"\n{page['title']}\n{page['text']}"
        page["asked"] = [*page.get("asked", ()), key(asked)]  # A redirect is known under both its addresses.
        self.kept[page["url"]] = (monotonic() if moment is None else moment, page)
        for label, address in page["links"]:
            self.hosts.add(urlsplit(address).hostname)
            number = self.numbers.get(key(address))
            if number is None:
                number = self.numbers[key(address)] = len(self.links) + 1
                self.links[number] = (label, address)
                self.parents[number] = page
            elif len(self.links[number][0]) < 3 <= len(label) or topic(label, "") and not topic(self.links[number][0], ""):
                self.links[number] = (label, self.links[number][1])  # The same page with a name that says more.

    def page(self, address):
        """A page that was already read, or None."""
        return next((page for known, (_, page) in self.kept.items() if key(address) in (key(known), *page.get("asked", ()))), None)

    def address(self, wanted):
        """The address for a link ("L12"), a page that was read ("S3") or an address that the model gave."""
        read = re.fullmatch(r"\s*S(\d{1,3})\s*", wanted)
        if read:
            return self.named[int(read[1]) - 1] if 0 < int(read[1]) <= len(self.named) else None
        number = re.fullmatch(r"\s*[Ll]?(\d{1,4})\s*", wanted)
        if number:
            return self.links.get(int(number[1]), (None, None))[1]
        return wanted

    def name(self, address):
        """"S3" for a page. Short, because the model writes it in every answer and each letter takes time."""
        if address not in self.named:
            self.named.append(address)
        return f"S{self.named.index(address) + 1}"

    def may_open(self, address):
        """Pages that were found while looking, and the front of any other site. A page cannot make the model carry
        anything out in an invented address on a site that nothing has pointed to."""
        try:
            parts = urlsplit(address or "")
        except ValueError:
            return False
        return (parts.scheme in {"https", "http"} and bool(parts.hostname) and len(address) < 600
                and (parts.hostname in self.hosts or not parts.query))

    def obvious(self, question):
        """Links that carry two or more of the question's own words, like both teams in a match: the ones that carry the
        most. Words that stand in many links, like the town, say nothing. Nothing is obvious when many links are."""
        unread, labels, rare = self.rare_words(question)
        carried = {number: sum(any(same_word(word, other) for other in labels[number]) for word in rare) for number in unread}
        most = max(carried.values(), default=0)
        found = [number for number in unread if carried[number] == most >= 2]
        return found if len(found) <= 3 else []

    def rare_words(self, question):
        """(unread links, the words of each, the words in the question that stand in only a few of them)"""
        unread = self.unread(question)
        labels = {number: re.findall(r"[^\W_]{3,}", self.links[number][0].casefold()) for number in unread}
        return unread, labels, [word for word in telling_words(question)
                                if 0 < sum(any(same_word(word, other) for other in label) for label in labels.values()) <= 12]

    def named_page(self, question):
        """At most one link that is nothing but a name in the question: a team's own page leads on to its matches."""
        unread, labels, rare = self.rare_words(question)
        named = [number for number in unread if labels[number] and site(self.links[number][1]) == site(self.parents[number]["url"])
                 and self.year_fit(number, question) < 2
                 and all(any(same_word(word, other) for word in rare if word in names(question)) for other in labels[number])]
        return named[:1] if len(named) <= 3 else []

    def points_at(self, number, question):
        """True when the link holds two of the question's names, such as both teams: then it is the very thing. A name
        that the whole page is about, such as the cup, does not count."""
        label, title = (re.findall(r"[^\W_]{3,}", text.casefold()) for text in (self.links[number][0], self.parents[number]["title"]))
        return sum(any(same_word(name, word) for word in label) and not any(same_word(name, word) for word in title)
                   for name in names(question)) >= 2

    def year_fit(self, number, question):
        """wrong_year for the page that the link stands on: the pages for 2022 lead on to more pages for 2022."""
        page = self.parents[number]
        return wrong_year({"title": page["title"], "body": page["text"], "published": None}, question)

    def likely(self, question):
        """At most two pages of each kind that the question asks for, and three in all, on the sites that were read. A link
        that says it in words goes before one that only has it in its address."""
        wanted, homes = asked_for(question), {site(address) for address in self.pages}
        found = [number for number in self.unread(question)
                 if site(self.links[number][1]) in homes and topic(*self.links[number]) in wanted]
        found.sort(key=lambda number: (self.year_fit(number, question), site(self.links[number][1]) != self.main(),
                                       topic(self.links[number][0], "") not in wanted))
        first, second = {}, {}
        for number in found:
            kind = topic(*self.links[number])
            (second if kind in first else first).setdefault(kind, number)
        return [*first.values(), *second.values()][:3]

    def main(self):
        """The site that most of what was found points to, of the ones that were read."""
        homes = [site(address) for address in [*self.hits, *self.pages]]
        return max((site(address) for address in self.pages), key=homes.count, default=None)

    def front(self):
        """The start page of the site that most of what was found points to. Its menu leads to everything else."""
        counts = {}
        for address in [*self.hits, *self.pages]:
            counts[site(address)] = counts.get(site(address), 0) + 1
        homes = sorted({site(address) for address in self.pages}, key=lambda home: -counts[home])
        for home in homes[:1]:
            for number, (label, address) in self.links.items():
                if site(address) == home and START.search(label.strip()):
                    return None if key(address) in self.tried else address
            root = next(f"{urlsplit(address).scheme}://{urlsplit(address).hostname}/" for address in self.pages if site(address) == home)
            return None if key(root) in self.tried else root
        return None

    def facts(self, question):
        """Unread pages of the main site that usually hold facts: results, scorers, tables, times, prices."""
        main = self.main()
        order = [name for _, name in TOPICS]
        found, topics = [], {topic("", address) for address in self.pages}
        for number in self.unread(question):
            about = topic(*self.links[number])
            if site(self.links[number][1]) == main and about not in topics | {None, "nyheter", "matchinfo", "lagen", "kontaktuppgifter"}:
                topics.add(about)  # One page of each kind.
                found.append((order.index(about), self.links[number][1]))
        return [address for _, address in sorted(found)]

    def unread(self, question, new_only=False):
        """Numbers of pages nobody has opened, the most promising first: on the sites that were read, and named by a
        word in the question or by what a site usually calls its facts."""
        words = telling_words(question) | {word for word in re.findall(r"[^\W_]{3}", question.casefold()) if word == "mål"}
        homes = {site(address) for address in self.pages}
        ranked = []
        for number, (label, address) in self.links.items():
            host = urlsplit(address).hostname or ""
            if (key(address) in self.tried or ASIDE.search(host) or FILES.search(urlsplit(address).path)
                    or new_only and number in self.shown):
                continue
            own = [word for word in re.findall(r"[^\W_]{3,}", f"{label} {urlsplit(address).path}".casefold())]
            score = 3 * sum(any(same_word(word, other) for other in own) for word in words)
            score += 2 * bool(topic(label, address)) + 4 * (site(address) in homes)
            ranked.append((-score, number))
        return [number for _, number in sorted(ranked)]

    def link_list(self, question, most=MAX_LINKS_SHOWN):
        """The new links as short lines. The address is cut: its last part is enough to understand it."""
        numbers = self.unread(question, new_only=True)[:most]
        self.shown.update(numbers)
        lines = []
        for number in sorted(numbers):
            label, address = self.links[number]
            parts = urlsplit(address)
            tail = urlunsplit(("", "", parts.path, parts.query, ""))
            lines.append(f"L{number} {label or '(utan text)'} [{site(address)}{tail if len(tail) < 90 else '…' + tail[-88:]}]")
        return "\n".join(lines)

    def checked(self):
        """What was really looked at, in words that can be said: "procup.se (målskyttar, resultat)"."""
        seen = {}
        for address in self.pages:
            label = self.links.get(self.numbers.get(key(address)), ("", ""))[0]
            about = topic(label, address)
            names = seen.setdefault(site(address), [])
            if about and about not in names:
                names.append(about)
        return [f"{host} ({', '.join(names[:4])})" if names else host for host, names in list(seen.items())[:5]]

    def enough(self):
        """Whether so much has been tried that an honest "I did not find it" may be told."""
        return len(self.searches) >= FEWEST_SEARCHES and len(self.tried) >= FEWEST_PAGES
