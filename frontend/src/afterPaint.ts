// Runs the heavy part of a tap once the screen has shown that the tap was received.
export function afterPaint(work: () => void) {
  let done = false;
  const run = () => {
    if (done) return;
    done = true;
    work();
  };
  requestAnimationFrame(() => setTimeout(run));
  setTimeout(run, 120);  // Without frames, for example in a window that is hidden, the work still has to be done.
}

// The sheet disappears at once. Closing it for real makes the browser style the whole page again, so that comes after.
export function closeSheet(sheet: HTMLDialogElement | null) {
  if (!sheet?.open) return;
  sheet.dataset.closing = "";
  afterPaint(() => {
    sheet.close();
    delete sheet.dataset.closing;
  });
}
