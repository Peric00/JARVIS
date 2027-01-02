"""Keyless, bounded retrieval with dated evidence for current questions."""

import asyncio
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import re
from time import monotonic
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import httpx

from jarvis.codex_tasks import safe_text
from jarvis.live_trace import trace
from jarvis.personality import timezone_info
from jarvis.public_source import bounded_body, read_public_source
from jarvis.web_search import search_web


RELEASE = re.compile(r"\b(släppt\w*|release\w*|lanser\w*|utkom\w*|available|launch\w*)\b", re.I)
CONFIRMED = re.compile(r"\b(now available|out now|has launched|är ute|släpptes|nu tillgänglig)\b", re.I)
ROMAN = dict(zip(("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"), map(str, range(1, 11))))
STOP = {"i", "vi", "har", "är", "var", "vad", "hur", "när", "nu", "det", "idag", "på", "the", "now", "out",
        "official", "date", "when", "has", "did", "on", "of", "is", "its", "släpps"}
TODAY = re.compile(r"\b(i ?dag|dagens|today)\b", re.I)
NEWS = re.compile(r"\b(\w*nyhet\w*|nytt|news|hänt|händer)\b", re.I)
NEWS_COMPOUND = re.compile(r"\b(\w+)nyhet(?:en|er|erna)?\b")
VERSION_REQUEST = re.compile(r"\b(senaste\s+(?:stabila\s+)?version\w*|latest\s+(?:stable\s+)?version)\b", re.I)
VERSION_NUMBER = re.compile(r"\bv?\d+\.\d+(?:\.\d+)?\b", re.I)
VERSION_EVIDENCE = re.compile(r"\b(version\w*|release\w*|changelog|utgåva\w*|släpp\w*)\b", re.I)
GITHUB_REPO = re.compile(r"\bgithub\s+([a-z0-9_-]+/[a-z0-9_.-]+)\b", re.I)
NEWS_FILLER = set(
    "berätta ge hitta välj visa sök efter en ett någon nån något några valfri valfritt valfria slumpmässig "
    "slumpmässigt vilken vilket som helst intressant kul spännande färsk färska aktuell aktuella från om inom för "
    "mig åt just senaste vad har hänt händer det i nu idag dagens nyhet nyheter nyheterna nytt sverige "
    "svensk svenska världen world international sweden swedish any random interesting news headline headlines "
    "find show me the a an from in of on happening today latest".split()
)
WORLD_NEWS = {"världen", "world", "international"}


class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def public_snippet(value, limit):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"AIza[\w-]{30,}|-----BEGIN [^-]*PRIVATE KEY-----.*", "[REDACTED]", safe_text(value))
    return " ".join(value.split())[:limit]


def rss_items(url, parameters):
    with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", url, params=parameters) as response:
            text = bounded_body(response, 512_000)
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("Unexpected XML declaration")
    return ET.fromstring(text).findall("./channel/item")


def publication(value):
    if not value:
        return None
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            moment = parse(value)
            if moment.tzinfo:
                moment = moment.astimezone(timezone_info("Europe/Stockholm"))
            return moment.date().isoformat()
        except (ValueError, TypeError, OverflowError):
            pass
    return None


def google_news(query, swedish=False):
    parameters = {"hl": "sv", "gl": "SE", "ceid": "SE:sv"} if swedish else {
        "hl": "en-US", "gl": "US", "ceid": "US:en",
    }
    return google_news_entries("https://news.google.com/rss/search", {**parameters, "q": query})


def google_news_entries(url, parameters):
    entries = []
    for item in rss_items(url, parameters)[:40]:
        source = item.find("source")
        entries.append({
            "title": item.findtext("title"), "href": item.findtext("link"),
            "body": item.findtext("title"), "publisher": source.text if source is not None else None,
            "site": source.get("url") if source is not None else None,
            "published": item.findtext("pubDate"), "type": "nyhetsindex",
        })
    return entries


def swedish_news(section):
    path = f"/nyheter/{section}/rss.xml" if section else "/rss.xml"
    feed = "https://www.svt.se" + path
    return [
        {"title": item.findtext("title"), "href": item.findtext("link"),
         "body": item.findtext("description"), "publisher": "SVT Nyheter",
         "published": item.findtext("pubDate"), "type": "utgivarflöde"}
        for item in rss_items(feed, {})[:25]
    ]


def github_latest(repo):
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", url, headers={"Accept": "application/vnd.github+json"}) as response:
            item = json.loads(bounded_body(response, 512_000))
    tag = item["tag_name"]
    return {
        "title": f"{repo} {tag}", "body": f"Senaste stabila release enligt GitHub: {tag}",
        "href": item["html_url"], "published": item["published_at"], "publisher": "GitHub",
        "type": "release_api",
    }


def open_news(query):
    """True for a search that only asks for news in general: "nyheter idag", "senaste nytt"."""
    return isinstance(query, str) and bool(NEWS.search(query)) and not news_keywords(query)


def asks_for_news(words, question=""):
    """True when the user's own words ask for news, or answer JARVIS' question about it."""
    if NEWS.search(words) or re.search(r"\b(rubrik\w*|aktuellt|aktualitet\w*|det senaste)\b", words, re.I):
        return True
    offered = question.rstrip().endswith("?") and NEWS.search(question)
    return bool(offered) and not re.search(r"\b(nej|nä|inte|inga|inget|strunta)\b", words, re.I)


def news_keywords(query):
    text = TODAY.sub("", query.lower())
    text = NEWS_COMPOUND.sub(r"\1 nyheter", text)
    return " ".join(word for word in re.findall(r"\w+", text) if word not in NEWS_FILLER)


def terms_in(text):
    for token in re.findall(r"\w+", RELEASE.sub("", text)):
        word = token.lower()
        if token.isupper() and word != "i" and word in ROMAN:
            yield ROMAN[word]
        elif word not in STOP:
            yield word


def words(text):
    return set(terms_in(text))

def title_terms(title):
    tokens = re.findall(r"[a-zåäö]+", title.lower())
    aliases = {"".join(token[0] for token in tokens[index:index + 3]) for index in range(len(tokens) - 2)}
    return words(title) | aliases


def confirms_release(title, versions, anchors):
    match = CONFIRMED.search(title)
    if not match or re.search(
        r"\b(pre[- ]?load\w*|pre[- ]?order\w*|ahead of (?:the )?launch|förhands\w*)\b", title, re.I
    ):
        return False
    subject = title[:match.start()]
    meaningful = list(terms_in(subject))
    if not meaningful or not anchors & title_terms(subject):
        return False
    # An offer for an add-on or pre-order can say "now available" too.
    # A numbered product must be the final subject of the announcement.
    if versions:
        return meaningful[-1] in versions
    return meaningful[-1] in anchors


def sort_sources(query, sources, release):
    terms = words(re.sub(r"\bsite:\S+", "", query))
    versions = {term for term in terms if term.isdecimal() and len(term) < 4}
    anchors = {term for term in terms if len(term) > 2 and not term.isdecimal()}
    ranked = []
    for source in sources:
        title = source.get("title") or ""
        title_words = title_terms(title)
        if not versions <= title_words or (anchors and not anchors & title_words):
            continue
        if release and source.get("type") == "nyhetsindex":
            source["release_confirmation"] = confirms_release(title, versions, anchors)
            headline = title.split(" - ", 1)[0].strip().rstrip(".!?")
            match = CONFIRMED.search(headline)
            source["plain_announcement"] = (
                source["release_confirmation"] and bool(match) and not headline[match.end():].strip()
            )
        ranked.append(source)
    return sorted(ranked, key=lambda item: (
        bool(item.get("release_confirmation")),
        bool(item.get("plain_announcement")),
        item.get("type") == "nyhetsindex",
        bool(anchors & words(item.get("publisher") or "")),
        publication(item.get("published")) or "",
    ), reverse=True)

async def retrieve_safely(function, *arguments):
    started = monotonic()
    provider = "injected"
    if function in (google_news, google_news_entries, swedish_news, github_latest, search_web, read_public_source):
        provider = getattr(function, "__name__", provider)
    try:
        result = await asyncio.wait_for(asyncio.to_thread(function, *arguments), 4.5)
        status = "returned"
    except TimeoutError:
        result = None
        status = "timeout"
    except (ValueError, OSError, httpx.HTTPError, ET.ParseError, KeyError):
        result = None
        status = "failed"
    trace("public_request", provider=provider, status=status,
          count=len(result) if isinstance(result, list) else None,
          elapsed_ms=round((monotonic() - started) * 1000))
    return result


def format_source(item):
    if not isinstance(item, dict):
        return None
    url = item.get("href")
    if not isinstance(url, str) or len(url) > 950 or safe_text(url) != url:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    title = public_snippet(item.get("title"), 160)
    body = item.get("body")
    if isinstance(body, str) and item.get("type") == "utgivarflöde":
        parser = ArticleText()
        parser.feed(body[:8000])
        body = " ".join(parser.parts)
    snippet = public_snippet(body, 900 if item.get("type") == "sökutdrag" else 460)
    if not title or not snippet:
        return None
    try:
        publisher_host = urlsplit(item.get("site") or "").hostname
    except ValueError:
        publisher_host = None
    return {
        "titel": title, "url": url, "utdrag": snippet,
        "utgivare": public_snippet(item.get("publisher"), 100) or parsed.hostname,
        "publicerad": publication(item.get("published")),
        "typ": item.get("type", "sökutdrag"),
        "datumkälla": item.get("date_source"),
        "lanseringsbesked": item.get("release_confirmation"),
        "källdomän": publisher_host or parsed.hostname,
    }


async def search_news(query, keywords, today_only, today):
    world = bool(WORLD_NEWS & set(re.findall(r"\w+", query.lower())))
    if not keywords:
        section = ""
        if world:
            section = "utrikes"
        elif re.search(r"\b(sverige|svensk\w*)\b", query, re.I):
            section = "inrikes"
        results = await retrieve_safely(swedish_news, section)
        ranked = rank_news(results or [], today_only, today)
        if ranked:
            return ranked
        if section:
            topic = "världsnyheter" if world else "Sverige"
            results = await retrieve_safely(google_news, f"{topic} when:2d", True)
        else:
            parameters = {"hl": "sv", "gl": "SE", "ceid": "SE:sv"}
            results = await retrieve_safely(google_news_entries, "https://news.google.com/rss", parameters)
        return rank_news(results or [], today_only, today)

    window = "when:2d" if today_only else "when:14d"
    local, international = await asyncio.gather(
        retrieve_safely(google_news, f"{keywords} {window}", True),
        retrieve_safely(google_news, f"{keywords} {window}"),
    )
    candidates = (local or []) + (international or [])
    ranked = rank_news(sort_sources(keywords, candidates, False), today_only, today)
    if ranked:
        return ranked
    retry = await retrieve_safely(google_news, keywords)
    return rank_news(sort_sources(keywords, retry or [], False), today_only, today)


def rank_news(items, today_only, today):
    earliest = today if today_only else (date.fromisoformat(today) - timedelta(days=13)).isoformat()
    dated = []
    for item in items:
        day = publication(item.get("published"))
        if day and earliest <= day <= today:
            dated.append(item)
    return sorted(dated, key=lambda item: (
        item.get("type") == "utgivarflöde", publication(item["published"]),
    ), reverse=True)


class PublicSearch:
    def __init__(self, retrieve=None, read_source=read_public_source):
        self.retrieve = retrieve
        self.read_source = read_source

    async def search(self, query, address=None):
        if safe_text(query) != query or re.search(r"://|AIza[\w-]{30,}|@|(?:^|\s)[A-Za-z]:\\", query):
            return {"status": "ogiltig_sokfras", "fakta": "Använd enbart offentliga sökord."}
        today = datetime.now(timezone_info("Europe/Stockholm")).date().isoformat()
        today_only = bool(TODAY.search(query))
        is_news = bool(NEWS.search(query))
        release = bool(RELEASE.search(query))
        version = bool(VERSION_REQUEST.search(query))
        repo = GITHUB_REPO.search(query) if version else None
        trace("public_lookup_started", today_only=today_only,
              mode="direct" if address else "news" if is_news else "search")
        candidates = []
        if address:
            verified = await retrieve_safely(self.read_source, address)
            if verified and verified.get("title") and not verified.get("published"):
                host = urlsplit(verified["href"]).hostname
                title = verified["title"].split(" - ", 1)[0].replace('"', "")[:140]
                dates = await retrieve_safely(google_news, f'site:{host} "{title}"')
                for match in dates or []:
                    site = urlsplit(match.get("site") or "").hostname
                    index_title = (match.get("title") or "").split(" - ", 1)[0]
                    if (site or "").removeprefix("www.") == host.removeprefix("www.") and index_title.casefold() == title.casefold():
                        verified["published"] = match["published"]
                        verified["date_source"] = match["href"]
                        break
            candidates = [verified] if verified else []
        elif self.retrieve:
            candidates = await retrieve_safely(self.retrieve, query) or []
        elif is_news:
            candidates = await search_news(query, news_keywords(query), today_only, today)
        elif repo:
            official = await retrieve_safely(github_latest, repo[1])
            candidates = [official] if official else []
        else:
            release_terms = RELEASE.sub("", query).strip(" ?!")
            keywords = " ".join(term for term in release_terms.split() if term.lower() not in STOP)
            dated_query = f"{keywords} now available release" if release else query
            news, web = await asyncio.gather(
                retrieve_safely(google_news, dated_query), retrieve_safely(search_web, query),
            )
            if release or version:
                candidates = sort_sources(query, (news or []) + (web or []), release)
            else:
                # The search service already has the best hit first.
                candidates = (web or []) + sort_sources(query, news or [], False)
            if release and not any(item.get("release_confirmation") for item in candidates):
                followup = await retrieve_safely(google_news, f'{keywords} "out now"')
                candidates = sort_sources(query, candidates + (followup or []), True)
            if version:
                candidates = [
                    item for item in candidates
                    if VERSION_NUMBER.search(item.get("title") or "")
                    and VERSION_EVIDENCE.search(item.get("title") or "")
                ]
        sources = []
        seen = set()
        for item in candidates:
            if not (source := format_source(item)) or source["url"] in seen:
                continue
            if today_only and source["publicerad"] != today:
                continue
            seen.add(source["url"])
            sources.append(source)
            if len(sources) == 4:
                break
        if not sources:
            trace("public_lookup_finished", status="ej_verifierat", count=0)
            return {"status": "ej_verifierat", "fakta": "Hittade inga relevanta källor som jag kunde kontrollera."}
        result = {
            "status": "soktraffar",
            "datum": today,
            "kallor": sources,
        }
        if not address and not self.retrieve and not is_news and release and not any(item["lanseringsbesked"] for item in sources):
            result["status"] = "ej_verifierat"
            result["fakta"] = "Träffarna bekräftar inte tillgänglighet. Skilj planer från genomförd lansering."
        if version and not address and not self.retrieve and not repo:
            result["status"] = "ej_verifierat"
            result["fakta"] = "Sökutdragen räcker inte för att bekräfta vilken version utgivaren anger som den senaste."
        trace("public_lookup_finished", status=result["status"], count=len(sources))
        return result
