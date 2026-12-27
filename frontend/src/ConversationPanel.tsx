import { useLayoutEffect, useRef } from "react";
import { withoutCode } from "./plainTalk";

// Messages come from the real session only; nothing is invented here. JARVIS is voice-controlled,
// so there is no text field: the log shows what was said.
export type Note = {
  id: number;
  role: "user" | "assistant";
  text: string;
  incomplete?: boolean;  // The answer was cut off. Never set while JARVIS is still speaking.
};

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
          notes.map((note) => (
            <article className={`note ${note.role}`} key={note.id}>
              <span>{note.role === "user" ? "Du" : "JARVIS"}</span>
              <p>{(note.role === "assistant" ? withoutCode(note.text) : note.text) || "…"}</p>
              {note.incomplete && note.role === "assistant" && (
                <small className="partial-label">Ofullständigt svar</small>
              )}
            </article>
          ))
        )}
      </div>
    </section>
  );
}
