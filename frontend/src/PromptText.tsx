import { useLayoutEffect, useRef, useState } from "react";

// The text of a question in the call. A long one scrolls inside its card; while more is hidden the
// last line fades out, so nobody approves something without seeing that there is more to read.
export default function PromptText({ text }: { text: string }) {
  const box = useRef<HTMLParagraphElement>(null);
  const [more, setMore] = useState(false);
  const measure = () => {
    const node = box.current;
    if (node) setMore(node.scrollHeight - node.scrollTop - node.clientHeight > 4);
  };
  useLayoutEffect(() => {
    measure();
    const watcher = new ResizeObserver(measure);
    if (box.current) watcher.observe(box.current);
    return () => watcher.disconnect();
  }, [text]);
  return <p ref={box} className="prompt-text" data-more={more} onScroll={measure}>{text}</p>;
}
