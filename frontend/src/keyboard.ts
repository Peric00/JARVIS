// iOS keeps the page's size when the keyboard opens and only shrinks the visual viewport, so a sheet at the
// bottom would lie behind the keyboard. The style sheet reads --keyboard and lifts what is being written in.
const SMALLEST_KEYBOARD = 120; // Less than this is the browser's own bars moving.

export function followKeyboard() {
  const view = window.visualViewport;
  if (!view) return;
  const root = document.documentElement;
  const update = () => {
    const hidden = Math.round(window.innerHeight - view.height - view.offsetTop);
    const open = view.scale === 1 && hidden > SMALLEST_KEYBOARD;
    root.style.setProperty("--keyboard", open ? `${hidden}px` : "0px");
    root.toggleAttribute("data-keyboard", open);
    return open;
  };
  view.addEventListener("scroll", update);
  view.addEventListener("resize", () => {
    if (update()) document.activeElement?.scrollIntoView({ block: "center" });
  });
}
