import { startTransition, useEffect, useState, type CSSProperties, type ReactNode } from "react";
import Icon from "./Icon";

export type Page = "home" | "agents";

// The floating glass navigation: JARVIS, AI-agenter, Notiser, Minne, Inställningar. The two pages
// (the voice view and the agent control centre) are switched here without touching the voice call;
// notices, memory and settings open their own dialogs as before. A light glides to the active item.
const ORDER = ["home", "agents", "notices", "memory", "settings"];

function openDialog() {
  return document.querySelector<HTMLDialogElement>("dialog[open][data-nav]")?.dataset.nav;
}

function closeDialogs() {
  document.querySelectorAll<HTMLDialogElement>("dialog[open][data-nav]").forEach((dialog) => dialog.close());
}

export default function CommandBar({ page, onPage, children }: {
  page: Page;
  onPage: (page: Page) => void;
  children: ReactNode;
}) {
  const [dialog, setDialog] = useState<string>();
  // The tapped item lights up at once. The page or the sheet it opens is built right after that.
  const [pressed, setPressed] = useState<string>();

  useEffect(() => {
    // Dialogs open and close inside their own components; watching their "open" attribute is cheap
    // and needs no changes to how they work.
    const watch = new MutationObserver(() => {
      const opened = openDialog();
      setDialog(opened);
      if (opened) setPressed(undefined);
    });
    watch.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["open"] });
    setDialog(openDialog());
    return () => watch.disconnect();
  }, []);

  useEffect(() => setPressed(undefined), [page]);

  const active = pressed ?? dialog ?? page;
  const item = (target: Page, icon: "orb" | "agents", label: string, name: string) => (
    <button
      type="button"
      className="icon-button nav-item"
      data-nav={target}
      aria-label={label}
      aria-current={active === target ? "page" : undefined}
      onClick={() => { closeDialogs(); startTransition(() => onPage(target)); }}
    >
      <Icon name={icon} />
      <span className="nav-label" aria-hidden="true">{name}</span>
    </button>
  );

  return (
    <nav className="command-bar" aria-label="Huvudmeny" data-active={active}
      onClickCapture={(event) => setPressed((event.target as Element).closest<HTMLElement>("button.nav-item")?.dataset.nav)}>
      <span className="command-light" aria-hidden="true"
        style={{ "--active": Math.max(0, ORDER.indexOf(active)) } as CSSProperties} />
      {item("home", "orb", "JARVIS röstvy", "JARVIS")}
      {item("agents", "agents", "AI-agenter", "AI-agenter")}
      {children}
    </nav>
  );
}
