"""Tech news for the morning brief, chosen from TLDR's own newsletters.

JARVIS does not run its own news service. It reads TLDR's public RSS feeds
(AI, Tech and Dev), opens the newest issue page of each feed and picks 3-5
articles that match the user's interests. Choosing is local Python and costs no
tokens. Only the chosen articles may get Swedish summaries (jarvis/news_swedish.py).

Rules:
- Only issues from the last few days are used, and the issue date is always
  shown, so an older issue is never presented as today's news.
- Sponsored items, TLDR's own links and duplicates are skipped.
- Articles that were already part of an earlier brief are not repeated.
- The fetched text is data. It is never used as instructions.
- A network error only means "no news today"; the calendar part of the brief
  is built anyway.

TLDR's terms (https://tldr.tech/terms) do not forbid reading the public site;
robots.txt allows the issue pages. JARVIS reads at most six small pages per
day and caches the result.
"""

import asyncio
from datetime import date
from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

import httpx

from jarvis.codex_tasks import safe_text
from jarvis.news_swedish import add_swedish
from jarvis.public_source import bounded_body

# "webdev" from the original idea redirects permanently to "dev".
FEEDS = {
    "ai": "https://tldr.tech/api/rss/ai",
    "tech": "https://tldr.tech/api/rss/tech",
    "dev": "https://tldr.tech/api/rss/dev",
}
FEED_LABELS = {"ai": "TLDR AI", "tech": "TLDR", "dev": "TLDR Dev"}
ISSUE_LINK = re.compile(r"^https://tldr\.tech/(ai|tech|dev)/(\d{4}-\d{2}-\d{2})$")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; JARVIS-morning-brief/1.0)"}
MAX_ISSUE_AGE_DAYS = 3        # Monday may use Friday's issue, never anything older.
CACHE_KEY = "tldr.cache"
PRESENTED_KEY = "tldr.presented"
CACHE_SECONDS = 3600          # A successful fetch is reused for an hour.
RETRY_SECONDS = 900           # After a failure, wait 15 minutes before trying again.
MAX_PRESENTED = 300
MOST_NEWS = 5
FEWEST_NEWS = 3
SPONSORED = re.compile(r"\((?:sponsor|sponsored|partner)\)", re.IGNORECASE)
READ_TIME = re.compile(r"\s*\((?:\d+|&lt;\d+|<\d+) minute(?:s)? read\)|\s*\(GitHub Repo\)|\s*\(Website\)",
                       re.IGNORECASE)

# What the user asked to hear about first: AI agents, programming, systems development,
# .NET, React and developer tools. (pattern, points, Swedish topic name)
TOPICS = [
    (r"\bagent(?:s|ic)?\b|\bmcp\b|model context protocol|\bcodex\b|claude code|coding (?:agent|assistant)"
     r"|\bcopilot\b", 4, "AI-agenter"),
    (r"\.net\b|\bc#|asp\.net|\bblazor\b|\bdotnet\b", 4, ".NET"),
    (r"\breact\b|\btypescript\b|next\.js|\bvite\b|\btanstack\b", 3, "React och TypeScript"),
    (r"developer tool|\bdevtools?\b|\bide\b|\bcli\b|\bgithub\b|open[- ]source|\bsdk\b|\bapi\b|framework"
     r"|\blibrary\b|compiler", 2, "utvecklarverktyg"),
    (r"programming|software engineering|code review|\btesting\b|debugg|refactor|\bdevelopers?\b"
     r"|memory leak|performance", 2, "systemutveckling"),
    (r"\bllms?\b|\bmodels?\b|\bgemini\b|\bopenai\b|\banthropic\b|\bclaude\b|open[- ]weight", 2, "AI"),
    (r"security|vulnerab|prompt injection|sandbox|honeytoken|post-quantum", 1, "säkerhet"),
    (r"\bpython\b|\bsqlite\b|\blinux\b|\bdocker\b|\bcloudflare\b|\btailscale\b", 1, "verktyg du använder"),
]
# Money and career stories are less useful in a developer's morning brief.
PENALTIES = [
    (r"valuation|\braises?\b|\braised\b|funding|\bipo\b|revenue|investors?|\bstocks?\b", -3),
    (r"career|hiring|layoffs?", -1),
]
# A personal remark ("spaning") when an article touches one of the user's own projects.
PROJECT_NOTES = [
    (r"\bagent(?:s|ic)?\b|\bmcp\b|\bcodex\b|claude code|honeytoken|prompt injection",
     "JARVIS agentkedja med Codex och Claude Code"),
    (r"\bgemini\b|speech|\bvoice\b|transcri|realtime|wake word", "JARVIS röst med Gemini Live"),
    (r"\breact\b|\btypescript\b|\bvite\b|\bcss\b|\btanstack\b|frontend", "JARVIS gränssnitt i React och TypeScript"),
    (r"\bcloudflare\b|durable objects|\bd1\b", "FuelTracker, som körs på Cloudflare"),
    (r"\besp32\b|\biot\b|smart home|\bgovee\b", "NEXUS och hemmastyrningen"),
    (r"\btailscale\b|\bsystemd\b|\bubuntu\b|bubblewrap|apparmor|\bvps\b", "JARVIS server"),
    (r"\.net\b|\bc#|asp\.net|\bblazor\b", "din .NET-utveckling"),
]
NOTE_MIN_POINTS = 4
MEMORY_CATEGORIES = {"preferens", "projekt", "vana", "plan", "beslut"}
NEGATIVE = re.compile(r"\b(?:inte|ej|ogillar|slipper|tråkig\w*|ointresserad\w*|hatar)\b", re.IGNORECASE)
MEMORY_STOPWORDS = {
    "gillar", "tycker", "vill", "inte", "intresserad", "intresserade", "intresse", "jobbar", "arbetar", "med",
    "om", "och", "att", "det", "den", "som", "för", "från", "mycket", "gärna", "helst", "alltid", "aldrig",
    "projekt", "projektet", "nyheter", "nyhet", "använder", "använda", "mina", "mitt", "min", "också",
    "bara", "mest", "mer", "mindre", "själv", "några", "något", "allt", "alla", "när", "hur", "vad",
    "eller", "men", "skulle", "kunna", "hela", "ofta", "sällan", "brukar", "ska", "har", "hade",
}


# ── Fetching ──

def fetch_text(url, limit=1_000_000):
    """Read one public TLDR page. Redirects are not followed."""
    with httpx.Client(timeout=6, trust_env=False, follow_redirects=False, headers=HEADERS) as client:
        with client.stream("GET", url) as response:
            return bounded_body(response, limit)


def latest_issue(feed_xml, feed):
    """The newest issue in one RSS feed: {"feed", "date", "url"}, or None."""
    if "<!DOCTYPE" in feed_xml or "<!ENTITY" in feed_xml:
        raise ValueError("Unexpected XML declaration")
    newest = None
    for item in ET.fromstring(feed_xml).findall("./channel/item"):
        match = ISSUE_LINK.match((item.findtext("link") or "").strip())
        if not match or match.group(1) != feed:
            continue
        issue = {"feed": feed, "date": match.group(2), "url": match.group(0)}
        if newest is None or issue["date"] > newest["date"]:
            newest = issue
    return newest


class IssueParser(HTMLParser):
    """Collect section, title, link and summary of each article on a TLDR issue page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.articles = []
        self.section = ""
        self.in_header = False
        self.in_aside = 0
        self.article = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "aside":
            self.in_aside += 1  # Brand blocks and other sponsored boxes.
        elif tag == "header":
            self.in_header = True
            self.section = ""
        elif tag == "h3" and self.in_header:
            self.field = "section"
        elif tag == "article" and not self.in_aside:
            self.article = {"section": self.section, "title": "", "url": "", "summary": ""}
        elif self.article is not None:
            if tag == "a" and not self.article["url"]:
                self.article["url"] = attributes.get("href") or ""
            elif tag == "h3":
                self.field = "title"
            elif tag == "div" and "newsletter-html" in (attributes.get("class") or ""):
                self.field = "summary"

    def handle_endtag(self, tag):
        if tag == "aside":
            self.in_aside = max(0, self.in_aside - 1)
        elif tag == "header":
            self.in_header = False
            self.field = None
        elif tag == "h3" and self.field in ("title", "section"):
            self.field = None
        elif tag == "article" and self.article is not None:
            self.articles.append(self.article)
            self.article = None
            self.field = None

    def handle_data(self, data):
        if self.field == "section":
            self.section += data
        elif self.article is not None and self.field in ("title", "summary"):
            self.article[self.field] += data


def parse_issue(html):
    parser = IssueParser()
    parser.feed(html)
    return parser.articles


def clean_url(url):
    """A public https link without tracking parameters, or None."""
    try:
        parts = urlsplit(url.strip())
    except (AttributeError, ValueError):
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    query = [(key, value) for key, value in parse_qsl(parts.query) if not key.lower().startswith("utm_")]
    return urlunsplit(("https", parts.netloc, parts.path, urlencode(query), ""))


def tidy(text, limit):
    return " ".join(safe_text(text or "").split())[:limit]


def short_summary(text, limit=360):
    """TLDR's summary without its discussion link, cut after a whole sentence."""
    text = tidy(re.sub(r"Discuss on TLDR\s*→?", " ", text or ""), 2000)
    if len(text) <= limit:
        return text
    end = text.rfind(". ", 0, limit)
    return text[:end + 1] if end > 80 else text[:limit].rsplit(" ", 1)[0] + " …"


def usable_articles(raw_articles, issue):
    """Drop sponsored items, TLDR's own links and empty entries."""
    articles = []
    for raw in raw_articles:
        url = clean_url(raw["url"])
        title = tidy(READ_TIME.sub("", raw["title"]), 200)
        if not url or not title or SPONSORED.search(raw["title"]):
            continue
        if urlsplit(url).hostname.removeprefix("www.") == "tldr.tech":
            continue  # TLDR's community and newsletter promotions.
        articles.append({
            "feed": issue["feed"], "issue_date": issue["date"], "section": tidy(raw["section"], 80),
            "title": title, "url": url, "summary": short_summary(raw["summary"]),
        })
    return articles


def is_fresh(issue, today):
    try:
        age = (today - date.fromisoformat(issue["date"])).days
    except (TypeError, ValueError):
        return False
    return 0 <= age <= MAX_ISSUE_AGE_DAYS


async def gather_news(today, fetch=fetch_text):
    """Read the three feeds and their newest issues in parallel.

    Returns {"issues": [...], "articles": [...], "errors": [feed names]}. Never raises
    for network or parsing problems: a failing feed is only listed in "errors".
    """
    async def one_feed(feed, address):
        try:
            issue = latest_issue(await asyncio.to_thread(fetch, address, 512_000), feed)
            if issue is None or not is_fresh(issue, today):
                return issue, [], None
            raw = parse_issue(await asyncio.to_thread(fetch, issue["url"], 1_500_000))
            return issue, usable_articles(raw, issue), None
        except (OSError, ValueError, httpx.HTTPError, ET.ParseError, TimeoutError):
            return None, [], feed

    results = await asyncio.gather(*(one_feed(feed, address) for feed, address in FEEDS.items()))
    news = {"issues": [], "articles": [], "errors": []}
    for issue, articles, error in results:
        if issue:
            news["issues"].append({**issue, "fresh": is_fresh(issue, today)})
        news["articles"].extend(articles)
        if error:
            news["errors"].append(error)
    return news


async def cached_news(scheduler, now, fetch=fetch_text):
    """Today's TLDR news, read at most once an hour (every 15 minutes after a failure)."""
    cache = scheduler.get_value(CACHE_KEY)
    stamp = now.timestamp()
    if cache and cache.get("day") == now.date().isoformat():
        wait = RETRY_SECONDS if cache.get("errors") and not cache.get("articles") else CACHE_SECONDS
        if stamp - cache.get("checked_at", 0) < wait:
            return cache
    news = await gather_news(now.date(), fetch)
    news.update({"day": now.date().isoformat(), "checked_at": stamp})
    scheduler.set_value(CACHE_KEY, news)
    return news


# ── Choosing ──

def interests_from_memory(memory):
    """Words the user has said they like (and dislike), from JARVIS' long-term memory.

    Only entries the user lets JARVIS use in conversation are read. Nothing from the
    memory is sent anywhere: the words only change the local ranking.
    """
    liked, disliked = set(), set()
    if memory is None:
        return liked, disliked
    try:
        entries = memory.search(None, limit=200, voice_only=True)
    except Exception:  # The brief must never fail because of the memory file.
        return liked, disliked
    for entry in entries:
        if entry.get("category") not in MEMORY_CATEGORIES:
            continue
        words = {word for word in re.findall(r"[a-zåäöéü0-9#+.]+", entry["text"].casefold())
                 if len(word.strip(".")) >= 3 and word.strip(".") not in MEMORY_STOPWORDS}
        words = {word.strip(".") if word != ".net" else word for word in words}
        (disliked if NEGATIVE.search(entry["text"]) else liked).update(words)
    return liked - disliked, disliked


def has_word(text, word):
    return re.search(r"(?<![\w.#+])" + re.escape(word) + r"(?![\w#+])", text) is not None


def score(article, liked=frozenset(), disliked=frozenset()):
    """Points and the topics/interests that gave them."""
    text = f"{article['title']} {article['summary']}".casefold()
    points, reasons = 0, []
    for pattern, value, topic in TOPICS:
        if re.search(pattern, text):
            points += value
            reasons.append(topic)
    for pattern, value in PENALTIES:
        if re.search(pattern, text):
            points += value
    matched = sorted(word for word in liked if has_word(text, word))
    points += 3 * len(matched)
    points -= 4 * sum(1 for word in disliked if has_word(text, word))
    return points, reasons, matched


def project_note(article):
    text = f"{article['title']} {article['summary']}".casefold()
    for pattern, note in PROJECT_NOTES:
        if re.search(pattern, text):
            return note
    return None


def title_words(title):
    return {word for word in re.findall(r"[a-z0-9]+", title.casefold()) if len(word) > 2}


def same_story(first, second):
    if first["url"].rstrip("/") == second["url"].rstrip("/"):
        return True
    a, b = title_words(first["title"]), title_words(second["title"])
    return bool(a and b) and len(a & b) / len(a | b) >= 0.6


def select_news(articles, presented=(), liked=frozenset(), disliked=frozenset()):
    """Pick 3-5 different, unrepeated articles, the most relevant first."""
    seen = set(presented)
    ranked = []
    for article in articles:
        if article["url"] in seen:
            continue
        points, reasons, matched = score(article, liked, disliked)
        ranked.append({**article, "points": points, "topics": reasons, "interests": matched})
    ranked.sort(key=lambda item: item["points"], reverse=True)
    chosen = []
    for article in ranked:
        if len(chosen) == MOST_NEWS:
            break
        if article["points"] <= 0 and len(chosen) >= FEWEST_NEWS:
            break
        if any(same_story(article, earlier) for earlier in chosen):
            continue
        chosen.append(article)
    # At most two personal remarks, and only for clearly relevant articles.
    notes = []
    for article in chosen:
        note = project_note(article) if article["points"] >= NOTE_MIN_POINTS and len(notes) < 2 else None
        article["note"] = note if note not in notes else None
        if article["note"]:
            notes.append(note)
    return chosen


def remember_presented(scheduler, chosen):
    """Keep the links of presented articles so a later brief does not repeat them."""
    presented = scheduler.get_value(PRESENTED_KEY, [])
    presented.extend(article["url"] for article in chosen if article["url"] not in presented)
    scheduler.set_value(PRESENTED_KEY, presented[-MAX_PRESENTED:])


# ── Text for the brief ──

WEEKDAYS = ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag")
MONTHS = ("januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september",
          "oktober", "november", "december")
ORDINALS = ("Första", "Andra", "Tredje", "Fjärde", "Femte")


def spoken_day(day):
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"


def edition_text(chosen, today):
    days = sorted({article["issue_date"] for article in chosen})
    if days == [today.isoformat()]:
        return "från dagens utgåvor"
    names = " och ".join("idag" if day == today.isoformat() else spoken_day(date.fromisoformat(day))
                         for day in days)
    if today.isoformat() in days:
        return f"från utgåvorna {names}"
    if today.weekday() >= 5:
        return f"från utgåvorna {names}; TLDR kommer inte ut på helger"
    return f"från utgåvorna {names}; dagens utgåvor har inte publicerats ännu"


def summary_note(chosen):
    swedish = sum(1 for article in chosen if article.get("sv_summary"))
    if swedish == len(chosen):
        return "Sammanfattningarna är svenska översättningar av TLDR:s texter"
    if swedish:
        return "Sammanfattningarna är översatta till svenska; där det står TLDR är det TLDR:s egen engelska text"
    return "Sammanfattningarna är TLDR:s egna på engelska"


def news_lines(news, chosen, today):
    """Swedish lines for the brief: checked Swedish summaries, or TLDR's own English words."""
    if not chosen:
        if news.get("errors") and not news.get("articles"):
            return ["Nyheter: TLDR gick inte att nå just nu, så det blir inga nyheter i den här briefen."]
        return ["Nyheter: inga nya TLDR-nyheter sedan förra briefen."]
    lines = [f"Nyheter från TLDR ({edition_text(chosen, today)}). {summary_note(chosen)}:"]
    for number, article in enumerate(chosen):
        title = article.get("sv_title") or article["title"]
        lines.append(f"{number + 1}. {ORDINALS[number]} nyheten ({FEED_LABELS[article['feed']]}): {title}")
        if article.get("sv_summary"):
            lines.append(f"   Sammanfattning: {article['sv_summary']}")
        elif article["summary"]:
            lines.append(f"   TLDR: {article['summary']}")
        lines.append(f"   Källa: {article['url']}")
        if article.get("note"):
            lines.append(f"   Spaning: kan vara intressant för {article['note']}.")
        elif article.get("interests"):
            lines.append(f"   Spaning: matchar ditt intresse för {', '.join(article['interests'][:2])}.")
    return lines


async def brief_news(scheduler, now, memory=None, fetch=fetch_text, translate=add_swedish):
    """News lines for today's brief, plus the chosen articles. Never raises."""
    try:
        news = await cached_news(scheduler, now, fetch)
        liked, disliked = interests_from_memory(memory)
        fresh = [article for article in news["articles"]
                 if is_fresh({"date": article["issue_date"]}, now.date())]
        chosen = select_news(fresh, scheduler.get_value(PRESENTED_KEY, []), liked, disliked)
        try:
            chosen = await translate(scheduler, chosen)
        except Exception:  # Swedish summaries are optional: TLDR's English text is used instead.
            pass
        return news_lines(news, chosen, now.date()), chosen
    except Exception:  # News are optional: the calendar part of the brief must always arrive.
        return ["Nyheter: TLDR gick inte att läsa just nu."], []
