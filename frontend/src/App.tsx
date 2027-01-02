import { appleMobile, noticeRoute, noticeRouteText, windowsApp } from "./shell";
import SiriShortcut from "./SiriShortcut";
import MicrophoneHelp from "./MicrophoneHelp";
import { startTransition, useEffect, useRef, useState } from "react";
import ConversationPanel from "./ConversationPanel";
import PreviewPane from "./PreviewPane";
import { presentationStarted, useResultView } from "./resultView";
import Icon from "./Icon";
import Notifications from "./Notifications";
import Memory from "./Memory";
import AgentSummary from "./AgentSummary";
import AgentCenter, { type AgentMark } from "./AgentCenter";
import AgentOrb from "./AgentOrb";
import More from "./More";
import { useAgents } from "./agents";
import PromptText from "./PromptText";
import Orb, { type VoiceState } from "./Orb";
import Waveform from "./Waveform";
import useAssistant from "./useAssistant";
import { api } from "./assistantApi";
import { liveVoices, voiceStyles, type LiveVoice } from "./geminiLive";
import { useUpdates } from "./updates";
import CommandBar, { type Page } from "./CommandBar";
import Motes from "./Motes";
import { useCovered } from "./covered";
import { afterPaint, closeSheet } from "./afterPaint";
import StatusLine from "./StatusLine";
import { describe, useSearch, useSteadyStatus } from "./status";

function greetingUpdate(updates: number | null, latest?: { source: string; state: string }) {
  if (updates === null) return " Uppdragsstatus är inte tillgänglig.";
  if (updates > 1) return ` Du har ${updates} olästa uppdragsnotiser.`;
  if (updates !== 1) return "";
  const name = latest?.source === "codex" ? "Codex" : "Hermes";
  if (latest?.state === "completed") return ` ${name} rapporterade att ett uppdrag avslutats. Uppdateringen finns bland dina notiser.`;
  if (latest?.state === "failed") return ` Ett uppdrag i ${name} misslyckades. Notisen har mer information.`;
  if (latest?.state === "unknown") return ` Utfallet för ett ${name}-uppdrag är fortfarande okänt.`;
  return " Du har en oläst uppdragsnotis.";
}

export default function App() {
  const [online, setOnline] = useState(navigator.onLine);
  const [visible, setVisible] = useState(() => !document.hidden);
  const { search, receive, cancel } = useSearch(online && visible);
  const assistant = useAssistant(receive);
  const view = useResultView();
  const [greeting, setGreeting] = useState("");
  const [autoVoice, setAutoVoice] = useState(() => {
    try { return localStorage.getItem("jarvis.autoVoice") !== "off"; }
    catch { return true; }
  });
  const attempted = useRef(false);
  // Opened from a notification: JARVIS reads that notice instead of a general greeting. The
  // address is cleaned right away, so remember how the page was opened.
  const noticeLaunch = useRef(new URLSearchParams(location.search).has("notice"));
  const wasHidden = useRef(false);
  const [page, setPage] = useState<Page>("home");
  const [agentMark, setAgentMark] = useState<AgentMark>();
  const agents = useAgents(online && visible, page === "agents");
  const covered = useCovered();
  const orbPaused = covered || page !== "home";
  const voiceLaunch = new URLSearchParams(location.search).get("start") === "voice";

  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  useEffect(() => {
    if (!voiceLaunch || !online) return;
    const controller = new AbortController();
    void api("/greeting", { signal: controller.signal })
      .then((response) => response.json())
      .then((body) => {
        if (typeof body.text !== "string" || controller.signal.aborted) return;
        setGreeting(body.text + greetingUpdate(body.updates, body.latest));
      })
      .catch(() => {});
    return () => controller.abort();
  }, [voiceLaunch, online]);
  // The compact layout is the Windows app's panel (?layout=overlay); browsers use the studio.
  const overlay = !voiceLaunch && new URLSearchParams(location.search).get("layout") === "overlay";
  const [reduced, setReduced] = useState(false);
  const [settings, setSettings] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const realState: VoiceState =
    assistant.phase === "listening"
      ? "listening"
      : assistant.phase === "speaking"
        ? "speaking"
        : ["thinking", "transcribing"].includes(assistant.phase)
          ? "thinking"
          : "idle";
  const busy = assistant.phase !== "idle" || assistant.blocked;
  const updates = useUpdates(busy || assistant.inLive);
  const canUseMicrophone = online && (assistant.liveSelected
    ? assistant.liveStatus === "configured"
    : assistant.connected);
  const canSendRecording = assistant.phase === "listening" && !assistant.liveSelected;
  useEffect(() => {
    const onVisibility = () => {
      // Hiding the app ends the call (see useAssistant). Coming back may start a new one
      // automatically, exactly like opening the app; a call that ended while shown is not redialled.
      if (document.hidden) wasHidden.current = true;
      else if (wasHidden.current) {
        wasHidden.current = false;
        attempted.current = false;
        noticeLaunch.current = false;
      }
      setVisible(!document.hidden);
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  // The phone broke the microphone during a call: take the same call up again, now and when the page is active.
  useEffect(() => {
    if (assistant.breaks) attempted.current = false;
  }, [assistant.breaks]);
  const waiting = assistant.paused && assistant.phase === "idle";
  const [, look] = useState(0);
  useEffect(() => {
    if (!waiting) return;
    const active = () => {
      attempted.current = false;
      look((count) => count + 1);
    };
    window.addEventListener("focus", active);
    window.addEventListener("pageshow", active);
    return () => {
      window.removeEventListener("focus", active);
      window.removeEventListener("pageshow", active);
    };
  }, [waiting]);

  useEffect(() => {
    // After Avsluta only you start the microphone again.
    if (attempted.current || assistant.ended || !autoVoice || !visible || document.hidden || !online
        || busy || !assistant.liveSelected || !canUseMicrophone
        || noticeLaunch.current) return;
    attempted.current = true;
    void assistant.startRecording(true);
  });

  // An opened agent notice: JARVIS starts by telling what the agent did (if no call is running).
  useEffect(() => {
    if (!view.present || !visible || !online || !assistant.liveSelected || !canUseMicrophone) return;
    const notice = view.present;
    const requested = view.requested;
    // After Avsluta the notice waits for Starta samtal: a notice never opens the microphone by itself.
    if (!requested && !busy && assistant.ended) return;
    presentationStarted();
    if (requested) {
      // An explicit tap on "Läs upp": end a running voice call and read the chosen notice instead.
      // A Hermes run in progress is never cut off for this.
      if (busy && !assistant.inLive) return;
      attempted.current = true;
      void assistant.stop().then(() => assistant.startRecording(false, notice));
      return;
    }
    if (assistant.inLive) return void assistant.present(notice);
    if (busy || !autoVoice) return;
    attempted.current = true;
    void assistant.startRecording(true, notice);
  });

  useEffect(() => {
    if (settings) dialog.current?.showModal();
  }, [settings]);

  // What needs an answer right now. The question scrolls if it is long; its buttons never do.
  const asking = !!assistant.approval || !!assistant.liveReview;
  const status = useSteadyStatus(describe({
    online, available: canUseMicrophone, phase: assistant.phase, search, tool: assistant.toolActivity, webTool: assistant.webTool,
    asking, blocked: assistant.blocked, inLive: assistant.inLive, agents: agents.stale ? null : agents.overview,
    needsTap: !canUseMicrophone ? null : waiting ? "continue" : assistant.gestureRequired ? "start" : null,
  }));
  const visualState = assistant.error ? "error" : assistant.interrupted ? "interrupted"
    : ({ offline: "disconnected", waiting: "idle", ready: "idle", connecting: "connecting", searching: "searching",
      speaking: "speaking", thinking: "thinking", listening: "listening" } as const)[status.state];
  // The microphone is open during the whole Live call (so you can interrupt), and while recording locally.
  const microphoneOpen = assistant.inLive || assistant.phase === "listening";
  const startCall = () => {
    attempted.current = true;
    const notice = assistant.liveSelected ? view.present : undefined;  // Opened while the call was ended.
    if (notice) presentationStarted();
    void assistant.startRecording(false, notice);
  };
  // No microphone button: the call starts by itself and ends when the app is closed. A small text
  // control appears only when something needs you: a retry, a blocked auto-start, automatic start
  // turned off or sending a local recording, plus a discreet way to end the call and free the
  // microphone without closing the app.
  const voiceControl = !online ? null
    : canSendRecording ? (
      <button type="button" className="voice-start" aria-label="Skicka inspelning" onClick={() => assistant.finishRecording()}>
        <Icon name="arrow" size={15} />Skicka
      </button>
    ) : !canUseMicrophone && assistant.phase === "idle" && !assistant.blocked ? (
      <button type="button" className="voice-start" onClick={() => void assistant.checkConnection()}>Försök igen</button>
    ) : assistant.phase === "idle" && !assistant.blocked && canUseMicrophone
        && !(autoVoice && assistant.liveSelected && visible && !attempted.current && !assistant.ended) ? (
      <button type="button" className="voice-start" data-attention={waiting || assistant.gestureRequired || !!assistant.error}
        onClick={startCall}>
        <Icon name="mic" size={15} />{waiting ? "Fortsätt samtal" : assistant.error ? "Försök igen" : "Starta samtal"}
      </button>
    ) : null;
  const endControl = busy && (
    <button type="button" className="text-control voice-end" onClick={() => void assistant.end()}>Avsluta</button>
  );
  // While JARVIS listens the word says it. In every other state a small microphone shows that you can talk.
  const statusLine = (left: boolean, away: boolean) => (
    <StatusLine status={status} search={search} level={assistant.level} still={reduced} paused={away} left={left}
      microphone={microphoneOpen && !["connecting", "permission"].includes(assistant.phase) && status.state !== "listening"} />
  );
  const cancelControl = search && (
    <button type="button" className="text-control voice-cancel" onClick={() => void cancel()}>Avbryt sökning</button>
  );
  const problems = <>
    {assistant.error && (
      <p className="voice-error" role="alert">
        <Icon name="alert" size={18} /><span>{assistant.error}</span>
      </p>
    )}
    {assistant.blocked && (
      <button
        className="text-control"
        onClick={() => void assistant.reconcile()}
      >
        Kontrollera körning
      </button>
    )}
  </>;
  // On the agent page this question is in Hermes' own card.
  const question = !asking ? null : <>
    {assistant.approval && (
      <section
        className="approval-prompt"
        aria-label="Hermes begär godkännande"
      >
        <div className="prompt-head" data-status="väntar"><AgentOrb id="hermes" /><strong>Hermes behöver ditt godkännande</strong></div>
        <PromptText text={assistant.approval} />
        <div className="prompt-actions">
          <button className="primary-button" disabled={!online} onClick={() => void assistant.decide("once")}>Godkänn en gång</button>
          <button className="quiet-button" disabled={!online} onClick={() => void assistant.decide("deny")}>Neka</button>
        </div>
      </section>
    )}
    {assistant.liveReview && (
      <section className="approval-prompt" aria-label="Granska Hermes-uppgift">
        <div className="prompt-head" data-status="väntar"><AgentOrb id="hermes" /><strong>Ska Hermes göra det här?</strong></div>
        <PromptText text={assistant.liveReview.text} />
        <p className="prompt-note">{online ? "Ett kort slutsvar kan delas med Gemini för uppläsning." : "Du kan svara när anslutningen är tillbaka."}</p>
        <div className="prompt-actions">
          <button className="primary-button" disabled={!online} aria-label="Godkänn Hermes-uppgift" onClick={() => assistant.decideLiveReview("once")}>Godkänn</button>
          <button className="quiet-button" disabled={!online} aria-label="Neka uppgift" onClick={() => assistant.decideLiveReview("deny")}>Neka</button>
        </div>
      </section>
    )}
  </>;
  const progress = <>
    {assistant.liveStatusText && <p className="live-note" aria-live="polite">{assistant.liveStatusText}</p>}
    {assistant.liveJob && (
      <button className="text-control" onClick={assistant.stopLiveJob}>Stoppa Hermes-uppgift</button>
    )}
  </>;

  return (
    <div
      className="app"
      data-layout={overlay ? "overlay" : "studio"}
      data-shell={windowsApp ? "windows" : "web"}
      data-reduced-motion={reduced}
      data-voice-phase={assistant.phase}
      data-status={status.state}
      data-preview={view.preview ? "open" : "closed"}
      data-page={page}
      data-covered={covered}
      data-prompt={asking ? "open" : "closed"}
      data-talk={assistant.messages.length > 0}
    >
      <div className="atmosphere" aria-hidden="true">
        <div className="nebula" />
        <div className="aurora" />
        <Motes still={reduced} />
      </div>
      <div className="status-tint" aria-hidden="true" />
      <header className="site-header">
        <h1 className="wordmark"><span className="wordmark-sigil" aria-hidden="true" />JARVIS</h1>
        <CommandBar page={page} onPage={(next) => { setAgentMark(undefined); setPage(next); }}>
          <Notifications />
          <Memory />
          <button
            className="icon-button nav-item"
            data-nav="settings"
            aria-label="Öppna inställningar"
            onClick={() => afterPaint(() => setSettings(true))}
          >
            <Icon name="settings" />
            <span className="nav-label" aria-hidden="true">Inställningar</span>
          </button>
        </CommandBar>
      </header>
      <main className="experience">
        <div className="assistant-surface">
          <section className="presence" aria-label="JARVIS röstläge">
              <Orb
                state={visualState}
                live
                level={assistant.level}
                reduced={reduced}
                paused={orbPaused}
              />
              {statusLine(false, orbPaused)}
              {voiceLaunch && assistant.phase === "idle" && status.state === "ready" && greeting && <p className="voice-greeting">{greeting}</p>}
              <Waveform state={realState} live level={assistant.level} reduced={reduced} paused={orbPaused} />
              {(voiceControl || endControl || cancelControl) && (
                <div className="voice-actions"><div>{voiceControl}{endControl}</div>{cancelControl}</div>
              )}
              {assistant.toolProblem && (
                <ul className="activity-lines" aria-live="polite" aria-label="Pågående aktivitet">
                  <li className="activity-alert">{assistant.toolProblem}</li>
                </ul>
              )}
            </section>
            {page === "home" && !online && (
              <p className="offline-note"><Icon name="alert" size={16} />Ingen anslutning. Allt hämtas igen när den är tillbaka.</p>
            )}
            <ConversationPanel notes={assistant.messages} />
            {page === "home" && <>{problems}{question}{progress}</>}
            <AgentSummary overview={agents.overview} stale={agents.stale} onOpen={(agent) => startTransition(() => {
              setAgentMark(agent && { agent, at: Date.now() });
              setPage("agents");
            })} />
        </div>
        {page === "agents" && (
          <AgentCenter
            overview={agents.overview}
            stale={agents.stale}
            receivedAt={agents.receivedAt}
            refresh={agents.refresh}
            question={question}
            mark={agentMark}
            voice={
              <div className="agent-voice" role="group" aria-label="JARVIS röstläge">
                {statusLine(true, covered)}
                {voiceControl}
                {endControl}
                {cancelControl}
                {problems}
                {progress}
              </div>
            }
          />
        )}
        {view.preview && <PreviewPane preview={view.preview} />}
      </main>
      {settings && (
        <dialog
          ref={dialog}
          className="settings-dialog"
          data-nav="settings"
          onClose={() => setSettings(false)}
          aria-labelledby="settings-title"
        >
          <div className="dialog-heading">
            <h2 id="settings-title">Inställningar</h2>
            <button
              className="icon-button"
              aria-label="Stäng inställningar"
              onClick={() => closeSheet(dialog.current)}
            >
              <Icon name="close" />
            </button>
          </div>
          <section className="settings-group" aria-labelledby="settings-voice">
            <h3 id="settings-voice"><Icon name="mic" size={18} />Röst</h3>
            <label className="toggle-label">
              Starta röstsamtal automatiskt
              <input type="checkbox" checked={autoVoice} onChange={(event) => {
                const enabled = event.target.checked;
                attempted.current = true;
                setAutoVoice(enabled);
                try { localStorage.setItem("jarvis.autoVoice", enabled ? "on" : "off"); }
                catch { /* The current view still honours the setting. */ }
              }} />
            </label>
            {assistant.liveStatus !== "disabled" && (
              <label className="toggle-label">
                Röstläge
                <select
                  value={assistant.liveSelected ? "live" : "local"}
                  disabled={busy}
                  onChange={(event) => assistant.setVoiceMode(event.target.value === "live" ? "live" : "local")}
                >
                  <option value="live" disabled={assistant.liveStatus !== "configured"}>Gemini Live</option>
                  <option value="local">Lokalt röstläge</option>
                </select>
              </label>
            )}
            {assistant.liveStatus === "configured" && assistant.liveSelected && (
              <label className="toggle-label">
                Gemini-röst
                <select
                  value={assistant.liveVoice}
                  disabled={busy}
                  onChange={(event) => assistant.setLiveVoice(event.target.value as LiveVoice)}
                >
                  {liveVoices.map((voice) => (
                    <option key={voice} value={voice}>{voice} · {voiceStyles[voice]}</option>
                  ))}
                </select>
              </label>
            )}
            {assistant.liveStatus === "missing_key" && <p className="agent-stale">Gemini-nyckeln saknas på servern.</p>}
            {assistant.liveStatus === "missing_sdk" && <p className="agent-stale">Gemini SDK saknas i proxyns röstmiljö.</p>}
            {assistant.liveSelected && <>
              <p>Under ett samtal skickas mikrofonljud till Google Gemini.</p>
              <More><p>Ett byte av röst gäller från nästa samtal.</p></More>
            </>}
            {!assistant.liveSelected && <>
              <label className="toggle-label">
                Läs upp svar
                <input
                  type="checkbox"
                  checked={assistant.readAloud}
                  onChange={(event) => assistant.setReadAloud(event.target.checked)}
                />
              </label>
              <label className="toggle-label">
                Automatisk samtalsväxling
                <input
                  type="checkbox"
                  checked={assistant.continuous}
                  onChange={(event) => assistant.setContinuous(event.target.checked)}
                />
              </label>
              <More><p>Din tur avslutas efter cirka två sekunders paus. Mikrofonen är av medan JARVIS svarar.</p></More>
            </>}
          </section>
          <section className="settings-group" aria-labelledby="settings-notices">
            <h3 id="settings-notices"><Icon name="bell" size={18} />Notiser</h3>
            <p>{noticeRouteText[noticeRoute]}</p>
            <More><p>Påminnelser, agentresultat och proaktiva uppdateringar skickas från servern även när JARVIS är stängt.</p></More>
          </section>
          {appleMobile && (
            <section className="settings-group" aria-labelledby="settings-siri">
              <h3 id="settings-siri"><Icon name="speaker" size={18} />Siri</h3>
              <SiriShortcut />
            </section>
          )}
          {appleMobile && (
            <section className="settings-group" aria-labelledby="settings-microphone">
              <h3 id="settings-microphone"><Icon name="mic" size={18} />Mikrofon</h3>
              <MicrophoneHelp />
            </section>
          )}
          <section className="settings-group" aria-labelledby="settings-display">
            <h3 id="settings-display"><Icon name="eye" size={18} />Utseende</h3>
            <label className="toggle-label">
              Stilla animationer
              <input
                type="checkbox"
                checked={reduced}
                onChange={(event) => setReduced(event.target.checked)}
              />
            </label>
            <p>Systemets inställning för reducerad rörelse respekteras alltid.</p>
          </section>
          <section className="settings-group" aria-labelledby="settings-connection">
            <h3 id="settings-connection"><Icon name="link" size={18} />Anslutning</h3>
            <p className="connection-row" data-status={assistant.connected ? "ledig" : "otillgänglig"}>
              <i className="agent-dot" />{assistant.connected ? "Hermes är anslutet." : "Hermes är inte anslutet."}
            </p>
            <p className="connection-row" data-status={assistant.sttReady ? "ledig" : "otillgänglig"}>
              <i className="agent-dot" />{assistant.sttReady ? "Lokal taligenkänning är redo." : "Lokal taligenkänning är inte redo."}
            </p>
            <button className="quiet-button" onClick={() => void assistant.checkConnection()}>
              Kontrollera anslutning
            </button>
          </section>
          <section className="settings-group settings-version" aria-labelledby="settings-version">
            <h3 id="settings-version"><Icon name="info" size={18} />Version</h3>
            <p>
              Gränssnitt {updates.frontend ?? "utveckling"} · Server {updates.server ?? "okänd"}
            </p>
            {updates.note && <p aria-live="polite">{updates.note}</p>}
            {updates.available ? (
              <button className="primary-button" onClick={updates.install}>Uppdatera nu</button>
            ) : (
              <button className="quiet-button" disabled={updates.checking} onClick={() => void updates.check()}>
                {updates.checking ? "Kontrollerar …" : "Sök efter uppdatering"}
              </button>
            )}
          </section>
        </dialog>
      )}
    </div>
  );
}
