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
