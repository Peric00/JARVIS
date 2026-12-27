import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./assistantApi";

// The agent control centre's data. Everything comes from GET /api/agents, which reads the real task
// and workflow registers (Codex, Claude Code) and the Hermes runs JARVIS started itself. Nothing here
// is simulated: an unknown status stays unknown, and old data is marked as old.

export type AgentId = "codex" | "claude" | "hermes";
export type AgentStatus = "ledig" | "arbetar" | "granskar" | "research" | "väntar" | "kontroll" | "otillgänglig" | "okänd";

export type TaskSummary = {
  id: string;
  agent: AgentId;
  agentnamn: string;
  projekt: string;
  projektnamn: string;
  status: string;
  statustext: string;
  arbete: string;
  skapad?: string;
  startad?: string;
  senaste_puls?: string;
  avslutad?: string;
  stoppas: boolean;
  flöde?: string | null;
  position?: string;
  puls_saknas?: boolean;
  sammanfattning?: string;
  beskrivning?: string;
  utfall?: string | null;  // How it ended, in the words of the card: "Klar", "Misslyckades", "Behöver dig" …
  samarbete?: boolean;  // More than one agent takes part in the workflow.
};

export type HermesRun = {
  källa: "röst" | "text";
  beskrivning: string;
  startad: string;
  avslutad?: string;
  utfall?: string;
  status?: string;
};

export type AgentCard = {
  id: AgentId;
  namn: string;
  roll: string;
  status: AgentStatus;
  statustext: string;
  uppdrag: (TaskSummary | HermesRun) | null;
  senaste: (TaskSummary | HermesRun) | null;
  godkännanden: number;
  nytt?: boolean;  // The latest work ended within the last minutes: its outcome is still the card's own state.
  historik_källa?: string;
};

export type AgentOverview = { uppdaterad: string; arbetar: number; agenter: AgentCard[] };

// The one correction round after JARVIS' own checks failed (jarvis/agent_results.py, correction_view).
export type Correction = {
  utfall: "pågår" | "godkänd" | "underkänd" | "ej bedömd" | "avbruten";
  start?: string | null;
  slut?: string | null;
  fel: { namn: string; utdrag: string }[];
};

export type TaskDetail = TaskSummary & {
  rättning?: Correction | null;
  kan_stängas?: boolean;
  beskrivning: string;
  planversion?: number;
  mapp?: string;
  fel?: string | null;
  händelser: { vad: string; när: string }[];
  flödessteg?: { steg: string; status: string }[];
  flödesstatus?: string;
  flödessammanfattning?: string | null;
  kan_avfärdas?: boolean;
  blockerare: string[];
  resultat?: {
    sammanfattning: string;
    tester?: string | null;
    testkörningar: string[];
    testkälla: string;
    kontroll?: {status: string; total?: number; commit?: string};
    commit?: string | null;
    commits: string[];
    ändrade_filer: string[];
    antal_ändrade_filer: number;
    förhandsvisning?: string | null;
    förhandsvisning_saknas?: string | null;
    anmärkningar: { allvar: string; fil: string; rad?: number | null; problem: string; förslag: string }[];
    utfall?: string;
  };
};

export type AgentHistory = {
  uppdrag: TaskSummary[];
  hermes: (HermesRun & { agent: "hermes"; agentnamn: string; status: string })[];
  projekt: { id: string; namn: string }[];
};

export const isTask = (item: TaskSummary | HermesRun | null): item is TaskSummary =>
  !!item && "id" in item && typeof (item as TaskSummary).id === "string";

const STALE_AFTER = 45000;

// One poll for the whole app: every 10 s while JARVIS is shown, every 4 s on the agent page.
// Nothing is fetched while the app is hidden, so a closed app causes no server load.
export function useAgents(enabled: boolean, focused: boolean) {
  const [overview, setOverview] = useState<AgentOverview | null>(null);
  const [receivedAt, setReceivedAt] = useState(0);
  const [failed, setFailed] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const controller = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    if (document.hidden) return;
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    await api("/agents", { signal: request.signal })
      .then((response) => response.json())
      .then((data: AgentOverview) => {
        if (!Array.isArray(data?.agenter)) throw new Error("Okänt svar");
        setOverview(data);
        setReceivedAt(Date.now());
        setFailed(false);
      })
      .catch(() => {
        if (!request.signal.aborted) setFailed(true);
      });
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void refresh();
    const timer = window.setInterval(() => {
      setNow(Date.now());
      void refresh();
    }, focused ? 4000 : 10000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      controller.current?.abort();
    };
  }, [enabled, focused, refresh]);

  const stale = !enabled || failed || (receivedAt > 0 && now - receivedAt > STALE_AFTER);
  return { overview, stale, receivedAt, refresh };
}

export function clock(text?: string | null) {
  if (!text) return "";
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date().toDateString() === date.toDateString();
  const time = date.toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" });
  return today ? time : `${date.toLocaleDateString("sv-SE", { day: "numeric", month: "short" })} ${time}`;
}

export function since(text?: string | null) {
  if (!text) return "";
  const minutes = Math.round((Date.now() - new Date(text).getTime()) / 60000);
  if (!Number.isFinite(minutes)) return "";
  if (minutes < 1) return "nyss";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours} h ${minutes % 60} min` : `${Math.floor(hours / 24)} d`;
}

export const HERMES_OUTCOMES: Record<string, string> = {
  completed: "Klart", failed: "Misslyckades", cancelled: "Stoppat", canceled: "Stoppat",
  stopped: "Stoppat", interrupted: "Avbrutet", okänt: "Okänt utfall", running: "Pågår",
};
