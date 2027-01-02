import { useRef, useState } from "react";
import Fold from "./Fold";
import Icon from "./Icon";
import type { Source } from "./plainTalk";

// Where an answer comes from. Hidden until you ask for it, and never read aloud.
export default function Sources({ items }: { items: Source[] }) {
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  if (!items.length) return null;
  const toggle = () => {
    setOpen(!open);
    // The newest answer is at the bottom of the log: bring the links into view when they have unfolded.
    if (!open) window.setTimeout(() => list.current?.scrollIntoView({ block: "nearest" }), 560);
  };
  return (
    <div className="sources">
      <button type="button" className="sources-button" aria-expanded={open} onClick={toggle}>
        Källor<Icon name="chevron" size={13} />
      </button>
      <Fold open={open}>
        <ul className="sources-list" ref={list}>
          {items.map(({ title, url }) => (
            <li key={url}>
              <a href={url} target="_blank" rel="noopener noreferrer" title={url}>
                {title || siteName(url)}{title && title !== siteName(url) && <small>{siteName(url)}</small>}
              </a>
            </li>
          ))}
        </ul>
      </Fold>
    </div>
  );
}

function siteName(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "källan";
  }
}
