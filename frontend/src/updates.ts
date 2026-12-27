import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./assistantApi";

// A Home Screen app on the iPhone is often woken from memory instead of loaded again, so it can keep
// running an older interface long after a publish. The running build is compared with the server's
// index page whenever the app is opened or shown, and the page reloads only while no call is running.
// Push subscriptions (service worker registration), settings (localStorage) and the microphone choice
// are not touched by a reload.

const CHECK_EVERY_MS = 30 * 60 * 1000;
const bundle = /\/assets\/index-([\w-]+)\.js/;

export const frontendCommit = typeof __JARVIS_COMMIT__ === "string" ? __JARVIS_COMMIT__ : "okänd";

// The hashed script name changes with every change to the interface.
export function runningBuild() {
  const script = document.querySelector<HTMLScriptElement>('script[type="module"][src*="/assets/index-"]');
  return script ? bundle.exec(script.src)?.[1] ?? null : null;
}

export async function latestBuild(signal?: AbortSignal) {
  // "/" (not /index.html) is never answered from the service worker's cache, and no-store skips the
  // HTTP cache, so this is the page the server gives a fresh start.
  const response = await fetch("/", { cache: "no-store", credentials: "same-origin", signal });
  if (!response.ok) throw new Error("Servern svarade inte.");
  return bundle.exec(await response.text())?.[1] ?? null;
}

export type UpdateState = {
  frontend: string | null;
  server: string | null;
  available: boolean;
  checking: boolean;
  note: string;
  check: () => Promise<void>;
  install: () => void;
};

export function useUpdates(callActive: boolean): UpdateState {
  const running = useRef(runningBuild()).current;
  const [server, setServer] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);
  const [checking, setChecking] = useState(false);
  const [note, setNote] = useState("");
  const target = useRef<string | null>(null);
  const active = useRef(callActive);
  active.current = callActive;

  const reload = useCallback((target?: string | null) => {
    // Never during a voice call: the update waits until the call has ended.
    if (active.current) return false;
    if (target) {
      // At most one automatic reload towards the same version, so a stale cache can never loop.
      try {
        if (sessionStorage.getItem("jarvis.reloadedFor") === target) return false;
        sessionStorage.setItem("jarvis.reloadedFor", target);
      } catch { /* Without storage, reload once anyway. */ }
    }
    void navigator.serviceWorker?.getRegistration().then((registration) => registration?.update()).catch(() => {});
    location.reload();
    return true;
  }, []);

  const check = useCallback(async (manual = false) => {
    if (!running) {
      if (manual) setNote("Utvecklingsläge: uppdateringar hämtas av Vite.");
      return;
    }
    setChecking(true);
    try {
      const [latest, version] = await Promise.all([
        latestBuild(),
        api("/version").then((response) => response.json()).catch(() => ({ server: null })),
      ]);
      setServer(typeof version.server === "string" ? version.server : null);
      const newer = latest !== null && latest !== running;
      setAvailable(newer);
      target.current = latest;
      if (newer && !manual && !document.hidden) reload(latest);
      if (manual) setNote(newer ? "En ny version finns." : "Du har den senaste versionen.");
    } catch {
      if (manual) setNote("Kunde inte kontrollera uppdateringar just nu.");
    } finally {
      setChecking(false);
    }
  }, [reload, running]);

  useEffect(() => {
    void check();
    const shown = () => { if (!document.hidden) void check(); };
    const restored = (event: PageTransitionEvent) => { if (event.persisted) void check(); };
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("pageshow", restored);
    window.addEventListener("online", shown);
    const timer = window.setInterval(shown, CHECK_EVERY_MS);
    return () => {
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("pageshow", restored);
      window.removeEventListener("online", shown);
      window.clearInterval(timer);
    };
  }, [check]);

  // An update found during a call is installed the next time the app is hidden or shown without a call.
  useEffect(() => {
    if (!available) return;
    const later = () => { if (!active.current) reload(target.current); };
    document.addEventListener("visibilitychange", later);
    return () => document.removeEventListener("visibilitychange", later);
  }, [available, reload]);

  return {
    frontend: running ? `${frontendCommit} · ${running}` : null,
    server,
    available,
    checking,
    note,
    check: () => check(true),
    install: () => {
      if (!reload()) setNote("Uppdateringen installeras när samtalet har avslutats.");
    },
  };
}
