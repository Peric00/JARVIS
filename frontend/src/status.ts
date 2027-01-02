import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./assistantApi";
import { isTask, type AgentOverview } from "./agents";
import type { Phase } from "./useAssistant";

// What is shown under the orb: one word for what JARVIS really is doing, and one short line about it.
// Nothing is made up here. A step comes from the search itself, a tool from the proxy, an agent from its register.
export type StatusState = "offline" | "waiting" | "searching" | "speaking" | "thinking" | "listening" | "connecting" | "ready";
export type Status = { state: StatusState; title: string; detail: string };
export type Search = { step: string; startedAt: number; movedAt: number };

const TITLES: Record<StatusState, string> = {
  offline: "Frånkopplad", waiting: "Väntar på dig", searching: "Letar", speaking: "Pratar", thinking: "Tänker",
  listening: "Lyssnar", connecting: "Ansluter", ready: "Redo",
};
// The words of a search step are fixed on the server, but the line never shows more than this whatever comes.
const MAX_WORDS = 5;
const QUIET_MS = 15000;

const ACTS = new Set(["arbetar", "granskar", "research"]);

// One agent at work in the background: "Codex testar NEXUS".
export function agentLine(overview: AgentOverview | null): string {
  const cards = overview?.agenter ?? [];
  const asking = cards.filter((card) => card.godkännanden > 0);
  if (asking.length) return asking.length === 1 ? `${asking[0].namn} väntar på dig` : "Agenterna väntar på dig";
  const working = cards.filter((card) => ACTS.has(card.status));
  if (!working.length) return "";
  if (working.length > 2) return "Alla agenter arbetar";
  if (working.length === 2) return `${working[0].namn} och ${working[1].namn} arbetar`;
  const [card] = working;
  if (card.id === "hermes" || !isTask(card.uppdrag)) return `${card.namn} gör research`;
  const verb = /^[a-zåäö]+$/i.test(card.uppdrag.arbete) ? card.uppdrag.arbete.toLowerCase() : "arbetar";
  const project = card.uppdrag.projektnamn;
  return `${card.namn} ${verb}${project.length <= 14 && !/\s/.test(project) ? ` ${project}` : ""}`;
}

export function describe(now: {
  online: boolean;
  available: boolean;  // A call can be started (or is running).
  phase: Phase;
  search: Search | null;
  tool: string;
  webTool: boolean;  // The quick search: the long one has its own steps.
  asking: boolean;
  blocked: boolean;
  needsTap: "start" | "continue" | null;
  inLive: boolean;
  agents: AgentOverview | null;
}): Status {
  const say = (state: StatusState, detail = "") => ({ state, title: TITLES[state], detail });
  const idle = now.phase === "idle";
  if (!now.online) return say("offline", "Ingen anslutning");
  if (now.asking) return say("waiting", "Svara på frågan");
  if (now.phase === "permission") return say("waiting", "Tillåt mikrofonen");
  if (now.blocked && idle) return say("waiting", "Kontrollera körningen");
  if (now.search) return say("searching", now.search.step.split(/\s+/).slice(0, MAX_WORDS).join(" "));
  if (now.webTool) return say("searching", "Söker på webben");
  if (idle && !now.available) return say("offline", "JARVIS svarar inte");
  if (idle && now.needsTap) return say("waiting", now.needsTap === "continue" ? "Tryck på Fortsätt samtal" : "Tryck på Starta samtal");
  if (now.phase === "connecting") return say("connecting");
  const detail = now.tool || agentLine(now.agents);
  if (now.phase === "speaking") return say("speaking", detail);
  if (now.phase === "transcribing") return say("thinking", "Tolkar det du sa");
  if (now.phase === "thinking" || now.tool) return say("thinking", detail || (now.inLive ? "" : "Arbetar med Hermes"));
  return say(now.phase === "listening" ? "listening" : "ready", detail);
}

// Each state stays for at least half a second. Listening and thinking also have to last a moment before they are
// shown: they come and go between two words, and after a search the answer is on its way. Only what is shown waits.
// The sound, the microphone and the answer never do.
const SHOWN_MS = 500;
const LASTS_MS: Partial<Record<StatusState, number>> = { listening: 160, thinking: 160, ready: 160 };
const AFTER_SEARCH_MS = 900;

export function useSteadyStatus(next: Status): Status {
  const [shown, setShown] = useState(next);
  const since = useRef(performance.now());
  const latest = useRef(next);
  latest.current = next;
  useEffect(() => {
    if (next.state === shown.state) {
      if (next.detail !== shown.detail) setShown(next);
      return;
    }
    const lasts = LASTS_MS[next.state] ?? 0;
    const wait = Math.max(SHOWN_MS - (performance.now() - since.current), shown.state === "searching" && lasts ? AFTER_SEARCH_MS : lasts);
    const timer = window.setTimeout(() => {
      since.current = performance.now();
      setShown(latest.current);
    }, next.state === "offline" ? 0 : wait);
    return () => window.clearTimeout(timer);
  }, [next.state, next.detail, shown]);
  return shown;
}

// The time of a search, once it has taken more than ten seconds, and an honest word when nothing has come for long.
export function searchLine(step: string, search: Search | null, now: number): string {
  if (!search) return step;
  const seconds = Math.floor((now - search.startedAt) / 1000);
  if (seconds < 10) return step;
  return `${now - search.movedAt >= QUIET_MS ? "Inget nytt på ett tag" : step} · ${seconds} s`;
}

// The long search belongs to the server, not to a call: it goes on when the call breaks, when you change page and when
// the app is hidden. The call tells about each step; asking covers every other moment.
export function useSearch(enabled: boolean) {
  const [search, setSearch] = useState<Search | null>(null);
  const missed = useRef(0);

  const receive = useCallback((data: { running?: boolean; step?: string; elapsed_ms?: number; quiet_ms?: number }) => {
    missed.current = 0;
    if (!data?.running || typeof data.step !== "string") return setSearch(null);
    const now = Date.now();
    const next = { step: data.step, startedAt: now - (data.elapsed_ms ?? 0), movedAt: now - (data.quiet_ms ?? 0) };
    setSearch((previous) => previous && previous.step === next.step && Math.abs(previous.startedAt - next.startedAt) < 1500
      && Math.abs(previous.movedAt - next.movedAt) < 1500 ? previous : next);
  }, []);

  const refresh = useCallback(async () => {
    if (document.hidden) return;
    try {
      receive(await (await api("/search")).json());
    } catch {
      if (++missed.current >= 3) setSearch(null);  // Nobody knows any more, so nothing is claimed.
    }
  }, [receive]);

  const running = !!search;
  useEffect(() => {
    if (!enabled) return;
    void refresh();
    if (!running) return;
    const timer = window.setInterval(refresh, 2500);
    return () => window.clearInterval(timer);
  }, [enabled, running, refresh]);

  const cancel = useCallback(async () => {
    setSearch(null);
    await api("/search/cancel", { method: "POST" }).catch(() => {});
    void refresh();
  }, [refresh]);

  return { search, receive, cancel };
}
