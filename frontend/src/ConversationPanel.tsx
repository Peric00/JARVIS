import { memo, useLayoutEffect, useRef } from "react";
import Sources from "./Sources";
import { splitSources, withoutCode, type Source } from "./plainTalk";

// Messages come from the real session only; nothing is invented here. JARVIS is voice-controlled,
// so there is no text field: the log shows what was said.
export type Note = {
  id: number;
  role: "user" | "assistant";
  text: string;
  sources?: Source[];  // Shown behind a button, never in the text.
  incomplete?: boolean;  // The answer was cut off. Never set while JARVIS is still speaking.
};

// A long call has many messages: only the one that changes is cleaned and drawn again.
const Message = memo(function Message({ note }: { note: Note }) {
  const { text, sources } = note.role === "assistant" ? splitSources(withoutCode(note.text)) : { text: note.text, sources: [] };
  const known = new Map([...(note.sources ?? []), ...sources].map((source) => [source.url, source]));
  return (
    <article className={`note ${note.role}`}>
      <span>{note.role === "user" ? "Du" : "JARVIS"}</span>
      <p>{text || (known.size ? "Här är källorna." : "…")}</p>
      <Sources items={[...known.values()]} />
      {note.incomplete && note.role === "assistant" && (
        <small className="partial-label">Ofullständigt svar</small>
      )}
    </article>
  );
});

export default function ConversationPanel({ notes }: { notes: Note[] }) {
  const log = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const last = notes[notes.length - 1];

  // Keep the newest words in view while they arrive, unless the user has scrolled up to read.
  useLayoutEffect(() => {
    if (log.current && following.current) log.current.scrollTop = log.current.scrollHeight;
  }, [notes.length, last?.text]);
  // A question or the offline note can take room from the log: the last words still stay in view.
  useLayoutEffect(() => {
    if (!log.current) return;
    const watcher = new ResizeObserver(() => {
      if (log.current && following.current) log.current.scrollTop = log.current.scrollHeight;
    });
    watcher.observe(log.current);
    return () => watcher.disconnect();
  }, []);

  return (
    <section className="conversation" aria-label="Samtal">
      <div
        ref={log}
        onScroll={(event) => {
          const box = event.currentTarget;
          following.current = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
        }}
        className="conversation-content" role="log" aria-label="Konversation med JARVIS" aria-live="polite">
        {notes.length === 0 ? (
          <p className="empty-conversation">Samtalet visas här.</p>
        ) : (
          notes.map((note) => <Message note={note} key={note.id} />)
        )}
      </div>
    </section>
  );
}
