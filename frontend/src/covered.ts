import { useEffect, useState } from "react";
import { afterPaint } from "./afterPaint";

// On a phone an open sheet (notices, memory, settings, an assignment) lies over the page. What moves behind it
// cannot be followed but still has to be drawn and blurred for every frame, so it rests until the sheet closes.
// On wide screens the sheet is a drawer beside a page that is still in view: there nothing is paused.
const PHONE = "(max-width: 760px) and (pointer: coarse)";
const SHEET_MS = 500;  // The sheet has slid in: until then the page is still in view, and the tap is answered first.

export function useCovered() {
  const [covered, setCovered] = useState(false);
  useEffect(() => {
    const phone = window.matchMedia(PHONE);
    let timer: number | undefined;
    const lies = () => phone.matches && !!document.querySelector("dialog[open]");
    const check = () => {
      if (lies()) {
        timer ??= window.setTimeout(() => setCovered(lies()), SHEET_MS);
      } else if (timer !== undefined) {
        window.clearTimeout(timer);
        timer = undefined;
        afterPaint(() => { if (!lies()) setCovered(false); });
      }
    };
    // A sheet can also be removed while it is open, so the nodes are watched as well as the attribute.
    const watch = new MutationObserver(check);
    watch.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });
    phone.addEventListener("change", check);
    check();
    return () => {
      window.clearTimeout(timer);
      watch.disconnect();
      phone.removeEventListener("change", check);
    };
  }, []);
  return covered;
}
