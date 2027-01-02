import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLevelStyle, type AudioLevel } from "./audioLevel";
import Icon from "./Icon";
import LiveText from "./LiveText";
import { searchLine, type Search, type Status } from "./status";

// The line under the orb: what JARVIS is doing, and one short line about it. Its room is always the same, so nothing
// around it moves. The light in the words has the orb's colour and changes together with it.
export default function StatusLine({ status, search, microphone, level, still, paused, left = false }: {
  status: Status;
  search: Search | null;
  microphone: boolean;
  level: AudioLevel;
  still: boolean;
  paused: boolean;
  left?: boolean;
}) {
  const line = useRef<HTMLDivElement>(null);
  const glow = useRef<HTMLSpanElement>(null);
  useLevelStyle(glow, level, paused || status.state !== "speaking");
  // The microphone stands right after the word. The word is measured before this line exists the first time, so the
  // width is kept and set again then. Without it the microphone lay on the word when a page opened in a call.
  const width = useRef(0);
  const placeMicrophone = () => line.current?.style.setProperty("--word", `${width.current}px`);
  useLayoutEffect(placeMicrophone, []);
  const [now, setNow] = useState(() => Date.now());
  // The last step stays as long as Letar is shown, so that the whole line leaves in one movement.
  const latest = useRef(search);
  if (search) latest.current = search;
  const searching = status.state === "searching" ? search ?? latest.current : null;
  useEffect(() => {
    if (!searching || paused) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [searching, paused]);
  // The light lies over the finished word. It goes out while the letters move and comes back in the new word.
  const [word, setWord] = useState(status.title);
  useEffect(() => {
    if (word === status.title) return;
    const timer = window.setTimeout(() => setWord(status.title), 540);
    return () => window.clearTimeout(timer);
  }, [status.title, word]);

  return (
    <div className="voice-status" ref={line} data-state={status.state} data-left={left} data-microphone={microphone}>
      <span className="visually-hidden" role="status">{status.title}</span>
      <span className="visually-hidden" data-detail aria-live="polite">{status.detail}</span>
      <div className="status-title" aria-hidden="true">
        <LiveText text={status.title} left={left} still={still}
          onWidth={(measured) => { width.current = measured; placeMicrophone(); }} />
        <span className="status-light" data-decoration data-lit={word === status.title}>
          <span className="status-glow" ref={glow}>{word}</span>
          <span className="status-beam"><span>{word}</span></span>
        </span>
      </div>
      {/* You can talk while JARVIS does something else. While it listens, the word itself says so. */}
      <span className="mic-badge" data-on={microphone} role="img" aria-label="Mikrofonen är på" aria-hidden={!microphone}>
        <Icon name="mic" size={13} />
      </span>
      <div className="status-detail" aria-hidden="true">
        <LiveText text={searchLine(status.detail, searching, now)} left={left} still={still} />
      </div>
    </div>
  );
}
