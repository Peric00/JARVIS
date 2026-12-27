// Prevent accidental zoom in JARVIS itself, on iPhone where iOS allows it. Safari reports pinch
// gestures as gesture* events and two-finger touch moves; double-tap zoom is turned off with
// touch-action in styles.css. Agent previews are separate pages in a frame and are not affected.
// The system's own accessibility (text size, iOS Zoom) keeps working.
export function preventAccidentalZoom(target: Document = document) {
  const block = (event: Event) => event.preventDefault();
  for (const type of ["gesturestart", "gesturechange", "gestureend"]) {
    target.addEventListener(type, block, { passive: false });
  }
  target.addEventListener("touchmove", (event) => {
    if ((event as TouchEvent).touches.length > 1) event.preventDefault();
  }, { passive: false });
}
