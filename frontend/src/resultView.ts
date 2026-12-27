import { useSyncExternalStore } from "react";

// What the interface shows about one agent result: the real preview (only if the server built
// one) and the notice JARVIS should present by voice. Nothing here is invented.
export type ResultView = {
  preview?: { url: string; project: string; name: string };
  present?: string; // A notice id that JARVIS should start talking about.
  requested?: boolean; // The user tapped "Läs upp": read it now, even instead of a running call.
};

let state: ResultView = {};
const listeners = new Set<() => void>();

function emit(next: ResultView) {
  state = next;
  listeners.forEach((listener) => listener());
}

export function showPreview(preview: ResultView["preview"]) {
  emit({ ...state, preview });
}

export function closePreview() {
  emit({ ...state, preview: undefined });
}

export function presentNotice(id: string) {
  emit({ ...state, present: id });
}

// "Läs upp" on an opened notice: the user asks JARVIS to read it again. Nothing new is stored.
export function readNotice(id: string) {
  emit({ ...state, present: id, requested: true });
}

export function presentationStarted() {
  emit({ ...state, present: undefined, requested: undefined });
}

export function useResultView() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
  );
}
