"""Remove code, diffs, logs and web addresses from texts that are shown or spoken in a conversation.

The conversation gets a short summary. The details stay in the journal on the agent page.
The interface has the same rules for texts that are already on screen (frontend/src/plainTalk.ts).
"""

import re

DETAILS = "Detaljerna finns i journalen."

FENCED = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1[ \t]*$|\Z)", re.M | re.S)
# From here on the text is an agent's instruction, which can hold a whole diff.
INSTRUCTION = re.compile(r"^(?:Första instruktionen:|You are an independent, read-only|Make this change to the existing result|"
                         r"Find and fix this problem|Run the project's tests).*\Z", re.M | re.S)
DIFF_START = re.compile(r"^(?:diff --git |index [0-9a-f]{7,}\.\.|--- (?:a/|/dev/null)|\+\+\+ (?:b/|/dev/null)|@@ )")
DIFF_LINE = re.compile(r"^(?:[+-]|\s|@@ |\\ No newline|(?:new|deleted) file mode|similarity index|rename (?:from|to))")
LOG_LINE = re.compile(
    r"^\s*(?:\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d|\[?(?:ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE|FATAL)\b[\]:]?|npm (?:ERR!|WARN)|"
    r"Traceback \(most recent call last\)|File \"[^\"]+\", line \d+|at \S.*[:(]\S*:\d+|\w+(?:Error|Exception): |"
    r"(?:FAIL|PASS|✓|✗|×|❯)\s+\S+|\$ \S)")
CODE_LINE = re.compile(
    r"^\s*(?:(?:import|from) [\w{*.\"'].*(?: import | from |;|\").*|import [\w.]+(?: as \w+)?|#include\b|#!/|</?\w+[^>]*>|"
    r"(?:export |public |private |static |async )*(?:const|let|var|function|def|class|interface|enum) [\w${\[]+.*[=({:;]|"
    r"return\b.*|(?:if|for|while|switch|try|else|elif|catch|except)\b.*[{;:]|"
    r"\"[\w-]+\"\s*:\s*.+|[\w.$\[\]]+\s*(?:=|\+=|=>)\s*\S*[\"'({\[].*|[\w.$]+\(.*\)[;,]?|[{}\[\]()]+[;,]?|.*[;{}])\s*$")
INLINE = re.compile(r"`([^`\n]*)`")
PATH = re.compile(r"(?<![\w/:.])(?:[A-Za-z]:)?[\w.@-]*(?:[\\/][\w.@-]+)+\.\w{1,5}(?::\d+)*")
TEST_NAME = re.compile(r"(?:[\w.@-]*[\\/])*[\w-]+\.(?:test|spec)\.\w{1,5}\b")
COMMIT = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{12,40}\b")


def _without_diffs(lines):
    """Keep the lines that do not belong to a diff. A diff ends at the first line that cannot be part of it."""
    kept, inside = [], False
    for line in lines:
        if DIFF_START.match(line):
            inside = True
        elif inside and line.strip() and not DIFF_LINE.match(line):
            inside = False
        if not inside:
            kept.append(line)
    return kept


def _inline(match):
    # A single word such as `NEXUS` or `health` is a name. Anything longer or with symbols is code.
    word = match[1].strip()
    return word if re.fullmatch(r"[\w-]{1,40}", word) else "koden"


def without_code(text):
    """The text without code, diffs and logs. A short note says where the details are when something was removed."""
    if not isinstance(text, str) or not text.strip():
        return ""
    original = text.replace("\r\n", "\n")
    text = INSTRUCTION.sub("", FENCED.sub("", original))
    lines = [line for line in _without_diffs(text.split("\n")) if not (LOG_LINE.match(line) or CODE_LINE.match(line))]
    removed = len([line for line in lines if line.strip()]) < len([line for line in original.split("\n") if line.strip()])
    clean = re.sub(r"\n{3,}", "\n\n", INLINE.sub(_inline, "\n".join(lines))).strip()
    if removed:
        clean = f"{clean}\n{DETAILS}" if clean else DETAILS
    return clean


def short_summary(text, limit=300):
    """One short paragraph for the voice: no code, paths or commit numbers, and only whole sentences when possible."""
    clean = " ".join(without_code(text).replace(DETAILS, " ").split())
    clean = COMMIT.sub("en commit", PATH.sub("en fil", TEST_NAME.sub("ett test", clean)))
    if len(clean) <= limit:
        return clean
    cut = clean[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end >= limit // 3 else cut.rsplit(" ", 1)[0] + " …"


ADDRESS = re.compile(r"https?://[^\s<>\"|]+[^\s<>\"|.,;:!?)\]}'*_]")
NAMED_LINK = re.compile(r"!?\[([^\]\n]*)\]\(\s*<?(https?://(?:[^()\s<>]|\([^()\s]*\))+)>?[^)\n]*\)")
SOURCE_HEADING = re.compile(r"^[\W_]*(?:primär)?(?:käll(?:a|or|orna|förteckning|hänvisningar)|sources?|references|referenser|länkar)\b"
                            r"(?: från webbsökningen)?[\W_]*$", re.I)
SOURCE_LINE = re.compile(r"^[\W_]*(?:primär)?(?:käll(?:a|or)|sources?|läs mer|länk(?:ar)?)[*_ ]*:", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*•–]|\d+[.)]|\[\d+\])\s")
MAX_SOURCES = 12


def split_sources(text):
    """(text without web addresses and source lists, [{"titel", "url"}]). The sources are shown behind a button."""
    sources = {}

    def keep(url, title=""):
        title = " ".join(re.sub(r"[*_`\[\]]", "", title).split()).strip(" -–—•·:|()<>")
        if url not in sources or not sources[url]:
            sources[url] = title[:160]

    def named(match):
        keep(match[2], "" if match[1].startswith("http") else match[1])
        return match[1] if not match[1].startswith("http") else ""

    lines, kept, listing, title = text.replace("\r\n", "\n").split("\n"), [], False, ""
    for index, line in enumerate(lines):
        address = ADDRESS.search(line)
        if SOURCE_HEADING.match(line) and any(ADDRESS.search(later) for later in lines[index + 1:index + 4]):
            listing, title = True, ""
            continue
        if listing:
            # The list goes on over titles, addresses and empty lines, until ordinary text begins.
            follows = any(ADDRESS.search(later) for later in lines[index + 1:index + 2])
            if address or not line.strip() or LIST_ITEM.match(line) or follows:
                for match in NAMED_LINK.finditer(line):
                    named(match)
                rest = NAMED_LINK.sub("", line)
                for match in ADDRESS.finditer(rest):
                    keep(match[0], LIST_ITEM.sub("", rest[:match.start()]) or title)
                title = "" if address else LIST_ITEM.sub("", line)
                continue
            listing = False
        if not address:
            kept.append(line)
            continue
        clean = NAMED_LINK.sub(named, line)
        for match in ADDRESS.finditer(clean):
            keep(match[0])
        if SOURCE_LINE.match(line):
            continue
        clean = re.sub(r"[(\[<]\s*[)\]>]", "", ADDRESS.sub("", clean))
        clean = re.sub(r"[ \t]+([.,;:!?)])", r"\1", re.sub(r"(?<=\S)[ \t]{2,}", " ", clean)).rstrip()
        if re.search(r"\w", clean):
            kept.append(clean)
    clean = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    found = [{"titel": title or re.sub(r"^www\.", "", url.split("/")[2]), "url": url} for url, title in sources.items()]
    return clean, found[:MAX_SOURCES]
