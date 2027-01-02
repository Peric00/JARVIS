// The conversation never shows raw code, diffs or logs, not even in messages that are already on screen. The server
// has the same rules (jarvis/plain_text.py); here they also cover what Gemini itself writes and older messages.
export const DETAILS = "Detaljerna finns i journalen.";

const FENCED = /^[ \t]*(```|~~~)[^]*?(?:^[ \t]*\1[ \t]*$|$(?![^]))/gm;
// From here on the text is an agent's instruction, which can hold a whole diff.
const INSTRUCTION = /^(?:Första instruktionen:|You are an independent, read-only|Make this change to the existing result|Find and fix this problem|Run the project's tests)[^]*/m;
const DIFF_START = /^(?:diff --git |index [0-9a-f]{7,}\.\.|--- (?:a\/|\/dev\/null)|\+\+\+ (?:b\/|\/dev\/null)|@@ )/;
const DIFF_LINE = /^(?:[+-]|\s|@@ |\\ No newline|(?:new|deleted) file mode|similarity index|rename (?:from|to))/;
const LOG_LINE = /^\s*(?:\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d|\[?(?:ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE|FATAL)\b[\]:]?|npm (?:ERR!|WARN)|Traceback \(most recent call last\)|File "[^"]+", line \d+|at \S.*[:(]\S*:\d+|\w+(?:Error|Exception): |(?:FAIL|PASS|✓|✗|×|❯)\s+\S+|\$ \S)/;
const CODE_LINE = /^\s*(?:(?:import|from) [\w{*."'].*(?: import | from |;|").*|import [\w.]+(?: as \w+)?|#include\b|#!\/|<\/?\w+[^>]*>|(?:export |public |private |static |async )*(?:const|let|var|function|def|class|interface|enum) [\w${[]+.*[=({:;]|return\b.*|(?:if|for|while|switch|try|else|elif|catch|except)\b.*[{;:]|"[\w-]+"\s*:\s*.+|[\w.$[\]]+\s*(?:=|\+=|=>)\s*\S*["'({[].*|[\w.$]+\(.*\)[;,]?|[{}[\]()]+[;,]?|.*[;{}])\s*$/;

function withoutDiffs(lines: string[]) {
  let inside = false;
  return lines.filter((line) => {
    if (DIFF_START.test(line)) inside = true;
    else if (inside && line.trim() && !DIFF_LINE.test(line)) inside = false;
    return !inside;
  });
}

const filled = (lines: string[]) => lines.filter((line) => line.trim()).length;

export function withoutCode(text: string): string {
  if (!text.trim()) return text;
  const original = text.replace(/\r\n/g, "\n");
  const lines = withoutDiffs(original.replace(FENCED, "").replace(INSTRUCTION, "").split("\n"))
    .filter((line) => !LOG_LINE.test(line) && !CODE_LINE.test(line));
  // A single word such as `NEXUS` is a name. Anything longer or with symbols is code.
  const clean = lines.join("\n").replace(/`([^`\n]*)`/g, (_, word: string) =>
    /^[\p{L}\p{N}_-]{1,40}$/u.test(word.trim()) ? word.trim() : "koden").replace(/\n{3,}/g, "\n\n").trim();
  if (filled(lines) === filled(original.split("\n"))) return clean;
  return clean ? `${clean}\n${DETAILS}` : DETAILS;
}

export type Source = { title: string; url: string };

// Web addresses and source lists never stand in an answer: they are behind the button "Källor" (see Sources.tsx).
// The same rules as split_sources in jarvis/plain_text.py.
const ADDRESS = /https?:\/\/[^\s<>"|]+[^\s<>"|.,;:!?)\]}'*_]/g;
const NAMED_LINK = /!?\[([^\]\n]*)\]\(\s*<?(https?:\/\/(?:[^()\s<>]|\([^()\s]*\))+)>?[^)\n]*\)/g;
const SOURCE_HEADING = /^[^\p{L}\p{N}]*(?:primär)?(?:käll(?:a|or|orna|förteckning|hänvisningar)|sources?|references|referenser|länkar)(?: från webbsökningen)?[^\p{L}\p{N}]*$/iu;
const SOURCE_LINE = /^[^\p{L}\p{N}]*(?:primär)?(?:käll(?:a|or)|sources?|läs mer|länk(?:ar)?)[*_ ]*:/iu;
const LIST_ITEM = /^\s*(?:[-*•–]|\d+[.)]|\[\d+\])\s/;
const MAX_SOURCES = 12;

const hasAddress = (line?: string) => !!line && line.search(ADDRESS) >= 0;

export function splitSources(text: string): { text: string; sources: Source[] } {
  if (!/https?:\/\//.test(text)) return { text, sources: [] };
  const found = new Map<string, string>();
  const keep = (url: string, title = "") => {
    const clean = title.replace(/[*_`[\]]/g, "").replace(/\s+/g, " ").replace(/^[\s\-–—•·:|()<>]+|[\s\-–—•·:|()<>]+$/g, "");
    if (!found.get(url)) found.set(url, clean.slice(0, 160));
  };
  const named = (_: string, title: string, url: string) => {
    keep(url, title.startsWith("http") ? "" : title);
    return title.startsWith("http") ? "" : title;
  };
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const kept: string[] = [];
  let listing = false, title = "";
  lines.forEach((line, index) => {
    const address = hasAddress(line);
    if (SOURCE_HEADING.test(line) && lines.slice(index + 1, index + 4).some(hasAddress)) {
      listing = true;
      title = "";
      return;
    }
    if (listing) {
      // The list goes on over titles, addresses and empty lines, until ordinary text begins.
      if (address || !line.trim() || LIST_ITEM.test(line) || hasAddress(lines[index + 1])) {
        const rest = line.replace(NAMED_LINK, (...match) => { named(match[0], match[1], match[2]); return ""; });
        for (const match of rest.matchAll(ADDRESS)) keep(match[0], rest.slice(0, match.index).replace(LIST_ITEM, "") || title);
        title = address ? "" : line.replace(LIST_ITEM, "");
        return;
      }
      listing = false;
    }
    if (!address) {
      kept.push(line);
      return;
    }
    const clean = line.replace(NAMED_LINK, named);
    for (const match of clean.matchAll(ADDRESS)) keep(match[0]);
    if (SOURCE_LINE.test(line)) return;
    const words = clean.replace(ADDRESS, "").replace(/[(\[<]\s*[)\]>]/g, "").replace(/(?<=\S)[ \t]{2,}/g, " ")
      .replace(/[ \t]+([.,;:!?)])/g, "$1").trimEnd();
    if (/[\p{L}\p{N}]/u.test(words)) kept.push(words);
  });
  return {
    text: kept.join("\n").replace(/\n{3,}/g, "\n\n").trim(),
    sources: [...found].slice(0, MAX_SOURCES).map(([url, name]) => ({ url, title: name || url.split("/")[2].replace(/^www\./, "") })),
  };
}
