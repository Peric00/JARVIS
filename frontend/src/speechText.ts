const sentenceSegmenter = new Intl.Segmenter("sv", { granularity: "sentence" });

export function speechSegments(markdown: string): string[] {
  const paragraphs = markdown
    .replace(/\r\n?/g, "\n")
    .replace(/^ {0,3}(`{3,}|~{3,}).*\n[\s\S]*?(?:^ {0,3}\1[ \t]*$|(?![\s\S]))/gm,
      "\nKodexempel finns i textsvaret.\n")
    .replace(/^\s{0,3}\[[^\]\n]+\]:[^\n]+$/gm, "")
    .replace(/!?\[([^\]\n]*)\]\((?:[^()\n]|\([^()\n]*\))*\)/g, "$1")
    .replace(/!?\[([^\]\n]+)\]\[[^\]\n]*\]/g, "$1")
    .replace(/<?https?:\/\/[^\s<>]+/g, (url) => "länk" + (url.match(/[.!?]+$/)?.[0] ?? ""))
    .replace(/<\/?[a-z][^<>\n]*>/gi, "")
    .replace(/^ {0,3}(?:#{1,6}|[-+*]|\d+[.)])[ \t]+(.*)$/gm, "\n$1")
    .replace(/^ {0,3}>+[ \t]*/gm, "")
    .replace(/^\s*[-=_|: ]{3,}\s*$/gm, "")
    .replace(/([\p{L}\p{N}])_([\p{L}\p{N}])/gu, "$1 $2")
    .replace(/[*`_~#\[\]\\]|\p{Extended_Pictographic}|[\u200d\ufe0f]/gu, "")
    .replace(/\|/g, ", ")
    .replace(/&amp;/g, " och ")
    .replace(/\s*&\s*/g, " och ")
    .split(/\n[ \t]*\n/);
  const chunks: string[] = [];
  let pending = "";
  for (const paragraph of paragraphs) {
    const plain = paragraph.replace(/\s+/g, " ").trim();
    for (const { segment } of sentenceSegmenter.segment(plain)) {
      const sentence = segment.trim();
      if (!/[\p{L}\p{N}]/u.test(sentence)) continue;
      for (const word of sentence.split(" ")) {
        const spoken = word.length > 300 ? "en lång beteckning" : word;
        if (pending.length + spoken.length + 1 > 300 && pending) {
          chunks.push(pending);
          pending = "";
        }
        pending += pending ? " " + spoken : spoken;
      }
      if (pending.length >= 140) {
        chunks.push(pending);
        pending = "";
      }
    }
    if (pending && !/[.!?…]$/.test(pending)) pending += ".";
  }
  if (pending) chunks.push(pending);
  return chunks;
}
