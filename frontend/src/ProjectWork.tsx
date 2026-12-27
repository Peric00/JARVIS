import { useEffect, useState } from "react";
import { api, jsonBody } from "./assistantApi";
import AgentOrb from "./AgentOrb";
import Icon from "./Icon";
import More from "./More";
import type { AgentId, Correction } from "./agents";

type Receipt = {
  status: string; total?: number; failed?: number[]; commit?: string; current?: boolean;
  command?: string; finished?: string; exit_code?: number; checks?: string[]; uncovered?: string[];
};
type Step = {
  id: string; agent: string; state: string; kind: string; write?: boolean;
  start?: string; end?: string; error?: string; summary?: string; receipt?: Receipt;
  reported?: string; commit?: string; after?: string; correction?: Correction | null;
};
type Flow = { research?: { question: string; summary: string; end: string }; id: string; version: number; goal: string; plan: string[]; state: string; steps: Step[] };
type Entry = { text: string; at: string };
type Project = {
  id: string; name: string; purpose?: string; status: string; updated: string;
  next?: string; decision?: Entry; progress?: Entry; note?: Entry & { minutes: number };
  git: { source: string; checked: string; head?: string; branch?: string; changes?: number;
         ahead?: number | null; commits?: string[] };
  receipt?: Receipt; flows: Flow[]; release?: string;
  research?: { question: string; answer: string; sources: string[]; at: string };
  plan?: { version: number; approved: string } | null; mandate?: string | null; workspace?: boolean;
};
const states: Record<string, string> = {
  prepared: "Väntar på godkännande", starting: "Startar", running: "Pågår", completed: "Avslutat",
  stopped: "Stoppat", interrupted: "Avbrutet", failed: "Misslyckades", attention: "Behöver kontroll",
  expired: "Inaktuellt", completed_with_findings: "Anmärkningar kvar", rejected: "Nekat",
  passed: "Godkänt", stale: "Inaktuellt", unconfigured: "Ingen kontroll körd", blocked: "Blockerat",
  not_run: "Ej kört",
};
const kinds: Record<string, string> = {
  implement: "Implementation", review: "Granskning", diagnose: "Diagnos", fix: "Åtgärd", change: "Ändring", test: "Testkörning",
};
const NEWEST_FLOWS = 3;
const when = (date: string) => new Date(date).toLocaleString("sv-SE", {dateStyle:"short", timeStyle:"short"});

export function Proof({ value }: { value: Receipt }) {
  return <details className="work-proof" data-state={value.current === false ? "stale" : value.status}>
    <summary>JARVIS · {states[value.status] ?? "Ej verifierat"}
      {value.total != null && ` · ${value.total} kontroller`}
      {value.current === false && " · historiskt resultat, nuläget är okänt"}
    </summary>
    {!!value.checks?.length && <p>Projektets egna kontroller: {value.checks.join(", ")}.</p>}
    {!!value.uncovered?.length && <p>Täcks inte av kontrollerna: {value.uncovered.join(", ")}.</p>}
    {value.command && <code>{value.command} · exit {value.exit_code ?? "okänd"}</code>}
    {value.finished && <p>{when(value.finished)} · {value.commit?.slice(0,8) ?? "Ingen verifierad commit"}</p>}
    {!!value.failed?.length && <p>Kontroll {value.failed.join(", ")} misslyckades.</p>}
    {!value.command && <p>Ingen oberoende körning kan bekräftas.</p>}
  </details>;
}

const corrections: Record<Correction["utfall"], string> = {
  "pågår": "Codex rättar felet nu", "godkänd": "Rättat, kontrollerna godkändes",
  "underkänd": "Kontrollerna föll även efter rättningen", "ej bedömd": "Rättningen kunde inte bedömas",
  "avbruten": "Rättningen avbröts",
};

// The one correction round: which checks failed first, and how it ended.
export function CorrectionRound({ value }: { value: Correction }) {
  return <details className="work-proof correction-round" data-state={value.utfall}>
    <summary>Rättningsrunda · {corrections[value.utfall] ?? "Okänt utfall"}</summary>
    {value.fel.length ? value.fel.map((item) => <div key={item.namn}>
      <p>Föll först: {item.namn}</p>
      {item.utdrag && <code>{item.utdrag}</code>}
    </div>) : <p>Vilka kontroller som föll först är inte sparat.</p>}
    {value.start && <p>{when(value.start)}{value.slut && " – " + when(value.slut)}</p>}
  </details>;
}

// One piece of work: the goal and how it went. Every step shows who did what and how it ended; errors are
// always written out. Times, the agent's own report and the receipts are behind "Visa mer".
function Timeline({ flow, onOpen }: { flow: Flow; onOpen: (id: string) => void }) {
  return <article className="work-flow" data-state={flow.state}>
    <p className="agent-eyebrow work-state"><i className="work-dot" />{states[flow.state] ?? "Okänt läge"}</p>
    <h3>{flow.goal}</h3>
    <ol className="work-line">
      {flow.steps.map((step, index) => <li key={step.id} data-state={step.state}>
        <AgentOrb id={(step.agent === "claude" ? "claude" : "codex") as AgentId} size="small" />
        <div className="work-step">
          <button type="button" className="agent-link" onClick={() => onOpen(step.id)}>
            {kinds[step.kind] ?? "Arbetssteg"} · {step.agent === "claude" ? "Claude Code" : "Codex"}
            <Icon name="chevron" size={14} />
          </button>
          <p className="work-outcome">{states[step.state] ?? "Okänt läge"}</p>
          {step.error && <p className="agent-stale">{step.error}</p>}
          {step.summary && <p className="clamp two">{step.summary}</p>}
          {step.correction && <CorrectionRound value={step.correction} />}
          <More>
            {step.summary && <p>{step.summary}</p>}
            {step.start && <p className="agent-meta">{when(step.start)}{step.end && " – " + when(step.end)}</p>}
            {(step.write === false || step.after) && <p>{[step.write === false && "Arbetar skrivskyddat", step.after && `Efter steg ${index}`].filter(Boolean).join(" · ")}</p>}
            {step.reported && <p>Agentens testbesked · {states[step.reported] ?? "Okänt"}</p>}
            {step.receipt && <Proof value={step.receipt} />}
          </More>
        </div>
      </li>)}
      {flow.plan.slice(flow.steps.length).map((label, index) =>
        <li key={index} data-state="future"><i className="work-future" /><div className="work-step"><p>{label} · ej startat</p></div></li>)}
    </ol>
    <More>
      <p>Planversion {flow.version}</p>
      {flow.research && <details>
        <summary>Hermes · research avslutad {when(flow.research.end)}</summary>
        <p>{flow.research.question}</p><p>{flow.research.summary}</p>
        <p className="agent-meta">Ej oberoende verifierat</p>
      </details>}
    </More>
  </article>;
}

function WorkNote({ project, refresh }: { project: Project; refresh: () => void }) {
  const [text, setText] = useState(project.note?.text ?? "");
  const [minutes, setMinutes] = useState(project.note?.minutes ?? 25);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  async function save(remove: boolean) {
    setPending(true);
    try {
      await api(`/projects/${project.id}/checkpoint`, remove ? { method: "DELETE" }
        : { ...jsonBody({ text, minutes }), method: "PUT" });
      if (remove) setText("");
      setMessage(remove ? "Nästa steg borttaget." : "Sparat i projektet.");
      refresh();
    } catch (error) { setMessage((error as Error).message); }
    finally { setPending(false); }
  }
  return <details>
    <summary>{project.note ? "Ändra nästa steg" : "Spara nästa steg"}</summary>
    <form onSubmit={event => {event.preventDefault(); void save(false);}}>
      <label>Fortsätt med<input required maxLength={500} value={text} onChange={e => setText(e.target.value)} /></label>
      <label>Minuter<input type="number" min={1} max={480} required value={minutes || ""} onChange={e => setMinutes(Number(e.target.value))} /></label>
      <button className="setting-option" disabled={pending}>Spara</button>
      {project.note && <button className="quiet-button" type="button" disabled={pending} onClick={() => void save(true)}>Ta bort nästa steg</button>}
    </form>
    <span role="status">{message}</span>
  </details>;
}

// The one approval that lets JARVIS start ordinary development by voice in a project without a plan.
// The whole text is shown first and the approval takes two steps.
function Mandate({ project, refresh }: { project: Project; refresh: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState("");
  async function approve() {
    setConfirming(false);
    try {
      await api(`/projects/${project.id}/development`, jsonBody({ confirm: true }));
      refresh();
    } catch (error) { setMessage((error as Error).message); }
  }
  return <section className="work-mandate" aria-label="Löpande utveckling">
    <h3>Låt JARVIS arbeta i {project.name}</h3>
    <p>Agenterna kan inte starta förrän du har godkänt planen, en gång.</p>
    <details><summary>Visa hela planen</summary><pre>{project.mandate}</pre></details>
    {confirming
      ? <button type="button" className="primary-button" onClick={() => void approve()}>Bekräfta godkännandet</button>
      : <button type="button" className="primary-button" onClick={() => setConfirming(true)}>Godkänn löpande utveckling</button>}
    <span role="status">{message}</span>
  </section>;
}

function Workspace({ id, onOpen }: { id: string; onOpen: (id: string) => void }) {
  const [item, setItem] = useState<Project>();
  const [error, setError] = useState("");
  const [revision, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function read() {
      try {
        if (document.hidden) return;
        const data = await (await api(`/projects/${id}/overview`, {signal: controller.signal})).json() as Project;
        if (controller.signal.aborted) return;
        if (data.id !== id || !data.git || !Array.isArray(data.flows)) throw new Error();
        setItem(data);
        setError("");
      } catch {
        if (!controller.signal.aborted) setError("Projektläget kunde inte hämtas. Det som visas kan vara gammalt.");
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(read, 15000);
      }
    }
    void read();
    return () => {controller.abort(); window.clearTimeout(timer);};
  }, [id, revision]);
  const reload = () => refresh(v => v + 1);
  if (!item) return <p className={error ? "agent-stale" : "agent-empty"}>{error || "Hämtar projekt …"}</p>;
  const git = item.git;
  return <>
    {error && <p className="agent-stale">{error}</p>}
    {item.mandate && <Mandate project={item} refresh={reload} />}
    {!item.mandate && item.workspace === false && <p className="agent-stale">
      Projektets kod finns inte på servern ännu, så agenterna kan inte ändra i den.</p>}
    <div className="work-columns">
      <article>
        <p className="agent-eyebrow">Nästa steg</p>
        <h3>{item.next ?? "Inget nästa steg sparat"}</h3>
        <WorkNote project={item} refresh={reload} />
        <More>
          {item.note && <p className="agent-meta">{item.note.minutes} min · sparat {when(item.note.at)}</p>}
          {item.purpose && <p>{item.purpose}</p>}
          {item.status && <p>Sparad status · {when(item.updated)} · {item.status}</p>}
          {item.decision && <p>Beslut · {when(item.decision.at)} · {item.decision.text}</p>}
          {item.progress && <p>Senast sparat · {when(item.progress.at)} · {item.progress.text}</p>}
        </More>
      </article>
      <article>
        <p className="agent-eyebrow">Koden</p>
        <h3>{!git.head ? "Ingen verifierad arbetskopia" : git.changes == null ? "Osparade ändringar okända"
          : git.changes === 0 ? "Inga osparade ändringar" : git.changes === 1 ? "1 osparad ändring" : `${git.changes} osparade ändringar`}</h3>
        {item.receipt && <Proof value={item.receipt} />}
        <More>
          <p>{git.source} · kontrollerat {when(git.checked)}</p>
          {git.head && <p><code>{git.branch} · {git.head.slice(0,8)}</code></p>}
          {git.head && <p>{git.changes} ändrade poster · {git.ahead == null ? "Upstream okänd" : `${git.ahead} före lokal upstream-referens`}</p>}
          <p>Serverversion · {item.release ?? "Okänd"}</p>
          {!!git.commits?.length && <details><summary>Senaste commits</summary>{git.commits.map(c => <p key={c}><code>{c}</code></p>)}</details>}
        </More>
      </article>
    </div>
    {item.flows.slice(0, NEWEST_FLOWS).map(flow => <Timeline key={flow.id} flow={flow} onOpen={onOpen} />)}
    {item.flows.length > NEWEST_FLOWS && <details className="work-older">
      <summary>Äldre uppdrag ({item.flows.length - NEWEST_FLOWS})</summary>
      {item.flows.slice(NEWEST_FLOWS).map(flow => <Timeline key={flow.id} flow={flow} onOpen={onOpen} />)}
    </details>}
    {item.research && <details className="work-flow">
      <summary>Hermes · sparad research · {when(item.research.at)}</summary>
      <h3>{item.research.question}</h3><p>{item.research.answer}</p>
      <p className="agent-meta">Uppgifterna och länkarna har inte verifierats av JARVIS.</p>
      {item.research.sources.map(url => <p key={url}>{url}</p>)}
    </details>}
  </>;
}

export default function ProjectWork({ onOpen }: { onOpen: (id: string) => void }) {
  const [options, setOptions] = useState<{id: string; namn: string}[]>();
  const [id, setId] = useState("");
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void api("/projects", {signal: controller.signal}).then(r => r.json()).then(data => {
      if (!Array.isArray(data.projekt)) throw new Error();
      setOptions(data.projekt);
      setId(current => current || (data.projekt[0]?.id ?? ""));
      setError(false);
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, []);
  return <section className="work" aria-label="Projektarbete">
    {error ? <p className="agent-stale">Projektlistan kunde inte läsas.</p> : !options ? <p className="agent-empty">Hämtar …</p> : !options.length ?
      <p className="agent-empty">Inga registrerade projekt.</p> : <>
      <div className="project-picker" data-sideways role="group" aria-label="Välj projekt">
        {options.map(p => <button key={p.id} type="button" aria-pressed={p.id === id} onClick={() => setId(p.id)}>{p.namn}</button>)}
      </div>
      {id && <Workspace key={id} id={id} onOpen={onOpen} />}
    </>}
  </section>;
}
