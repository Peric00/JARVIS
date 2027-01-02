import { useEffect, useLayoutEffect, useRef } from "react";

// Text that melts from one wording into the next. The old word takes the width of the new one while it fades and the new
// one grows out of it, so the eye sees one movement. A beginning or an end that both share just glides along.
// Everything moves with transform and opacity only: the page is never laid out again and a change costs nothing while
// JARVIS speaks.
type Letter = { node: HTMLSpanElement; char: string; x: number };
const GLIDE_MS = 520;
const EASE = "cubic-bezier(.22, .75, .25, 1)";

// Which letters live on: the same beginning and the same end. Letters kept from the middle stood alone for a moment
// and made the word fall apart (seen frame by frame 2027-01-01).
function kept(before: Letter[], after: { char: string }[]) {
  const pairs = new Map<number, number>();  // new -> old
  const most = Math.min(before.length, after.length);
  let start = 0;
  while (start < most && before[start].char === after[start].char) { pairs.set(start, start); start++; }
  for (let end = 1; end <= most - start && before[before.length - end].char === after[after.length - end].char; end++)
    pairs.set(after.length - end, before.length - end);
  // One or two shared letters, as in "Lyssnar" and "Pratar", stood bright and alone while the rest changed.
  return pairs.size < 4 ? new Map<number, number>() : pairs;
}

// Where each letter stands, measured from the middle (or the left edge) of the real, invisible text.
function measure(sizer: HTMLElement, text: string, left: boolean) {
  const box = sizer.getBoundingClientRect();
  const words = sizer.firstChild;
  if (!box.width || !words) return null;
  const range = document.createRange();
  const origin = left ? box.left : box.left + box.width / 2;
  return {
    width: box.width,
    letters: [...text].map((char, index) => {
      range.setStart(words, index);
      range.setEnd(words, index + 1);
      return { char, x: range.getBoundingClientRect().left - origin };
    }),
  };
}

export default function LiveText({ text, left = false, still, onWidth }: {
  text: string;
  left?: boolean;
  still: boolean;  // Reduced motion: the words change with a short fade and nothing moves.
  onWidth?: (width: number, moving: boolean) => void;
}) {
  const sizer = useRef<HTMLSpanElement>(null);
  const stage = useRef<HTMLSpanElement>(null);
  const letters = useRef<Letter[]>([]);
  const current = useRef("");
  const width = useRef(0);

  const arrange = useRef((_moving: boolean) => {});
  arrange.current = (moving) => {
    const measured = measure(sizer.current!, text, left);
    if (!text) onWidth?.(0, moving);
    else if (!measured) return;  // Out of sight. It is arranged when it is shown.
    else onWidth?.(measured.width, moving);
    const places = measured?.letters ?? [];
    const calm = still || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pairs = current.current === text && letters.current.length === places.length
      ? new Map(places.map((_, index) => [index, index])) : moving ? kept(letters.current, places) : new Map<number, number>();
    current.current = text;
    // How much wider or narrower the words become. Bounded, so that a short word never flies apart.
    const ratio = width.current && measured ? Math.min(1.5, Math.max(0.66, measured.width / width.current)) : 1;
    width.current = measured?.width ?? 0;
    const living = new Set(pairs.values());
    letters.current.forEach((letter, index) => {
      if (living.has(index)) return;
      const from = getComputedStyle(letter.node);
      const gone = moving && letter.node.animate([
        { opacity: from.opacity, transform: from.transform },
        { opacity: 0, transform: calm ? from.transform : `translate(${letter.x * ratio}px, -0.2em)` },
      ], { duration: calm ? 160 : 230, easing: "cubic-bezier(.3, .5, .6, 1)", fill: "forwards" });
      if (gone) gone.onfinish = gone.oncancel = () => letter.node.remove();
      else letter.node.remove();
    });
    letters.current = places.map(({ char, x }, index) => {
      const old = pairs.has(index) ? letters.current[pairs.get(index)!] : undefined;
      const to = `translate(${x}px, 0)`;
      if (old) {
        if (Math.abs(old.x - x) > 0.05) {
          const from = getComputedStyle(old.node);
          const [opacity, transform] = [from.opacity, from.transform];
          old.node.getAnimations().forEach((animation) => animation.cancel());
          old.node.style.transform = to;
          if (moving && !calm) old.node.animate([{ opacity, transform }, { opacity: 1, transform: to }], { duration: GLIDE_MS, easing: EASE });
        }
        return { node: old.node, char, x };
      }
      const node = document.createElement("span");
      node.textContent = char;
      node.style.transform = to;
      stage.current!.append(node);
      if (moving) node.animate([
        { opacity: 0, transform: calm ? to : `translate(${x / ratio}px, 0.2em)` },
        { opacity: 1, transform: to },
      ], { duration: calm ? 200 : GLIDE_MS - 120, delay: calm ? 60 : 90 + Math.min(index * 5, 60), easing: EASE, fill: "backwards" });
      return { node, char, x };
    });
  };

  const first = useRef(true);
  useLayoutEffect(() => {
    arrange.current(!first.current);
    first.current = false;
  }, [text, left]);
  useEffect(() => {
    // Another text size, a font that has loaded, or the page being shown again.
    let known = sizer.current!.getBoundingClientRect().width;
    const watcher = new ResizeObserver(() => {
      const width = sizer.current?.getBoundingClientRect().width ?? 0;
      if (Math.abs(width - known) > 0.05 && (current.current === sizer.current?.textContent)) arrange.current(false);
      known = width;
    });
    watcher.observe(sizer.current!);
    return () => watcher.disconnect();
  }, []);

  return (
    <span className="live-text" data-left={left} aria-hidden="true">
      <span className="live-text-sizer" ref={sizer}>{text}</span>
      <span className="live-text-stage" ref={stage} />
    </span>
  );
}
