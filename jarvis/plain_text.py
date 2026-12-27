"""Remove code, diffs and logs from texts that are shown or spoken in a conversation.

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
