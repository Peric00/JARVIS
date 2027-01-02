"""Web search without a key or an account, through two search services' own free entrances.

Parallel answers first and Exa is the reserve. Both are meant for programs, so nothing pretends to be a person and no
robot check is passed by. Only the search words are sent: no name, no memory and nothing else about the user.
(Bing's RSS search was used before. Since December 2026 it answers many Swedish searches with unrelated pages.)
"""

import json
import re
from time import monotonic
from uuid import uuid4

import httpx

from jarvis.live_trace import trace
from jarvis.public_source import bounded_body
from jarvis.web_trail import YEAR, site, telling_words

PARALLEL = "https://search.parallel.ai/mcp"
EXA = "https://mcp.exa.ai/mcp"
MAX_BYTES = 1_500_000
MAX_EXCERPT = 2_500
# Lets the service count our searches together. Random for each start, never saved and says nothing about the user.
SESSION = uuid4().hex
HEADERS = {"Accept": "application/json, text/event-stream", "User-Agent": "personal-assistant/1.0"}
MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\([^)\s]*\)")


RESTING = {}  # address of a service -> when it may be asked again


class SearchFull(ValueError):
    """The free quota is used up. Asking again would only take time, and the service has said when it is over."""


def minutes_left():
    """Minutes until one of the services may be asked again."""
    return max(1, round((min(RESTING.values(), default=0) - monotonic()) / 60))


def rest(url, response):
    """Nobody asks this service again until the time that it says itself, or for a minute when it says nothing."""
    wait = response.headers.get("retry-after", "")
    RESTING[url] = monotonic() + min(int(wait) if wait.isdigit() else 60, 3600)
    raise SearchFull("The search service takes no more searches")


def call_tool(url, name, arguments, timeout=4):
    """The text a search service answers with. Raises httpx.HTTPError or ValueError when there is no answer."""
    if RESTING.get(url, 0) > monotonic():
        raise SearchFull("The search service is resting")
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False, headers=HEADERS) as client:
        with client.stream("POST", url, json=request) as response:
            if response.status_code == 429:
                rest(url, response)
            body = bounded_body(response, MAX_BYTES)
    data = [line[5:] for line in body.splitlines() if line.startswith("data:")]  # An event stream or plain JSON.
    result = json.loads(data[-1] if data else body).get("result") or {}
    if any(name.casefold().endswith("ratelimited") and full for name, full in (result.get("_meta") or {}).items()):
        rest(url, response)  # Exa says it in an answer that otherwise looks like any other.
    texts = [part["text"] for part in result.get("content", []) if isinstance(part.get("text"), str)]
    if result.get("isError") or not texts:
        raise ValueError("The search service gave no result")
    return "\n".join(texts)


def excerpt(text):
    return " ".join(MARKDOWN_LINK.sub(r"\1", text).split())[:MAX_EXCERPT]


def hit(title, url, text, published):
    return {"title": " ".join((title or url).split()), "href": url, "body": excerpt(text or title or ""),
            "published": published, "type": "sökutdrag"}


def parallel(objective, queries):
    answer = json.loads(call_tool(PARALLEL, "web_search", {
        "objective": objective, "search_queries": queries[:3], "session_id": SESSION}))
    return [hit(item.get("title"), item["url"], " … ".join(item.get("excerpts") or []), item.get("publish_date"))
            for item in answer["results"] if isinstance(item.get("url"), str)]


def keywords(question):
    """The names, things, numbers and dates of a question, in its own order."""
    telling = telling_words(question)
    words = re.findall(r"[^\W_]+", question)
    return " ".join(word for place, word in enumerate(words)
                    if word.casefold() in telling or word.isdigit() or place and word[0].isupper())


def exa(objective, _queries):
    """Asked once, because the free quota is small. Seen 2027-01-02: for a whole question with a year it put a cup from
    2022 first, and for the key words the right one from 2026."""
    query = YEAR.search(objective) and keywords(objective) or objective
    answer = call_tool(EXA, "web_search_exa", {"query": query, "numResults": 8})
    found = []
    for part in re.split(r"(?:^|\n---\n)\s*(?=Title: )", answer):
        field = dict(re.findall(r"^(Title|URL|Published): (.+)$", part, re.M))
        if "URL" in field and site(field["URL"]) != "exa.ai":  # Its own pages are empty without their scripts.
            date = field.get("Published")
            found.append(hit(field.get("Title"), field["URL"], part.partition("Highlights:")[2],
                             None if date == "N/A" else date))
    return found


def search_web(objective, queries=()):
    """Search hits, the best first. An empty list means that both services answered without any hit."""
    failure, full = None, 0
    for service in (parallel, exa):
        try:
            found = service(objective, list(queries) or [objective])
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as error:
            failure = error
            trace("search_service_failed", service=service.__name__, error=type(error).__name__)
            full += isinstance(error, SearchFull)
            continue
        if found:
            return found[:10]
    if full == 2:
        raise SearchFull("Both search services are resting")
    if failure:
        raise ValueError("No search service answered") from failure
    return []
