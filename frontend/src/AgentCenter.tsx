import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import ProjectWork, { CorrectionRound, Proof } from "./ProjectWork";
import { useApprovals } from "./AgentApprovals";
import AgentPanel, { StatusPill } from "./AgentPanel";
import AgentOrb from "./AgentOrb";
import More from "./More";
import Icon from "./Icon";
import { closeSheet } from "./afterPaint";
import { api, jsonBody } from "./assistantApi";
import { showPreview } from "./resultView";
import {
  HERMES_OUTCOMES, clock, isTask,
  type AgentCard, type AgentHistory, type AgentId, type AgentOverview, type TaskDetail, type TaskSummary,
} from "./agents";

const CONFIRM_MS = 6000;
const STATUS_FILTERS = [
  ["", "Alla"], ["pågår", "Pågår"], ["klart", "Klart"], ["misslyckat", "Misslyckat"],
  ["stoppat", "Stoppat"], ["väntar", "Väntar"], ["inaktuellt", "Inaktuellt"],
] as const;

const TABS = [["overview", "Översikt"], ["projects", "Projekt"], ["history", "Historik"]] as const;
type Tab = (typeof TABS)[number][0];
// The card that the home view asked for, and when.
export type AgentMark = { agent: AgentId; at: number };

// The order the work travels: Hermes researches, Codex builds, Claude Code reviews.
const CHAIN: AgentId[] = ["hermes", "codex", "claude"];
const NAMES: Record<AgentId, string> = { hermes: "Hermes", codex: "Codex", claude: "Claude Code" };

// JARVIS' control centre for the AI agents. Everything shown comes from the server's real records;
// the voice call keeps running while this page is open (the page is part of the same app).
// The overview is always exactly three cards. Everything about an agent, also its questions, is in its own card.
export default function AgentCenter({ overview, stale, receivedAt, refresh, voice, question, mark }: {
  overview: AgentOverview | null;
  stale: boolean;
  receivedAt: number;
  refresh: () => Promise<void>;
  voice: ReactNode;
  question?: ReactNode;  // Hermes asks for something in the call.
  mark?: AgentMark;
}) {
  const [selected, setSelected] = useState<string>();
  const [tab, setTab] = useState<Tab>("overview");
  const working = overview?.arbetar ?? 0;
  const summary = !overview ? (stale ? "Agentstatus kan inte läsas just nu" : "Hämtar agentstatus …")
    : working === 0 ? "Ingen agent arbetar just nu"
      : working === 1 ? "1 agent arbetar just nu" : `${working} agenter arbetar just nu`;
  // Without an answer from the server every agent is shown as unknown, never as idle or missing.
  const cards = CHAIN.map((id) => overview?.agenter.find((card) => card.id === id) ?? unknownAgent(id, !overview && !stale));
  const approvals = useApprovals(cards.reduce((sum, card) => sum + card.godkännanden, 0), refresh);
  // The shared steps are only shown when several agents work together: one agent's work is all in its card.
  const live = stale ? [] : cards.map((card) => card.uppdrag).filter(isTask).filter((task) => task.samarbete)
    .filter((task, index, all) => all.findIndex((other) => (other.flöde ?? other.id) === (task.flöde ?? task.id)) === index);

  return (
    <section className="agent-center" aria-labelledby="agent-center-title">
      <header className="agent-hero">
        <div>
          <h2 id="agent-center-title">AI-agenter</h2>
          <p className="agent-hero-summary" aria-live="polite" data-working={working > 0 && !stale}>{summary}</p>
        </div>
        {voice}
        {stale && (
          <p className="agent-stale" role="status">
            <Icon name="alert" size={17} />
            <span>Ingen kontakt med servern{receivedAt ? `. Senast uppdaterad ${clock(new Date(receivedAt).toISOString())}` : ""}.</span>
          </p>
        )}
      </header>
      {tab !== "overview" && question && <div className="agent-question">{question}</div>}
      <div className="agent-tabs" role="tablist" aria-label="Agentvyer"
        style={{ "--tab": TABS.findIndex(([id]) => id === tab) } as CSSProperties}>
        {TABS.map(([id, name]) => (
          <button key={id} type="button" role="tab" id={`agent-tab-${id}`} aria-selected={tab === id}
            aria-controls="agent-view" onClick={() => setTab(id)}>{name}</button>
        ))}
      </div>
      <div className="agent-view" id="agent-view" role="tabpanel" aria-labelledby={`agent-tab-${tab}`} key={tab}>
        {tab === "overview" && <>
          <div className="agent-stage">
            {cards.map((card) => (
              <AgentPanel key={card.id} card={card} stale={stale} approvals={approvals} onOpen={setSelected}
                question={card.id === "hermes" ? question : undefined} marked={mark?.agent === card.id ? mark.at : undefined} />
            ))}
          </div>
          {live.map((task) => <LiveFlow key={task.flöde ?? task.id} task={task} />)}
        </>}
        {tab === "projects" && <ProjectWork onOpen={setSelected} />}
        {tab === "history" && <History onOpen={setSelected} refreshKey={overview?.uppdaterad} />}
      </div>
      {selected && (
        <TaskSheet id={selected} onClose={() => setSelected(undefined)} onChanged={refresh} />
      )}
    </section>
  );
}

const unknownAgent = (id: AgentId, loading: boolean): AgentCard => ({
  id, namn: NAMES[id], roll: "", status: "okänd", statustext: loading ? "Hämtar …" : "Status okänd", uppdrag: null, senaste: null, godkännanden: 0,
});

const STEP_STATE: Record<string, string> = { "Inte startat": "future", "Pågår": "running", "Startar": "running" };

// The steps of a workflow that several agents share, read from the task's own record.
function LiveFlow({ task }: { task: TaskSummary }) {
  const [detail, setDetail] = useState<TaskDetail>();
  useEffect(() => {
    const controller = new AbortController();
    const read = () => {
      if (document.hidden) return;
      void api(`/agents/tasks/${task.id}`, { signal: controller.signal })
        .then((response) => response.json())
        .then((body: TaskDetail) => { if (body.id === task.id) setDetail(body); })
        .catch(() => {});  // The cards above still show the work; only the steps are missing.
    };
    read();
    const timer = window.setInterval(read, 5000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [task.id]);
  if (!detail?.flödessteg?.length) return null;
  return (
    <section className="live-flow" aria-label={`Arbetsflöde i ${task.projektnamn}`}>
      <h3>Gemensamt arbete i {task.projektnamn}</h3>
      <ol>
        {detail.flödessteg.map((step, index) => (
          <li key={index} data-state={STEP_STATE[step.status] ?? "done"}>
            <strong>{step.steg}</strong><span>{step.status}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function History({ onOpen, refreshKey }: { onOpen: (id: string) => void; refreshKey?: string }) {
  const [agent, setAgent] = useState("");
  const [project, setProject] = useState("");
  const [status, setStatus] = useState("");
  const [data, setData] = useState<AgentHistory | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ agent, project, status });
    void api(`/agents/history?${query}`, { signal: controller.signal })
      .then((response) => response.json())
      .then((body: AgentHistory) => { setData(body); setError(""); })
      .catch(() => { if (!controller.signal.aborted) setError("Historiken kunde inte hämtas."); });
    return () => controller.abort();
  }, [agent, project, status, refreshKey]);

  const rows: (TaskSummary | AgentHistory["hermes"][number])[] = [
    ...(data?.uppdrag ?? []), ...(agent === "" || agent === "hermes" ? data?.hermes ?? [] : []),
  ].filter((row) => agent !== "hermes" || row.agent === "hermes");

  return (
    <section className="agent-history" aria-labelledby="agent-history-title">
      <h3 id="agent-history-title" className="visually-hidden">Uppdragshistorik</h3>
          <div className="agent-filters">
            <label>Agent
              <select value={agent} onChange={(event) => setAgent(event.target.value)}>
                <option value="">Alla</option>
                <option value="codex">Codex</option>
                <option value="claude">Claude Code</option>
                <option value="hermes">Hermes</option>
              </select>
            </label>
            <label>Projekt
              <select value={project} onChange={(event) => setProject(event.target.value)}>
                <option value="">Alla</option>
                {(data?.projekt ?? []).map((item) => <option key={item.id} value={item.id}>{item.namn}</option>)}
              </select>
            </label>
            <label>Status
              <select value={status} onChange={(event) => setStatus(event.target.value)}>
                {STATUS_FILTERS.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              </select>
            </label>
          </div>
          {error && <p className="agent-stale">{error}</p>}
          {data && !rows.length && <p className="agent-empty">Inga uppdrag matchar filtret.</p>}
          <ul className="agent-history-list">
            {rows.map((row) => isTask(row) ? (
              <li key={row.id} data-status={row.status}>
                <button type="button" onClick={() => onOpen(row.id)}>
                  <AgentOrb id={row.agent} size="small" />
                  <span className="agent-history-main">
                    <strong>{row.projektnamn}</strong>
                    <span>{row.agentnamn} · {row.arbete}</span>
                  </span>
                  <span className="agent-history-side">
                    <StatusPill status={row.status} text={row.statustext} />
                    <time>{clock(row.avslutad || row.startad || row.skapad)}</time>
                  </span>
                </button>
              </li>
            ) : (
              <li key={`hermes-${row.startad}`} data-status={row.status}>
                <div className="agent-history-row">
                  <AgentOrb id="hermes" size="small" />
                  <span className="agent-history-main">
                    <strong>{row.källa === "röst" ? "Röstuppgift" : "Textfråga"}</strong>
                    <span className="clamp two">Hermes · {row.beskrivning}</span>
                  </span>
                  <span className="agent-history-side">
                    <StatusPill status={row.status} text={HERMES_OUTCOMES[row.status] ?? row.status} />
                    <time>{clock(row.avslutad || row.startad)}</time>
                  </span>
                </div>
              </li>
            ))}
          </ul>
          <More><p>Hermes egen historik finns i Hermes. Här visas bara körningar som JARVIS startat sedan servern startade.</p></More>
    </section>
  );
}

function TaskSheet({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const [task, setTask] = useState<TaskDetail | null>(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState("");
  const [reload, setReload] = useState(0);
  const [dismissing, setDismissing] = useState(false);
  const [closing, setClosing] = useState<"" | "confirm" | "sending">("");
  const sheet = useRef<HTMLDialogElement>(null);
  const active = task?.status === "running" || task?.status === "starting";

  useEffect(() => {
    const controller = new AbortController();
    void api(`/agents/tasks/${id}`, { signal: controller.signal })
      .then((response) => response.json())
      .then((body: TaskDetail) => { setTask(body); setError(""); })
      .catch(() => { if (!controller.signal.aborted) setError("Uppdraget kunde inte hämtas."); });
    return () => controller.abort();
  }, [id, reload]);

  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => { if (!document.hidden) setReload((value) => value + 1); }, 4000);
    return () => window.clearInterval(timer);
  }, [active]);

  useEffect(() => {
    if (!confirming) return;
    const timer = window.setTimeout(() => setConfirming(false), CONFIRM_MS);
    return () => window.clearTimeout(timer);
  }, [confirming]);

  // A native dialog lies in the browser's top layer: nothing from the page can be drawn over it.
  useEffect(() => { if (!sheet.current?.open) sheet.current?.showModal(); }, []);

  function stop() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    // The existing stop: the worker ends the agent's process tree; the next step never starts.
    void api(`/tasks/${id}/stop`, { method: "POST" })
      .then(() => setNote("Avbrott begärt. Agenten avslutas inom några sekunder."))
      .catch((cause: Error) => setNote(cause.message))
      .finally(() => { setReload((value) => value + 1); onChanged(); });
  }

  function dismiss() {
    if (!task?.flöde) return;
    setDismissing(true);
    // The existing dismiss: the workflow stays in the history, it only stops asking for a check.
    void api(`/workflows/${task.flöde}/dismiss`, { method: "POST" })
      .then(() => setNote("Avfärdat. Uppdraget finns kvar i historiken."))
      .catch((cause: Error) => setNote(cause.message))
      .finally(() => { setDismissing(false); setReload((value) => value + 1); onChanged(); });
  }

  function closeDead() {
    if (closing !== "confirm") {
      setClosing("confirm");
      return;
    }
    setClosing("sending");
    // The server proves that every process has ended before it releases the project.
    void api(`/tasks/${id}/close`, jsonBody({ confirm: true }))
      .then(() => setNote("Stängt. Projektet är fritt igen. Osparat arbete läggs undan i Git vid nästa uppdrag."))
      .catch((cause: Error) => setNote(cause.message))
      .finally(() => { setClosing(""); setReload((value) => value + 1); onChanged(); });
  }

  const result = task?.resultat;
  return (
    <dialog ref={sheet} className="settings-dialog agent-sheet" aria-labelledby="agent-sheet-title" onClose={onClose}
      onClick={(event) => { if (event.target === event.currentTarget) sheet.current?.close(); }}>
        <header className="agent-sheet-head">
          {task && <AgentOrb id={task.agent} />}
          <div className="agent-sheet-title">
            <p className="agent-eyebrow">{task ? task.agentnamn : "Uppdrag"}</p>
            <h3 id="agent-sheet-title">{task ? `${task.arbete} i ${task.projektnamn}` : error ? "Kunde inte öppnas" : "Hämtar …"}</h3>
            {task && <StatusPill status={task.status} text={task.statustext + (task.stoppas ? " · stoppas" : "")} />}
          </div>
          <button type="button" className="icon-button" aria-label="Stäng uppdraget" onClick={() => closeSheet(sheet.current)}>
            <Icon name="close" />
          </button>
        </header>
        {error && <p className="agent-stale">{error}</p>}
        {task && (
          <div className="agent-sheet-body">
            {task.blockerare.length > 0 && (
              <div className="agent-alert" data-status={task.status}>
                <Icon name="alert" size={20} />
                <ul className="agent-blockers">{task.blockerare.map((item) => <li key={item}>{item}</li>)}</ul>
              </div>
            )}
            {task.kan_stängas && (
              <div className="agent-stop">
                <button type="button" className={closing ? "danger-button" : "primary-button"} disabled={closing === "sending"}
                  onClick={closeDead}>
                  {closing === "sending" ? "Kontrollerar processerna …" : closing ? "Bekräfta: uppdraget är dött" : "Stäng och släpp spärren"}
                </button>
                <p className="agent-footnote">JARVIS kontrollerar först att alla processer är avslutade.</p>
              </div>
            )}
            {task.kan_avfärdas && !task.kan_stängas && (
              <button type="button" className="quiet-button" disabled={dismissing} onClick={dismiss}>
                Avfärda kontrollen
              </button>
            )}
            {note && <p className="agent-note" aria-live="polite">{note}</p>}
            {task.beskrivning && <Block title="Du bad om"><LongText text={task.beskrivning} /></Block>}
            {result && <Block title="Resultat">
              <LongText text={result.sammanfattning || "Ingen sammanfattning rapporterades."} />
              {result.tester && <span className="result-chip" data-tests={result.tester}>
                <Icon name={result.tester === "passed" ? "check" : "alert"} size={15} />
                {result.tester === "passed" ? "Tester godkända" : result.tester === "failed" ? "Tester misslyckades" : result.tester === "not_run" ? "Tester inte körda" : `Tester: ${result.tester}`}
              </span>}
              {result.förhandsvisning && (
                <button type="button" className="primary-button" onClick={() => {
                  showPreview({ url: result.förhandsvisning!, project: task.projekt, name: task.projektnamn });
                  onClose();
                }}>Visa förhandsvisningen</button>
              )}
            </Block>}
            {result && result.anmärkningar.length > 0 && (
              <Block title={result.anmärkningar.length === 1 ? "1 anmärkning" : `${result.anmärkningar.length} anmärkningar`}>
                <ul className="agent-findings">
                  {result.anmärkningar.map((item, index) => (
                    <li key={index} data-severity={item.allvar}>
                      <span>{item.problem}</span>
                      <More>
                        <p><code>{item.fil}{item.rad ? `:${item.rad}` : ""}</code></p>
                        {item.förslag && <p>{item.förslag}</p>}
                      </More>
                    </li>
                  ))}
                </ul>
              </Block>
            )}
            {task.rättning && <CorrectionRound value={task.rättning} />}
            {task.flödessteg && (
              <Block title="Steg">
                <ol className="agent-steps">
                  {task.flödessteg.map((step, index) => (
                    <li key={index} data-state={STEP_STATE[step.status] ?? "done"}><span>{step.steg}</span><em>{step.status}</em></li>
                  ))}
                </ol>
              </Block>
            )}
            {active && !task.stoppas && (
              <div className="agent-stop">
                <button type="button" className={confirming ? "danger-button" : "quiet-button"} onClick={stop}>
                  {confirming ? "Bekräfta: avbryt uppdraget" : "Avbryt uppdraget"}
                </button>
                {confirming && <p className="agent-footnote">Agenten avslutas, nästa steg startar inte och mappen lämnas orörd.</p>}
              </div>
            )}
            <More>
              <Block title="Fakta">
                <dl className="agent-facts">
                  <dt>Projekt</dt><dd>{task.projektnamn}</dd>
                  <dt>Agent</dt><dd>{task.agentnamn}</dd>
                  {task.position && <><dt>Plats i flödet</dt><dd>{task.position}</dd></>}
                  {task.planversion && <><dt>Planversion</dt><dd>{task.planversion}</dd></>}
                  {task.mapp && <><dt>Mapp</dt><dd><code>{task.mapp}</code></dd></>}
                </dl>
              </Block>
              <Block title="Händelser">
                <ol className="agent-timeline">
                  {task.händelser.map((event) => (
                    <li key={event.vad}><span>{event.vad}</span><time>{clock(event.när)}</time></li>
                  ))}
                </ol>
                {task.flödessammanfattning && <p className="agent-meta">{task.flödessammanfattning}</p>}
              </Block>
              {result && (result.tester || result.testkörningar.length > 0) && (
                <Block title="Tester">
                  <ul className="agent-files">{result.testkörningar.map((test) => <li key={test}><code>{test}</code></li>)}</ul>
                  <p className="agent-footnote">{result.testkälla}</p>
                  {result.kontroll && <Proof value={result.kontroll} />}
                </Block>
              )}
              {result && result.commits.length > 0 && (
                <Block title="Lokala commits">
                  <ul className="agent-files">{result.commits.map((commit) => <li key={commit}><code>{commit}</code></li>)}</ul>
                </Block>
              )}
              {result && result.ändrade_filer.length > 0 && (
                <Block title={`Ändrade filer (${result.antal_ändrade_filer})`}>
                  <ul className="agent-files">{result.ändrade_filer.map((file) => <li key={file}><code>{file}</code></li>)}</ul>
                </Block>
              )}
              {result?.förhandsvisning_saknas && <p className="agent-footnote">{result.förhandsvisning_saknas}</p>}
            </More>
          </div>
        )}
    </dialog>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="agent-block">
      <h4>{title}</h4>
      {children}
    </section>
  );
}

const LONG_TEXT = 220;

// A long request or report starts with its first lines. The whole text is one tap away.
function LongText({ text }: { text: string }) {
  if (text.length <= LONG_TEXT) return <p>{text}</p>;
  return <details className="long-text">
    <summary><span className="clamp">{text}</span><span className="long-text-more">Läs allt</span></summary>
    <p>{text}</p>
  </details>;
}
