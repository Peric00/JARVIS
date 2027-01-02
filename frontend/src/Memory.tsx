import { FormEvent, useRef, useState } from "react";
import { afterPaint, closeSheet } from "./afterPaint";
import { api, jsonBody } from "./assistantApi";
import Icon from "./Icon";
import More from "./More";

const outcomes: Record<string, string> = {
  sparad: "sparat", uppdaterad: "uppdaterat", redan_känt: "redan känt",
  av: "avstängt", tillfälligt: "tillfällig uppgift", glömt_tidigare: "tidigare glömt",
  behöver_bekräftas: "motstridiga uppgifter", lagringsfel: "lagringsfel",
  nekat_känsligt: "stoppat av integritetsskyddet",
};

// Why something was not saved. The server keeps the kind of change and the reason, never the words.
const actions: Record<string, string> = {
  minne_spara: "Spara", minne_lar: "Lära automatiskt", minne_ratta: "Rätta", minne_glom: "Glömma",
};
const reasons: Record<string, string> = {
  ingen_begäran: "JARVIS hörde ingen begäran om att spara",
  för_sent: "förslaget kom för långt efter det du sa",
  för_många: "fler än tre ändringar på en gång",
  andra_ord: "texten byggde inte på dina egna ord",
  inte_visat: "minnet hade inte visats i samtalet",
  ändrad_betydelse: "texten sa motsatsen till dig",
  källa: "underlaget kom från webben eller ett verktyg",
  känsligt: "känslig uppgift", nekat_känsligt: "känslig uppgift",
  citat: "det lät som ett citat", fråga: "det var en fråga",
  ogiltiga_parametrar: "texten gick inte att spara",
  tillfälligt: "tillfällig uppgift", glömt_tidigare: "du har bett JARVIS glömma det",
  behöver_bekräftas: "motsäger ett sparat minne", lagringsfel: "lagringsfel", finns_inte: "minnet fanns inte",
};

type Attempt = { at: string; action: string; reason: string; count: number };
type Entry = {
  id: number;
  text: string;
  category: string;
  voice: number;
  source: string;
  updated_at: string;
};

// Display order and Swedish headings for the memory categories stored by the server.
const GROUPS: { key: string; title: string }[] = [
  { key: "preferens", title: "Preferenser" },
  { key: "projekt", title: "Projekt" },
  { key: "beslut", title: "Beslut" },
  { key: "person", title: "Personer" },
  { key: "vana", title: "Vanor" },
  { key: "plan", title: "Planer" },
  { key: "fakta", title: "Fakta" },
  { key: "övrigt", title: "Övrigt" },
];

// An overview of what JARVIS remembers. Entries are fetched only while the dialog is open and
// nothing is cached in the browser. Forgetting deletes the entry on the server for real.
export default function Memory() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [entries, setEntries] = useState<Entry[]>();
  const [auto, setAuto] = useState<boolean>();
  const [outcome, setOutcome] = useState("");
  const [attempts, setAttempts] = useState<Attempt[]>([]);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<number>();
  const [editText, setEditText] = useState("");
  const [confirmForget, setConfirmForget] = useState<number>();
  const [message, setMessage] = useState("");

  async function load(search = query) {
    const response = await api("/memory?q=" + encodeURIComponent(search));
    setEntries(await response.json());
  }

  async function loadSettings() {
    const response = await api("/memory/settings");
    const {auto, last, attempts} = await response.json();
    setAuto(auto === true);
    setAttempts(Array.isArray(attempts) ? attempts : []);
    setOutcome(last ? (outcomes[last.status] ?? "ej sparat") + " · " +
      new Date(last.at).toLocaleString("sv-SE", {dateStyle:"short", timeStyle:"short"}) : "");
  }

  async function run(action: () => Promise<unknown>, done: string) {
    setMessage("");
    try {
      await action();
      await load();
      setMessage(done);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Minnet kunde inte uppdateras.");
    }
  }

  // The row goes away by itself after an hour; here the user closes it now.
  async function closeAttempts() {
    setAttempts([]);
    await api("/memory/attempts", { method: "DELETE" }).catch(() => setMessage("Raden kunde inte stängas på servern."));
  }

  function search(event: FormEvent) {
    event.preventDefault();
    void load().catch(() => setMessage("Minnet kunde inte hämtas."));
  }

  function save(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text) return;
    void run(async () => {
      await api("/memory", jsonBody({ text }));
      setDraft("");
    }, "Sparat.");
  }

  async function changeAuto(enabled: boolean) {
    setMessage("");
    const previous = auto;
    setAuto(enabled); // Show the choice at once; the server's answer confirms it.
    try {
      const response = await api("/memory/settings", { ...jsonBody({ auto: enabled }), method: "PUT" });
      setAuto((await response.json()).auto === true);
    } catch {
      setAuto(previous);
      setMessage("Inställningen kunde inte ändras.");
    }
  }

  const change = (id: number, body: object) =>
    api("/memory/" + id, { ...jsonBody(body), method: "PUT" });

  const groups = GROUPS
    .map((group) => ({ ...group, items: (entries ?? []).filter((entry) => (entry.category || "övrigt") === group.key) }))
    .filter((group) => group.items.length);

  return (
    <>
      <button
        className="icon-button nav-item"
        data-nav="memory"
        aria-label="Minne"
        title="Minne"
        onClick={() => afterPaint(() => {
          if (!dialog.current?.open) dialog.current?.showModal();
          setMessage("");
          setEditing(undefined);
          setConfirmForget(undefined);
          setEntries(undefined);
          setAttempts([]);
          setQuery("");
          setOutcome("");
          void Promise.all([load(""), loadSettings()]).catch(() => setMessage("Minnet kunde inte hämtas."));
        })}
      >
        <Icon name="spark" />
        <span className="nav-label" aria-hidden="true">Minne</span>
      </button>
      <dialog className="settings-dialog notification-dialog memory-dialog" data-nav="memory" ref={dialog} aria-label="Minne">
        <div className="notification-heading">
          <h2>Minne</h2>
          <button className="icon-button" aria-label="Stäng minnet" onClick={() => closeSheet(dialog.current)}>
            <Icon name="close" />
          </button>
        </div>
        <section className="settings-group" aria-label="Automatiskt minne">
          <label className="toggle-label">
            Lär automatiskt av samtal
            <input
              type="checkbox"
              checked={auto ?? false}
              disabled={auto === undefined}
              onChange={(event) => void changeAuto(event.target.checked)}
            />
          </label>
          <p className="memory-intro">
            {auto === false
              ? "JARVIS sparar bara det du uttryckligen ber om."
              : auto ? "JARVIS sparar tydliga saker du berättar om dig." : "Inställningen är inte hämtad."}
          </p>
          {(auto || outcome) && <More>
            {auto && <p>Det gäller preferenser, vanor, beslut, projekt och personer. Granska gärna det som sparats.</p>}
            {outcome && <p>Senaste automatiska försök · {outcome}</p>}
          </More>}
        </section>
        {!!attempts.length && <div className="memory-attempts">
          <details>
            <summary><Icon name="info" size={17} /><span>Inte sparat · {reasons[attempts[0].reason] ?? "okänd orsak"}</span></summary>
            <ul>
              {attempts.map((item) => <li key={item.at + item.action + item.reason}>
                <span>{actions[item.action] ?? "Ändring"}: {reasons[item.reason] ?? "okänd orsak"}{item.count > 1 && ` (${item.count} försök)`}</span>
                <time className="memory-meta">{new Date(item.at).toLocaleString("sv-SE", {dateStyle:"short", timeStyle:"short"})}</time>
              </li>)}
            </ul>
            <p className="memory-meta">Vad som sades sparas aldrig här.</p>
          </details>
          <button type="button" className="icon-button" aria-label="Stäng raden Inte sparat" onClick={() => void closeAttempts()}>
            <Icon name="close" size={17} />
          </button>
        </div>}
        <form className="memory-tools search-field" onSubmit={search}>
          <Icon name="search" size={18} />
          <input aria-label="Sök i minnet" placeholder="Sök i minnet" value={query} maxLength={200}
            onChange={(event) => setQuery(event.target.value)} />
        </form>
        {message && <p role="status" className="dialog-note">{message}</p>}
        {groups.length ? groups.map((group) => (
          <section className="memory-group" key={group.key} aria-label={group.title}>
            <h3>{group.title}</h3>
            <ul>
              {group.items.map((entry) => (
                <li key={entry.id} className="memory-entry">
                  {editing === entry.id ? (
                    <form
                      className="memory-edit"
                      onSubmit={(event) => {
                        event.preventDefault();
                        void run(async () => {
                          await change(entry.id, { text: editText });
                          setEditing(undefined);
                        }, "Ändrat.");
                      }}
                    >
                      <input aria-label="Ändra minnet" value={editText} maxLength={500}
                        onChange={(event) => setEditText(event.target.value)} />
                      <button className="setting-option" type="submit">Spara ändring</button>
                      <button className="setting-option" type="button" onClick={() => setEditing(undefined)}>
                        Avbryt
                      </button>
                    </form>
                  ) : (
                    <details className="memory-item">
                      <summary>
                        <span>{entry.text}</span>
                        {!entry.voice && <span className="memory-badge">används inte i samtal</span>}
                        <Icon name="chevron" size={15} />
                      </summary>
                      <span className="memory-meta">
                        {entry.source === "automatiskt" ? "Lärt automatiskt" : "Sparat på din begäran"}
                        {" · "}{entry.updated_at.slice(0, 10)}
                      </span>
                      <div className="memory-actions">
                        <button className="text-control" onClick={() => {
                          setEditing(entry.id);
                          setEditText(entry.text);
                          setConfirmForget(undefined);
                        }}>Ändra</button>
                        <button className="text-control" onClick={() =>
                          void run(() => change(entry.id, { voice: !entry.voice }), "Uppdaterat.")}>
                          {entry.voice ? "Använd inte i samtal" : "Använd i samtal"}
                        </button>
                        {confirmForget === entry.id ? (
                          <button className="text-control danger" onClick={() => {
                            setConfirmForget(undefined);
                            void run(() => api("/memory/" + entry.id, { method: "DELETE" }), "Raderat för gott.");
                          }}>Bekräfta radering</button>
                        ) : (
                          <button className="text-control" onClick={() => setConfirmForget(entry.id)}>Radera</button>
                        )}
                      </div>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )) : entries && <div className="empty-state">
          <Icon name="spark" size={30} /><strong>{query ? "Inga minnen matchar sökningen." : "JARVIS minns inget om dig ännu."}</strong>
        </div>}
        <form className="memory-tools memory-new" onSubmit={save}>
          <input aria-label="Nytt minne" placeholder="Något att minnas" value={draft}
            maxLength={500} onChange={(event) => setDraft(event.target.value)} />
          <button className="setting-option" type="submit">Spara</button>
        </form>
      </dialog>
    </>
  );
}
