import { useEffect, type RefObject } from "react";

// The measured audio level changes up to fifty times a second during a call. It goes straight to the orb and the
// waveform and is never React state: as state it rendered every page of the app again for each change, also the
// hidden ones, and kept the phone's processor busy for as long as JARVIS spoke (measured 2026-12-27).
export class AudioLevel {
  value = 0;
  private watchers = new Set<() => void>();

  set = (value: number) => {
    if (value === this.value) return;
    this.value = value;
    for (const changed of this.watchers) changed();
  };

  watch(changed: () => void) {
    this.watchers.add(changed);
    return () => { this.watchers.delete(changed); };
  }
}

// Keeps --level on the element, at most once per frame and not at all while the element cannot be seen.
export function useLevelStyle(box: RefObject<HTMLElement | null>, level: AudioLevel, paused: boolean) {
  useEffect(() => {
    const node = box.current;
    if (!node) return;
    let frame = 0;
    const write = () => {
      frame = 0;
      node.style.setProperty("--level", String(level.value));
    };
    write();
    if (paused) return;
    const unwatch = level.watch(() => { frame ||= requestAnimationFrame(write); });
    return () => {
      unwatch();
      cancelAnimationFrame(frame);
    };
  }, [box, level, paused]);
}
