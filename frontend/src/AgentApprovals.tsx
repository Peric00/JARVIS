import { useCallback, useEffect, useRef, useState } from "react";
import { api, jsonBody } from "./assistantApi";
import Fold from "./Fold";
import Icon from "./Icon";
import More from "./More";
import type { AgentId } from "./agents";

export type Pending = {
  agent?: AgentId;
  projekt: string;
  projektnamn: string;
  flöde: string;
  planversion: number;
  mapp: string;
  befintligt_projekt: boolean;
  steg: string[];
  beskrivning: string;
  rundor: number;
  skäl: string;
  instruktion?: string;
  research?: { question: string; summary: string };
  testprofil?: boolean;
  särskilt?: string[];
};
type Note = { agent: AgentId; text: string; done: boolean };

const ARMING_MS = 700;
const NOTE_MS = 3500;
const LONG_REQUEST = 90;

// The agent that does the first step, and whose card holds the question.
export const agentOf = (item: Pending): AgentId =>
  item.agent ?? (item.steg[0]?.startsWith("Claude") ? "claude" : item.steg[0]?.startsWith("Hermes") ? "hermes" : "codex");

// Agent workflows that JARVIS has prepared (for example after "gör knapparna mindre") and that wait for your
// explicit approval. `waiting` changes when the server knows of more or fewer of them.
export function useApprovals(waiting: number, refreshAgents: () => Promise<void>) {
  const [pending, setPending] = useState<Pending[]>([]);
  const [sending, setSending] = useState<string>();
  const [note, setNote] = useState<Note>();
  const [unread, setUnread] = useState(false);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const body = await (await api("/workflows/pending", { signal })).json();
    const items: Pending[] = Array.isArray(body) ? body : [];
    setPending(items);
    setUnread(false);
    return items;
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const check = () => {
      if (!document.hidden) void refresh(controller.signal).catch(() => {
        if (!controller.signal.aborted) setUnread(true);
      });
    };
    check();
    const timer = window.setInterval(check, 10000);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [refresh, waiting]);

  useEffect(() => {
    if (!note?.done) return;
    const timer = window.setTimeout(() => setNote(undefined), NOTE_MS);
    return () => window.clearTimeout(timer);
  }, [note]);

  async function decide(item: Pending, action: "start" | "reject") {
    const agent = agentOf(item);
    setNote(undefined);
    setSending(item.flöde);  // One answer at a time: a second tap may not send the same approval again.
    try {
      const path = `/workflows/${encodeURIComponent(item.projekt)}/${item.flöde}/${action}`;
      const approval = item.särskilt?.length ? { confirm: true, special: true } : { confirm: true };
      await api(path, action === "start" ? jsonBody(approval) : { method: "POST" });
      const others = pending.filter((other) => other.projekt === item.projekt && other.flöde !== item.flöde);
      // The status first: the work is then in the card when the question leaves it. Reading it also makes the server
      // close other proposals for the same code, because that code changes now.
      await refreshAgents();
      const left = await refresh();
      const lost = others.filter((other) => !left.some((next) => next.flöde === other.flöde)).length;
      const text = action === "reject" ? "Flödet avvisades. Inget startades."
        : "Agentflödet startade. Du får en notis när det är klart."
          + (lost ? ` ${lost === 1 ? "Ett annat förslag" : `${lost} andra förslag`} i ${item.projektnamn} blev inaktuellt och finns i Historik.` : "");
      setNote({ agent, text, done: !lost });
    } catch (error) {
      setNote({ agent, text: error instanceof Error ? error.message : "Beslutet kunde inte sparas.", done: false });
    } finally {
      setSending(undefined);
    }
  }

  return { pending, sending, note, unread, decide };
}
export type Approvals = ReturnType<typeof useApprovals>;

// The question at the top of its agent's card, one at a time. When it is answered the same card goes on to the work.
export default function AgentApproval({ agent, approvals }: { agent: AgentId; approvals: Approvals }) {
  const items = approvals.pending.filter((item) => agentOf(item) === agent);
  const note = approvals.note?.agent === agent ? approvals.note.text : "";
  const [shown, setShown] = useState<string>();
  const place = useRef(0);
  // A new question never replaces the one that is being read. After an answer the next one takes its place.
  const found = items.findIndex((item) => item.flöde === shown);
  place.current = found >= 0 ? found : Math.min(place.current, Math.max(0, items.length - 1));
  const item = items[place.current];
  const current = item?.flöde;
  useEffect(() => { setShown(current); }, [current]);
  return (
    <Fold wide open={!!item || !!note}>
      <section className="approval" aria-label="Agentflöden som väntar på godkännande" data-special={!!item?.särskilt?.length}>
        <Fold open={!!note}><p aria-live="polite" className="approval-message">{note}</p></Fold>
        <Fold open={!!item}>{item && <Question key={item.flöde} item={item} sending={approvals.sending === item.flöde}
          count={items.length > 1 ? `${place.current + 1} av ${items.length}` : ""}
          onNext={() => setShown(items[(place.current + 1) % items.length].flöde)}
          onDecide={(action) => void approvals.decide(item, action)} />}</Fold>
      </section>
    </Fold>
  );
}

// The steps, plan version, review rounds and folder are always shown; the first instruction and its background are
// one tap away. Ordinary code work starts with one tap (decision 2026-12-24). Work that mentions deletion, push,
// publishing, production, firmware, payments or secrets says so, shows every detail at once and needs a second,
// separate approval; the server refuses it without one. The user's own explicit voice request for ordinary work
// starts directly and never waits here.
function Question({ item, count, sending, onNext, onDecide }: {
  item: Pending;
  count: string;
  sending: boolean;
  onNext: () => void;
  onDecide: (action: "start" | "reject") => void;
}) {
  const [confirming, setConfirming] = useState(false);
  // A question can appear under a finger that was on its way to another button, and the confirmation appears
  // where the first tap was. Neither takes a tap at once, so a stray or double tap approves nothing.
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    setArmed(false);
    const timer = window.setTimeout(() => setArmed(true), ARMING_MS);
    return () => window.clearTimeout(timer);
  }, [confirming]);
  const locked = !armed || sending;
  const special = !!item.särskilt?.length;
  const long = !special && item.beskrivning.length > LONG_REQUEST;
  return <div className="approval-question">
    <header className="approval-head">
      <span className="approval-project">{item.projektnamn}</span>
      {count && <button type="button" className="approval-next" disabled={sending} onClick={onNext}
        aria-label={`${count}, visa nästa förslag`}>{count}<Icon name="chevron" size={13} /></button>}
    </header>
    <h4 className={long ? "approval-request clamp" : "approval-request"}>{item.beskrivning || item.steg.join(", sedan ")}</h4>
    {special && (
      <p className="approval-risk" role="note">
        <Icon name="alert" size={18} />
        <span>Kräver ett separat godkännande: {item.särskilt!.join(", ")}.</span>
      </p>
    )}
    <div className="approval-actions">
      {confirming ? (
        <button type="button" className="danger-button" disabled={locked}
          onClick={() => { setConfirming(false); onDecide("start"); }}>Bekräfta start</button>
      ) : (
        <button type="button" className="primary-button" disabled={locked} aria-label="Godkänn och starta"
          onClick={() => special ? setConfirming(true) : onDecide("start")}>{sending ? "Startar …" : "Godkänn"}</button>
      )}
      <button type="button" className="quiet-button" disabled={locked} onClick={() => onDecide("reject")}>Avvisa</button>
    </div>
    {!special && item.beskrivning && <p className="approval-steps">{item.steg.join(", sedan ")}</p>}
    {!special && <p className="approval-scope">
      Plan {item.planversion} · högst {item.rundor} {item.rundor === 1 ? "granskning" : "granskningar"} · {item.befintligt_projekt ? "" : "ny mapp "}<code>{item.mapp}</code>
    </p>}
    <More open={special}>
      {long && <p>{item.beskrivning}</p>}
      <dl className="agent-facts">
        <dt>Steg</dt><dd><ol className="approval-list">{item.steg.map((step) => <li key={step}>{step}</li>)}</ol></dd>
        <dt>{item.befintligt_projekt ? "Befintligt projekt" : "Ny mapp"}</dt><dd><code>{item.mapp}</code></dd>
        <dt>Plan</dt><dd>Version {item.planversion}</dd>
        <dt>Granskning</dt><dd>Högst {item.rundor} {item.rundor === 1 ? "runda" : "rundor"}</dd>
      </dl>
      {item.testprofil === false && <p className="agent-meta">
        Projektet har ingen egen testprofil. JARVIS gör en grundkontroll av filer och syntax före commit.
      </p>}
      {item.research && <details>
        <summary>Hermes · ej verifierat underlag</summary>
        <p>{item.research.question}</p><p>{item.research.summary}</p>
      </details>}
      {item.instruktion && <details>
        <summary>Visa första instruktionen</summary>
        <pre>{item.instruktion}</pre>
      </details>}
    </More>
  </div>;
}
