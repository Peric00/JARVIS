import { useEffect, useRef, useState, type ReactNode } from "react";

const FOLD_MS = 550;

// Opens and closes its content softly, so that nothing below it jumps. While it closes the last content stays.
export default function Fold({ open, wide, children }: { open: boolean; wide?: boolean; children: ReactNode }) {
  const last = useRef<ReactNode>(null);
  const first = useRef(true);
  const [moving, setMoving] = useState(false);
  const [present, setPresent] = useState(open);
  if (open) last.current = children;
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    setMoving(true);
    setPresent(true);
    const timer = window.setTimeout(() => { setMoving(false); setPresent(open); }, FOLD_MS);
    return () => window.clearTimeout(timer);
  }, [open]);
  return (
    <div className={wide ? "fold wide" : "fold"} data-open={open} data-moving={moving} inert={!open}>
      <div>{(open || present) && last.current}</div>
    </div>
  );
}
