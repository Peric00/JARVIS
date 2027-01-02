import { AudioLevel } from "./audioLevel";
import { useCallback, useEffect, useRef, useState } from "react";
import { SessionExpired, api, jsonBody, readTurn } from "./assistantApi";
import { recordSpeech, SpeechPlayer, type Recording } from "./audio";
import type { Note } from "./ConversationPanel";
import { LiveCall, microphonePermission, type LiveVoice } from "./geminiLive";
import { failedTool, isWebSearch, toolLabel } from "./activity";
import { splitSources } from "./plainTalk";

export type Phase =
  | "idle"
  | "connecting"
  | "permission"
  | "listening"
  | "transcribing"
  | "thinking"
  | "speaking";
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : "Ett oväntat fel inträffade.";

// Hidden at least this long counts as closing and opening JARVIS again (a new greeting).
const REGREET_AFTER_MS = 60000;
// The phone may break the microphone again and again. After this many in a minute only a tap takes the call up.
const MAX_BREAKS = 3;

// Avsluta means that the microphone stays off until you start a call yourself, also if this page is reloaded.
const ENDED = "jarvis.ended";
function endedBeforeReload() {
  try {
    const navigation = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
    return !!navigation && navigation.type !== "navigate" && sessionStorage.getItem(ENDED) === "yes";
  } catch {
    return false;
  }
}
function rememberEnded(ended: boolean) {
  try {
    if (ended) sessionStorage.setItem(ENDED, "yes");
    else sessionStorage.removeItem(ENDED);
  } catch { /* This page still remembers it. */ }
}

export default function useAssistant(onSearch: (data: object) => void) {
  const [connected, setConnected] = useState(false);
  const [sttReady, setSttReady] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const level = useRef(new AudioLevel()).current;
  const setLevel = level.set;
  const [messages, setMessages] = useState<Note[]>([]);
  const [error, setError] = useState("");
  const [gestureRequired, setGestureRequired] = useState(false);
  const greeted = useRef(false);
  // When the app was hidden (closed panel, another app on the phone). Coming back after a while is like
  // opening JARVIS again and gets a new greeting; a quick switch back continues without one.
  const hiddenAt = useRef<number | null>(null);
  // A call that was cut off without Avsluta waits to be taken up again with the same conversation.
  const [paused, setPausedState] = useState(false);
  const pausedNow = useRef(false);
  const setPaused = (value: boolean) => { pausedNow.current = value; setPausedState(value); };
  const [ended, setEnded] = useState(endedBeforeReload);
  const [breaks, setBreaks] = useState(0);  // Goes up when the call should be taken up again by itself.
  const breakTimes = useRef<number[]>([]);
  const [interrupted, setInterrupted] = useState(false);
  useEffect(() => {
    if (!interrupted) return;
    const timer = window.setTimeout(() => setInterrupted(false), 550);
    return () => window.clearTimeout(timer);
  }, [interrupted]);
  const [approval, setApproval] = useState("");
  const [liveReview, setLiveReview] = useState<{ id: string; text: string } | null>(null);
  const [liveApproval, setLiveApproval] = useState<{ id: string; text: string } | null>(null);
  const [liveStatusText, setLiveStatusText] = useState("");
  const [liveJob, setLiveJob] = useState<string | null>(null);
  // Real tool calls reported by the proxy during Gemini Live; never simulated.
  const [toolActivity, setToolActivity] = useState("");
  const [webTool, setWebTool] = useState(false);
  const [toolProblem, setToolProblem] = useState("");
  const activeTools = useRef(new Map<string, { count: number; label: string }>());
  const problemTimer = useRef<number | undefined>(undefined);
  const [readAloud, setReadAloud] = useState(true);
  const [continuous, setContinuous] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const [liveStatus, setLiveStatus] = useState("disabled");
  const [voiceMode, setVoiceMode] = useState<"live" | "local" | null>(null);
  const [liveVoice, setLiveVoice] = useState<LiveVoice>("Charon");
  const liveCall = useRef<LiveCall | null>(null);
  const liveNotes = useRef<Partial<Record<Note["role"], { id: number; text: string; heard?: boolean }>>>({});
  const liveSelected = (voiceMode ?? (liveStatus === "configured" ? "live" : "local")) === "live";
  const session = useRef<string | null>(null);
  const recording = useRef<Recording | null>(null);
  const player = useRef(new SpeechPlayer());
  const controller = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const busy = useRef(false);
  const active = useRef(true);
  const nextId = useRef(1);
  const continuousRef = useRef(false);
  const readAloudRef = useRef(true);
  continuousRef.current = continuous;
  readAloudRef.current = readAloud;

  const checkConnection = useCallback(async () => {
    const checkLive = api("/live/status")
      .then((response) => response.json())
      .then((data) => { if (active.current) setLiveStatus(data.state); })
      .catch(() => { if (active.current) setLiveStatus("disabled"); });
    try {
      const response = await api("/status");
      const data = await response.json();
      if (active.current) {
        setConnected(data.connected === true);
        setSttReady(data.stt_ready === true);
      }
    } catch {
      if (active.current) setConnected(false);
    }
    await checkLive;
  }, []);

  useEffect(() => {
    active.current = true;
    void checkConnection();
    const timer = window.setInterval(checkConnection, 15000);
    window.addEventListener("online", checkConnection);
    const releaseLive = () => {
      if (!liveCall.current) return;
      setPaused(true);
      void stop();
    };
    const releaseHiddenLive = () => {
      if (!document.hidden) {
        if (hiddenAt.current !== null && Date.now() - hiddenAt.current >= REGREET_AFTER_MS) greeted.current = false;
        hiddenAt.current = null;
        return;
      }
      hiddenAt.current = Date.now();
      releaseLive();
      // Local voice mode: a recording in progress is discarded so the microphone is released too.
      if (recording.current) {
        recording.current.discard();
        recording.current = null;
        setLevel(0);
        setPhase("idle");
      }
    };
    window.addEventListener("pagehide", releaseLive);
    document.addEventListener("visibilitychange", releaseHiddenLive);
    return () => {
      active.current = false;
      clearInterval(timer);
      window.removeEventListener("online", checkConnection);
      window.removeEventListener("pagehide", releaseLive);
      document.removeEventListener("visibilitychange", releaseHiddenLive);
      generation.current++;
      liveCall.current?.stop();
      liveCall.current = null;
      recording.current?.discard();
      controller.current?.abort();
      player.current.dispose();
      if (session.current && busy.current)
        void api(`/sessions/${session.current}/stop`, {
          method: "POST",
          keepalive: true,
        }).catch(() => {});
    };
  }, [checkConnection]);

  async function getSession() {
    if (!session.current) {
      const response = await api("/sessions", { method: "POST" });
      session.current = (await response.json()).session;
    }
    return session.current;
  }

  // The user spoke, or the call ended or broke. The answer is only marked when the call says that words were missing.
  function endAnswer(cut: boolean) {
    const note = liveNotes.current.assistant;
    if (note && note.text.trim() && !note.heard && cut) updateMessage(note.id, note.text, true);
    delete liveNotes.current.assistant;
  }

  function updateMessage(id: number, text: string, incomplete = false) {
    setMessages((previous) =>
      previous.map((message) =>
        message.id === id ? { ...message, text, incomplete } : message,
      ),
    );
  }

  async function reconcile() {
    if (!session.current) {
      busy.current = false;
      return true;
    }
    try {
      const response = await api(`/sessions/${session.current}/status`);
      const data = await response.json();
      const waiting = data.busy || data.uncertain;
      busy.current = waiting;
      setBlocked(waiting);
      return !waiting;
    } catch (cause) {
      if (cause instanceof SessionExpired) {
        session.current = null;
        busy.current = false;
        setBlocked(false);
        return true;
      }
      busy.current = true;
      setBlocked(true);
      return false;
    }
  }

  // The live call is over: nothing from it may stay on screen as if it were still going on.
  function forgetCall() {
    const cut = liveCall.current?.cut ?? false;
    liveCall.current = null;
    activeTools.current.clear();
    setToolActivity("");
    setWebTool(false);
    setLiveReview(null);
    setLiveApproval(null);
    setLiveJob(null);
    endAnswer(cut);
    liveNotes.current = {};
    busy.current = false;
    setPhase("idle");
  }

  // Avsluta. Nothing but the user starts the microphone after this.
  async function end() {
    setEnded(true);
    rememberEnded(true);
    setPaused(false);
    liveCall.current?.hangUp();
    await stop();
  }

  async function stop() {
    generation.current++;
    if (liveCall.current) {
      liveCall.current.stop();
      setLiveStatusText("");
      forgetCall();
      return;
    }
    continuousRef.current = false;
    setContinuous(false);
    recording.current?.discard();
    recording.current = null;
    player.current.stop();
    controller.current?.abort();
    setLevel(0);
    setApproval("");
    setPhase("idle");
    if (session.current && busy.current) {
      try {
        await api(`/sessions/${session.current}/stop`, { method: "POST" });
        if (!(await reconcile()))
          setError(
            "Stopp begärt. Hermes kan fortfarande arbeta; kontrollera körningen innan nästa fråga.",
          );
      } catch {
        setBlocked(true);
        setError("Stopp kunde inte bekräftas. Kontrollera Hermes manuellt.");
      }
    } else busy.current = false;
  }

  async function send(text: string) {
    if (!text.trim() || busy.current || !connected) return;
    busy.current = true;
    const turn = ++generation.current;
    const userId = nextId.current++;
    const answerId = nextId.current++;
    setMessages((previous) => [
      ...previous,
      { id: userId, role: "user", text },
      { id: answerId, role: "assistant", text: "" },
    ]);
    setPhase("thinking");
    setError("");
    setApproval("");
    controller.current = new AbortController();
    let draft = "";
    let finalText: string | null = null;
    try {
      const identity = await getSession();
      if (turn !== generation.current) return;
      const response = await api(`/sessions/${identity}/chat`, {
        ...jsonBody({ text }),
        signal: controller.current.signal,
      });
      await readTurn(response, (event) => {
        if (turn !== generation.current) return;
        if (event.event === "delta") {
          draft += event.text;
          updateMessage(answerId, draft);
        }
        if (event.event === "approval") setApproval(event.text);
        if (event.event === "failed") throw new Error(event.text);
        if (event.event === "completed") {
          finalText = event.text;
          updateMessage(answerId, event.text);
          setApproval("");
        }
      });
      if (turn !== generation.current) return;
      if (finalText === null)
        throw new Error("Hermes gav ingen bekräftad slutstatus.");
      if (readAloudRef.current && finalText) {
        await player.current.play(splitSources(finalText).text, setLevel, () =>
          setPhase("speaking"),
        );
      }
      if (turn !== generation.current) return;
      busy.current = false;
      setPhase("idle");
      // Never listen during output. Leave room for the last sound to decay.
      if (continuousRef.current) {
        await new Promise((resolve) => window.setTimeout(resolve, 800));
        if (
          turn === generation.current &&
          active.current &&
          continuousRef.current
        )
          void startLocalRecording();
      }
    } catch (cause) {
      if (turn !== generation.current || !active.current) return;
      if (cause instanceof SessionExpired) {
        session.current = null;
        cause = new Error("Sessionen har löpt ut. Skicka frågan igen för att starta en ny.");
      }
      if (finalText === null) updateMessage(answerId, draft, !!draft.trim());
      setError(errorText(cause));
      setApproval("");
      setPhase("idle");
      setLevel(0);
      if (session.current) {
        await api(`/sessions/${session.current}/stop`, {
          method: "POST",
        }).catch(() => {});
        await reconcile();
      } else busy.current = false;
    }
  }

  async function sendTyped(text: string) {
    if (busy.current) return;
    if (readAloudRef.current) {
      try {
        await player.current.unlock();
      } catch {
        setError(
          "Ljudet kunde inte aktiveras. Textsvaret fungerar fortfarande.",
        );
      }
    }
    await send(text);
  }

  async function startRecording(automatic = false, notice?: string) {
    if (!liveSelected) {
      if (!automatic) return startLocalRecording();
      return;
    }
    if (busy.current || liveStatus !== "configured") return;
    busy.current = true;
    const returning = pausedNow.current;
    setEnded(false);
    rememberEnded(false);
    setError("");
    setGestureRequired(false);
    // "Ansluter" until the call is ready; the call itself reports when the browser asks about the microphone.
    setPhase("connecting");
    try {
      const call = new LiveCall({
        phase: (next) => {
          setPaused(false);
          setPhase(next);
        },
        starting: setPhase,
        level: setLevel,
        review: (prompt) => {
          setLiveReview(prompt);
          if (!prompt) setLiveJob(null);
        },
        approval: setLiveApproval,
        status: (text, id) => {
          setLiveStatusText(text);
          setLiveJob(id);
        },
        result: (text, sources) => {
          const id = nextId.current++;
          setMessages((previous) => [...previous, { id, role: "assistant", text, sources }]);
        },
        sources: (items) => setMessages((previous) => {
          // They arrive when the answer is finished and belong to the latest thing JARVIS said.
          const at = previous.map((message) => message.role).lastIndexOf("assistant");
          return previous.map((message, index) => index === at ? { ...message, sources: items } : message);
        }),
        activity: (tool, phase, status, control) => {
          const label = toolLabel(tool, control);
          if (!label) return;
          // Several tools can run at once: count each and show the latest one still running.
          const running = activeTools.current;
          const count = running.get(tool)?.count ?? 0;
          if (phase === "start") running.set(tool, { count: count + 1, label });
          else if (count <= 1) running.delete(tool);
          else running.set(tool, { count: count - 1, label });
          setToolActivity([...running.values()].at(-1)?.label ?? "");
          setWebTool([...running.keys()].some(isWebSearch));
          if (phase === "end" && failedTool(status)) {
            setToolProblem(`${label} misslyckades eller svarade inte i tid.`);
            window.clearTimeout(problemTimer.current);
            problemTimer.current = window.setTimeout(() => setToolProblem(""), 8000);
          }
        },
        transcript: (role, text, finished) => {
          let note = liveNotes.current[role];
          if (!note && text) {
            const id = nextId.current++;
            note = { id, text: "" };
            liveNotes.current[role] = note;
            setMessages((previous) => [...previous, { id, role, text: "" }]);
          }
          if (note) {
            note.text += text;
            updateMessage(note.id, note.text);
          }
          if (finished) delete liveNotes.current[role];
        },
        search: onSearch,
        boundary: (interrupted, cut) => {
          if (interrupted) {
            setInterrupted(true);
            endAnswer(!!cut);
          }
          else {
            liveNotes.current = {};
          }
        },
        heard: () => {
          if (liveNotes.current.assistant) liveNotes.current.assistant.heard = true;
        },
        greetingStarted: () => { greeted.current = true; },
        closed: (message, needsGesture) => {
          forgetCall();
          setGestureRequired(!!needsGesture);
          // A call that could not be taken up by itself shows Fortsätt samtal instead of an error.
          if (!automatic || !needsGesture && !pausedNow.current) setError(message);
        },
        broken: () => {
          forgetCall();
          setLevel(0);
          setPaused(true);
          const now = Date.now();
          breakTimes.current = [...breakTimes.current.filter((time) => now - time < 60000), now];
          if (breakTimes.current.length <= MAX_BREAKS) setBreaks((count) => count + 1);
        },
      });
      liveCall.current = call;
      // Presenting a result always opens with JARVIS speaking, even after an earlier greeting.
      await call.start(liveVoice, notice ? true : !greeted.current, automatic, notice, returning);
    } catch {
      busy.current = false;
      setPhase("idle");
      setError("Webbläsarens ljud kunde inte startas.");
    }
  }

  async function startLocalRecording() {
    if (busy.current || !connected) return;
    busy.current = true;
    const turn = ++generation.current;
    setError("");
    setPhase("connecting");
    if ((await microphonePermission()) !== "granted" && turn === generation.current) setPhase("permission");
    try {
      if (readAloudRef.current) await player.current.unlock();
      const capture = await recordSpeech(
        setLevel,
        async (blob, heardSpeech) => {
          recording.current = null;
          if (turn !== generation.current || !active.current) return;
          if (!blob || !heardSpeech) {
            busy.current = false;
            setPhase("idle");
            setError(
              blob
                ? "Inget tydligt tal uppfattades. Prova igen och tala lite närmare mikrofonen."
                : "Inspelningen avbröts eller misslyckades.",
            );
            return;
          }
          setPhase("transcribing");
          controller.current = new AbortController();
          const transcribingAt = performance.now();
          try {
            const response = await api("/transcribe", {
              method: "POST",
              body: blob,
              signal: controller.current.signal,
            });
            const data = await response.json();
            performance.measure("jarvis: transcription request", { start: transcribingAt });
            if (turn !== generation.current) return;
            busy.current = false;
            await send(data.text);
          } catch (cause) {
            if (turn !== generation.current || !active.current) return;
            busy.current = false;
            setPhase("idle");
            setError(errorText(cause));
          }
        },
        continuousRef.current,
      );
      if (turn !== generation.current || !active.current) {
        capture.discard();
        return;
      }
      recording.current = capture;
      setPhase("listening");
    } catch (cause) {
      if (turn !== generation.current || !active.current) return;
      busy.current = false;
      setPhase("idle");
      setError(`Mikrofonen kunde inte startas. ${errorText(cause)}`);
    }
  }

  async function decide(choice: "once" | "deny") {
    if (liveCall.current && liveApproval) {
      liveCall.current.decide("approval", liveApproval.id, choice);
      setLiveApproval(null);
      return;
    }
    if (!session.current) return;
    try {
      await api(`/sessions/${session.current}/approval`, jsonBody({ choice }));
      setApproval("");
    } catch (cause) {
      setError(errorText(cause));
    }
  }

  return {
    connected,
    sttReady,
    phase,
    level,
    messages,
    error,
    gestureRequired,
    paused,
    ended,
    breaks,
    present: (id: string) => liveCall.current?.present(id),
    interrupted,
    approval: liveApproval?.text ?? approval,
    liveReview,
    liveStatusText,
    liveJob,
    toolActivity,
    webTool,
    toolProblem,
    stopLiveJob: () => {
      if (liveJob) liveCall.current?.decide("cancel", liveJob, "deny");
    },
    decideLiveReview: (choice: "once" | "deny") => {
      if (!liveReview) return;
      // A question that could not be answered stays: it must never look approved or denied when it is not.
      if (liveCall.current?.decide("review", liveReview.id, choice)) {
        setLiveReview(null);
        setLiveStatusText("");
      } else setLiveStatusText("Svaret skickades inte. Försök igen när anslutningen är tillbaka.");
    },
    readAloud,
    setReadAloud,
    continuous,
    setContinuous,
    blocked,
    liveStatus,
    liveVoice,
    setLiveVoice,
    liveSelected,
    inLive: liveCall.current !== null,
    setVoiceMode,
    sendTyped,
    startRecording,
    finishRecording: () => recording.current?.finish(),
    stop,
    end,
    decide,
    checkConnection,
    reconcile,
  };
}
