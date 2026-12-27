import { useEffect, useRef, useState, type ReactNode } from "react";
import AgentApproval, { type Approvals } from "./AgentApprovals";
import AgentOrb from "./AgentOrb";
import Fold from "./Fold";
import Icon from "./Icon";
import More from "./More";
import { api } from "./assistantApi";
import { HERMES_OUTCOMES, clock, isTask, since, type AgentCard, type AgentHistory, type HermesRun, type TaskSummary } from "./agents";

const LOG_ROWS = 6;
const MARK_MS = 2600;
const MARK_WINDOW_MS = 4000;  // A question that arrives later than this never moves the page.
const ENDED: Record<string, string> = {
  completed: "Klar", failed: "Misslyckades", interrupted: "Avbröts", stopped: "Stoppades", closed: "Stängdes",
};
type Work = TaskSummary | HermesRun;

export function StatusPill({ status, text }: { status: string; text: string }) {
  return <span className="agent-pill" data-status={status}><i className="agent-dot" />{text}</span>;
}

const ended = (work: Work) => isTask(work) ? work.utfall ?? ENDED[work.status] ?? work.statustext
  : HERMES_OUTCOMES[work.utfall ?? work.status ?? ""] ?? "Avslutad";
// The colour of an outcome: a workflow that asks for a check is not the same as finished work.
const tone = (work: Work) => !isTask(work) ? work.utfall ?? work.status ?? "" : work.utfall === "Behöver dig" ? "interrupted" : work.status;
const isBad = (work: Work) => ["failed", "interrupted"].includes(tone(work));
const ago = (time?: string | null) => {
  const text = since(time);
  return !text ? "" : text === "nyss" ? "nyss" : `för ${text} sedan`;
};

// One agent, always one card. From the top: the question it waits for, what it does now or has just done, its latest
// result on one line, and its older work under "Historik". The same card follows the work from question to outcome.
export default function AgentPanel({ card, stale, approvals, question, marked, onOpen }: {
  card: AgentCard;
  stale: boolean;
  approvals: Approvals;
  question?: ReactNode;  // A question from Hermes in the call.
  marked?: number;  // Changes when the home view asks for this card.
  onOpen: (id: string) => void;
}) {
  const { uppdrag: current, senaste: latest } = card;
  const box = useRef<HTMLElement>(null);
  const [glow, setGlow] = useState(false);
  // An outcome is the card's own state while it is new or needs an answer. Later it is only a line below.
  const outcome = !current && !stale && latest && (card.nytt || card.status === "kontroll") ? latest : null;
  const waiting = card.status === "väntar" || !!question;
  const status = stale ? "okänd" : outcome && !waiting ? tone(outcome) : question ? "väntar" : card.status;
  const text = stale ? "Inte aktuell" : outcome && !waiting ? (ended(outcome).startsWith("Klar") ? "Klar" : ended(outcome))
    : question ? "Väntar på dig" : card.statustext;
  const asked = approvals.pending.length > 0 || !!question;
  const handingOver = !stale && isTask(current) && !!current.flöde;

  useEffect(() => {
    if (!marked || !box.current || Date.now() - marked > MARK_WINDOW_MS) return;
    const still = !!box.current.closest('[data-reduced-motion="true"]') || matchMedia("(prefers-reduced-motion: reduce)").matches;
    box.current.scrollIntoView({ block: innerWidth > 760 ? "nearest" : "start", behavior: still ? "auto" : "smooth" });
    box.current.focus({ preventScroll: true });
    setGlow(true);
    const timer = window.setTimeout(() => setGlow(false), MARK_MS);
    return () => window.clearTimeout(timer);
  }, [marked, asked]);  // Once more when the question has arrived and the card has its full height.

  return (
    <article ref={box} className="agent-panel" data-agent={card.id} data-status={status} data-flow={handingOver}
      data-outcome={outcome && !waiting ? tone(outcome) : undefined} data-marked={glow} tabIndex={-1} aria-label={card.namn}>
      <div className="agent-rail" aria-hidden="true"><AgentOrb id={card.id} size="large" /></div>
      <div className="agent-panel-body">
        <div className="agent-panel-head">
          <h3>{card.namn}</h3>
          <StatusPill key={text} status={status} text={text} />
        </div>
        <Fold wide open={!!question}>{question}</Fold>
        <AgentApproval agent={card.id} approvals={approvals} />
        {!stale && approvals.unread && card.godkännanden > 0 && !question && (
          <p className="agent-waiting"><Icon name="alert" size={15} />Ett godkännande väntar men kunde inte hämtas.</p>
        )}
        <Now card={card} stale={stale} outcome={outcome} onOpen={onOpen} />
        <Fold wide open={!!latest && !outcome}>{latest && <Row work={latest} label="Senast" onOpen={onOpen} />}</Fold>
        <Log card={card} hidden={[current, latest]} onOpen={onOpen} />
      </div>
    </article>
  );
}

// What the agent does now, or the outcome it has just reached. The place stays the same when one becomes the other.
function Now({ card, stale, outcome, onOpen }: { card: AgentCard; stale: boolean; outcome: Work | null; onOpen: (id: string) => void }) {
  const current = card.uppdrag;
  const work = current ?? outcome;
  const bad = !!outcome && isBad(outcome);
  let line = "";
  let about = "";
  if (isTask(current)) {
    line = current.puls_saknas ? `Tyst i ${current.projektnamn} sedan ${clock(current.senaste_puls)}`
      : `${current.arbete} i ${current.projektnamn}${current.stoppas ? ", stoppas nu" : ""}`;
    about = current.beskrivning ?? "";
  } else if (current) line = `Undersöker: ${current.beskrivning || "en uppgift från samtalet"}`;
  else if (outcome) {
    line = `${ended(outcome)}${isTask(outcome) ? ` i ${outcome.projektnamn}` : ""} ${ago(outcome.avslutad)}`.trim();
    about = (isTask(outcome) && outcome.sammanfattning) || outcome.beskrivning || "";
  } else if (stale || card.status === "okänd") line = "Läget är okänt";
  else if (card.status === "otillgänglig") line = "Svarar inte på servern";
  else if (!card.senaste && card.status !== "väntar") line = "Inga uppdrag ännu";
  return (
    <Fold open={!!line}>
      <div className="agent-current">
        <p className="agent-now clamp" data-bad={bad}>{line}</p>
        {/* Why something failed is never cut. */}
        {about && <p className={bad ? "agent-about" : "agent-about clamp two"}>{about}</p>}
        {isTask(work) && (
          <button type="button" className={bad ? "agent-action urgent" : "agent-action"} onClick={() => onOpen(work.id)}>
            {current ? "Följ uppdraget" : bad ? "Se vad som hände" : "Granska resultatet"}<Icon name="chevron" size={14} />
          </button>
        )}
        {current && !isTask(current) && <p className="agent-meta">
          {current.källa === "röst" ? "Röstuppgift" : "Textfråga"} · startade {clock(current.startad)}
        </p>}
        {isTask(current) && <p className="agent-meta">
          {current.position && `${current.position} · `}Startade {clock(current.startad)}
          {current.senaste_puls && ` · livstecken ${clock(current.senaste_puls)}`}
        </p>}
      </div>
    </Fold>
  );
}

// One finished piece of work on one line. Its own dot has the colour of the outcome, never the whole card.
function Row({ work, label, onOpen }: { work: Work; label?: string; onOpen: (id: string) => void }) {
  const what = isTask(work) ? work.sammanfattning || work.beskrivning : work.beskrivning;
  const time = work.avslutad || work.startad || (isTask(work) ? work.skapad : "");
  const content = <>
    <i className="agent-dot" />
    <span className="clamp one"><strong>{ended(work)}</strong>{isTask(work) && ` ${work.projektnamn}`}{what && ` · ${what}`}</span>
    <time>{label ? since(time).split(" ").slice(0, 2).join(" ") : clock(time)}</time>
  </>;
  if (!isTask(work)) return <div className="agent-line" data-status={tone(work)}>{content}</div>;
  const action = isBad(work) ? "Se vad som hände" : "Granska resultatet";
  return (
    <button type="button" className="agent-line" data-status={tone(work)} onClick={() => onOpen(work.id)}
      aria-label={`${action}. ${label ? `${label}: ` : ""}${ended(work)} i ${work.projektnamn} ${ago(time)}`}>
      {content}<Icon name="chevron" size={13} />
    </button>
  );
}

// The agent's older work, newest first. It is read from the journal when it is opened.
function Log({ card, hidden, onOpen }: { card: AgentCard; hidden: (Work | null)[]; onOpen: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Work[]>();
  const [error, setError] = useState(false);
  const [limit, setLimit] = useState(LOG_ROWS);
  const key = (work: Work | null) => !work ? "" : isTask(work) ? work.id : `hermes-${work.startad}`;
  const shown = hidden.map(key);
  const version = shown.join();
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void api(`/agents/history?${new URLSearchParams({ agent: card.id, project: "", status: "" })}`, { signal: controller.signal })
      .then((response) => response.json())
      .then((body: AgentHistory) => {
        setRows(card.id === "hermes" ? body.hermes.filter((run) => run.status !== "running")
          : body.uppdrag.filter((task) => task.agent === card.id && !["prepared", "starting", "running"].includes(task.status)));
        setError(false);
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [open, card.id, version]);
  const older = rows?.filter((row) => !shown.includes(key(row)));
  return (
    <More label="Historik" onToggle={setOpen}>
      {error && <p className="agent-stale">Historiken kunde inte hämtas.</p>}
      {!rows && !error && <p>Hämtar …</p>}
      {older && !older.length && <p>Inga äldre uppdrag.</p>}
      {!!older?.length && <ol className="agent-log">
        {older.slice(0, limit).map((row) => <li key={key(row)}><Row work={row} onOpen={onOpen} /></li>)}
      </ol>}
      {older && older.length > limit && <button type="button" className="agent-link" onClick={() => setLimit(limit + 20)}>
        Visa fler ({older.length - limit})<Icon name="chevron" size={14} />
      </button>}
      {card.roll && <p className="agent-meta">{card.roll}{card.historik_källa && ` ${card.historik_källa}`}</p>}
    </More>
  );
}
