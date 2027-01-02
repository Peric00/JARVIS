import { useEffect, useRef, useState, type ReactNode } from "react";
import { afterPaint, closeSheet } from "./afterPaint";
import { api } from "./assistantApi";
import Icon from "./Icon";
import More from "./More";
import PushSettings from "./PushSettings";
import Sources from "./Sources";
import { splitSources, withoutCode } from "./plainTalk";
import { presentNotice, readNotice, showPreview } from "./resultView";

type Notice = {
  id: string;
  state: string;
  source: string;
  project: string;
  task: string;
  created_at: string;
  read_at: string | null;
  preview?: string | null;
  result?: string | Record<string, unknown> | null;
  presentation?: Presentation | null;
};

// The verified result behind an agent notice (see jarvis/agent_results.py).
type Presentation = {
  projekt: string;
  projektnamn: string;
  sammanfattning: string;
  tester: string | null;
  testkörningar: string[];
  testkälla: string;
  commit: string | null;
  commits: string[];
  ändrade_filer: string[];
  antal_ändrade_filer: number;
  mapp: string;
  förhandsvisning: string | null;
  förhandsvisning_saknas: string | null;
};

// The notice this page was opened for (push, Windows notification), read once when loaded.
const launchNotice = new URLSearchParams(location.search).get("notice");

const testWords: Record<string, string> = { passed: "godkända", failed: "misslyckade", not_run: "inte körda" };

function ResultDetail({ result, onShow }: { result: Presentation; onShow: () => void }) {
  return (
    <div className="result-detail">
      {result.sammanfattning && <p>{result.sammanfattning}</p>}
      {result.tester && (
        <span className="result-chip" data-tests={result.tester}>
          <Icon name={result.tester === "passed" ? "check" : "alert"} size={15} />Tester {testWords[result.tester] ?? result.tester}
        </span>
      )}
      {result.förhandsvisning ? (
        <button className="primary-button" onClick={() => {
          showPreview({ url: result.förhandsvisning!, project: result.projekt, name: result.projektnamn });
          onShow();
        }}>Visa förhandsvisning</button>
      ) : null}
      <More>
        {result.tester && <p>{result.testkälla}</p>}
        {result.commit && <p>Commit <code>{result.commit.slice(0, 7)}</code> är bekräftad i Git.</p>}
        {!result.förhandsvisning && result.förhandsvisning_saknas && !result.förhandsvisning_saknas.includes("inga gränssnittsfiler") && (
          <p>Ingen förhandsvisning: {result.förhandsvisning_saknas}</p>
        )}
        {result.ändrade_filer.length > 0 && <>
          <p>{result.antal_ändrade_filer} ändrade filer och {result.commits.length} commits</p>
          <ul className="result-files">
            {result.ändrade_filer.map((name) => <li key={name}><code>{name}</code></li>)}
          </ul>
          <ul className="result-files">
            {result.commits.map((line) => <li key={line}><code>{line}</code></li>)}
          </ul>
          <p>Projektmapp på servern: <code>{result.mapp}</code>. Öppna den på datorn med Open-JarvisProject.ps1.</p>
        </>}
      </More>
    </div>
  );
}

const labels: Record<string, string> = {
  prepared: "Startgodkännande begärdes",
  completed: "Uppdraget är klart",
  failed: "Uppdraget misslyckades",
  interrupted: "Uppdraget avbröts",
  cancelled: "Uppdraget avbröts",
  unknown: "Utfallet är okänt",
  closed: "Uppdraget stängdes efter kontroll",
  approval: "Hermes behöver ditt godkännande",
  completed_with_findings: "Klart med anmärkningar",
  attention: "Kräver din kontroll",
  stopped: "Stoppat på din begäran",
  due: "Påminnelse",
  missed: "Missad påminnelse",
  upcoming: "Deadline inom ett dygn",
  blocked: "Följ upp arbetsflödet",
  brief: "Dagens översikt",
  offline: "Telemetri saknas",
  online: "Telemetri är tillbaka",
  ps5_night: "PS5 är fortfarande på",
};

const sources: Record<string, string> = {
  agent: "Agentflöde",
  codex: "Codex",
  hermes: "Hermes",
  kalender: "Kalender",
  planering: "Planering",
  nexus: "NEXUS",
  dagsbrief: "Dagsbrief",
  sökning: "Svar på din fråga",
};

// What a notice means for you, as a colour and a symbol. The words always say the same thing.
const tones: Record<string, "good" | "bad" | "you" | "info"> = {
  completed: "good", online: "good", failed: "bad", brief: "info", closed: "info", stopped: "info", cancelled: "info",
};
const marks: Record<string, "calendar" | "home" | "sun" | "agents" | "codex" | "hermes" | "search" | "bell"> = {
  kalender: "calendar", planering: "calendar", nexus: "home", dagsbrief: "sun", agent: "agents", codex: "codex", hermes: "hermes", sökning: "search",
};

function NoticeMark({ notice }: { notice: Notice }) {
  return <span className="notice-mark" aria-hidden="true"><Icon name={marks[notice.source] ?? "bell"} size={19} /></span>;
}

// Short Swedish times: "nyss", "för 5 min sedan", "i dag 14.05", "i går 09.30" or a date.
export function noticeTime(created: string, now = new Date()) {
  const moment = new Date(created);
  if (Number.isNaN(moment.getTime())) return "";
  const minutes = Math.round((now.getTime() - moment.getTime()) / 60000);
  if (minutes < 1) return "nyss";
  if (minutes < 60) return `för ${minutes} min sedan`;
  const clock = moment.toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" }).replace(":", ".");
  const day = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((day(now) - day(moment)) / 86400000);
  if (days === 0) return `i dag ${clock}`;
  if (days === 1) return `i går ${clock}`;
  return moment.toLocaleDateString("sv-SE", { day: "numeric", month: "short" }) + " " + clock;
}

// An agent's own words can hold code, diffs or logs. Everything else is written by JARVIS and shown as it is.
const fromAgent = (source: string) => source === "agent" || source === "codex" || source === "hermes";
const readable = (source: string, text: string) =>
  source === "sökning" ? splitSources(text).text : fromAgent(source) ? withoutCode(text) : text;

// A saved result is shown as readable lines, never as raw JSON.
function resultLines({ source, result }: Notice) {
  if (!result) return [];
  if (typeof result === "string") return readable(source, result).split("\n").filter((line) => line.trim());
  const names: Record<string, string> = {
    summary: "Sammanfattning", outcome: "Utfall", tests_status: "Tester", tests: "Testkörningar",
    git_commit: "Commit (bekräftad i Git)", tests_source: "Källa för testresultat",
  };
  return Object.entries(result)
    .filter(([key, value]) => key in names && value !== null && value !== "")
    .map(([key, value]) => `${names[key]}: ${Array.isArray(value) ? value.join(", ") : readable(source, String(value))}`);
}

function siteName(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "källan";
  }
}

// A discreet source link: the site's name instead of the long address. It opens the original article.
function SourceLink({ url }: { url: string }) {
  return (
    <a className="source-link" href={url} target="_blank" rel="noopener noreferrer" title={url}>
      {siteName(url)} ↗
    </a>
  );
}

function withLinks(line: string) {
  return line.split(/(https:\/\/[^\s]+)/g).map((part, index) =>
    index % 2 === 1 ? <SourceLink key={index} url={part} /> : part);
}

type BriefNews = { number: string; feed: string; title: string; summary: string[]; source?: string; note?: string };
const NEWS_LINE = /^(\d+)\. \S+ nyheten \(([^)]+)\): (.+)$/;

// The morning brief (jarvis/assistant.py and jarvis/tech_news.py) as readable sections and news cards.
function BriefDetail({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: string[] = [];
  let news: BriefNews | undefined;
  const flushList = () => {
    if (list.length) blocks.push(<ul className="brief-list" key={`list-${blocks.length}`}>{list.map((item) => <li key={item}>{item}</li>)}</ul>);
    list = [];
  };
  const flushNews = () => {
    if (!news) return;
    const item = news;
    blocks.push(
      <article className="brief-news" key={`news-${item.number}`}>
        <span className="notice-source">{item.number} · {item.feed}</span>
        <h4>{item.title}</h4>
        {item.summary.map((line) => <p key={line}>{line}</p>)}
        {item.note && <p className="brief-note">{item.note}</p>}
        {item.source && <SourceLink url={item.source} />}
      </article>,
    );
    news = undefined;
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const heading = /^(Kalender idag|Påminnelser idag|Deadlines idag):$/.exec(line);
    const numbered = NEWS_LINE.exec(line);
    if (line.startsWith("• ")) {
      list.push(line.slice(2));
    } else if (heading) {
      flushList();
      flushNews();
      blocks.push(<h4 className="brief-heading" key={`h-${blocks.length}`}>{heading[1]}</h4>);
    } else if (line.startsWith("Nyheter från TLDR")) {
      flushList();
      flushNews();
      const edition = /\((.+?)\)/.exec(line)?.[1];
      blocks.push(<h4 className="brief-heading" key="news-heading">Nyheter från TLDR</h4>);
      if (edition) blocks.push(<p className="brief-edition" key="edition">{edition[0].toUpperCase() + edition.slice(1)}.</p>);
    } else if (numbered) {
      flushList();
      flushNews();
      news = { number: numbered[1], feed: numbered[2], title: numbered[3], summary: [] };
    } else if (news && line.startsWith("TLDR: ")) {
      news.summary.push(line.slice(6));
    } else if (news && line.startsWith("Sammanfattning: ")) {
      news.summary.push(line.slice(16));
    } else if (news && line.startsWith("Källa: ")) {
      news.source = line.slice(7);
    } else if (news && line.startsWith("Spaning: ")) {
      news.note = line.slice(9);
    } else {
      flushList();
      flushNews();
      blocks.push(<p key={`p-${blocks.length}`}>{withLinks(line)}</p>);
    }
  }
  flushList();
  flushNews();
  return <div className="brief-detail">{blocks}</div>;
}

export default function Notifications() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [reminderRetry, setReminderRetry] = useState(false);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [selected, setSelected] = useState<Notice>();
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const request = useRef<AbortController | null>(null);

  async function refresh(signal?: AbortSignal) {
    const response = await api("/notifications", { signal });
    const current: Notice[] = await response.json();
    setReminderRetry(response.headers.get("X-Jarvis-Reminders") === "retry");
    setNotices(current);
    setLoaded(true);
    void clearDelivered(current);
  }

  // A push that was read on another device (or here) no longer needs to stay on the lock screen.
  async function clearDelivered(current: Notice[]) {
    if (!("serviceWorker" in navigator)) return;
    const unread = new Set(current.filter((notice) => !notice.read_at).map((notice) => notice.id));
    try {
      const registration = await navigator.serviceWorker.getRegistration();
      for (const shown of await registration?.getNotifications() ?? []) {
        const id = shown.data?.id;
        if (typeof id === "string" && id && !unread.has(id)) shown.close();
      }
    } catch {
      // Notifications are optional; the list itself is already up to date.
    }
  }

  async function openNotice(id: string, fromNotification = false) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setError("");
    try {
      const path = "/notifications/" + encodeURIComponent(id);
      const response = await api(path, { signal: controller.signal });
      const detail: Notice = await response.json();
      controller.signal.throwIfAborted();
      setSelected(detail);
      // An agent result shows its real preview (if one was built). Every opened notice, for example
      // the morning brief or a reminder, lets JARVIS read or tell it and then keep talking.
      const result = detail.presentation;
      if (result?.förhandsvisning && detail.state !== "prepared") {
        showPreview({ url: result.förhandsvisning, project: result.projekt, name: result.projektnamn });
        if (!fromNotification) dialog.current?.close(); // Look at the result beside the orb.
      }
      if (detail.state !== "prepared") presentNotice(detail.id);
      await api(path + "/read", { method: "POST", signal: controller.signal });
      await refresh(controller.signal);
    } catch {
      if (!controller.signal.aborted) setError("Notisen kunde inte hämtas eller markeras som läst.");
    }
  }

  async function readAll() {
    setError("");
    try {
      await api("/notifications/read-all", { method: "POST" });
      await refresh();
    } catch {
      setError("Notiserna kunde inte markeras som lästa.");
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const check = () => {
      if (!document.hidden) void refresh(controller.signal).catch(() => {});
    };
    check();
    const timer = window.setInterval(check, 30000);
    window.addEventListener("online", check);
    // A notice opened from a push or a Windows notification: stay on the orb, let JARVIS read it
    // (and open a real preview for visual agent results). The list stays one tap away.
    const id = launchNotice;
    if (id && /^[a-f0-9]{32}$/.test(id)) {
      void openNotice(id, true);
      const url = new URL(location.href);
      url.searchParams.delete("notice");
      history.replaceState(null, "", url);  // A reload must not present it again.
    }
    // The service worker hands over a tapped push to this open page, without reloading it.
    const fromPush = (event: MessageEvent) => {
      const data = event.data as { type?: string; id?: unknown };
      if (data?.type === "jarvis-notice" && typeof data.id === "string" && /^[a-f0-9]{32}$/.test(data.id))
        void openNotice(data.id, true);
    };
    navigator.serviceWorker?.addEventListener("message", fromPush);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", check);
      navigator.serviceWorker?.removeEventListener("message", fromPush);
      controller.abort();
      request.current?.abort();
    };
  }, []);

  const unread = notices.filter((notice) => !notice.read_at);
  const earlier = notices.filter((notice) => notice.read_at);
  const title = (notice: Notice) => labels[notice.state] ?? notice.state;
  const source = (notice: Notice) => sources[notice.source] ?? "JARVIS";

  const list = (items: Notice[], heading: string) => items.length > 0 && (
    <section className="notice-group" aria-label={heading}>
      <h3>{heading}</h3>
      <ul>
        {items.map((notice) => (
          <li key={notice.id}>
            <button className={notice.read_at ? "notice-card" : "notice-card unread"} data-tone={tones[notice.state] ?? "you"}
              onClick={() => void openNotice(notice.id)}>
              <NoticeMark notice={notice} />
              <span className="notice-text">
                <strong>{title(notice)}</strong>
                {notice.preview && <span className="notice-preview clamp two">{readable(notice.source, notice.preview)}</span>}
                <span className="notice-source">
                  {notice.project || source(notice)} · <time dateTime={notice.created_at}>{noticeTime(notice.created_at)}</time>
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );

  return (
    <>
      <button
        className="icon-button nav-item notice-button"
        data-nav="notices"
        aria-label={unread.length ? `Notiser, ${unread.length} olästa` : "Notiser"}
        onClick={() => afterPaint(() => {
          if (!dialog.current?.open) dialog.current?.showModal();
          setSelected(undefined);
          setError("");
          void refresh().catch(() => setError("Notiser kunde inte hämtas."));
        })}
      >
        <Icon name="bell" />
        <span className="nav-label" aria-hidden="true">Notiser</span>
        {unread.length > 0 && <span className="notice-dot" aria-hidden="true" />}
      </button>
      <dialog className="settings-dialog notification-dialog notices-dialog" data-nav="notices" ref={dialog} aria-label="Notiser">
        <div className="notification-heading">
          <h2>Notiser</h2>
          <button className="icon-button" aria-label="Stäng notiser" onClick={() => closeSheet(dialog.current)}>
            <Icon name="close" />
          </button>
        </div>
        {error && <p role="alert" className="dialog-alert"><Icon name="alert" size={18} /><span>{error}</span></p>}
        {reminderRetry && <p role="alert" className="dialog-alert"><Icon name="alert" size={18} /><span>Senaste påminnelsekontrollen misslyckades. Se i kalendern om något är brådskande.</span></p>}
        {selected ? (
          <section className="notice-detail" aria-label="Notis" data-tone={tones[selected.state] ?? "you"}>
            <button className="text-control notice-back" onClick={() => setSelected(undefined)}><Icon name="chevron" size={14} />Alla notiser</button>
            <div className="notice-head">
              <NoticeMark notice={selected} />
              <div>
                <h3>{title(selected)}</h3>
                <span className="notice-source">
                  {source(selected)}{selected.project ? " · " + selected.project : ""} · <time dateTime={selected.created_at}>{noticeTime(selected.created_at)}</time>
                </span>
              </div>
            </div>
            {selected.state !== "prepared" && (
              <button type="button" className="quiet-button notice-read-aloud" onClick={() => {
                readNotice(selected.id);
                dialog.current?.close();
              }}>
                <Icon name="speaker" /> Läs upp
              </button>
            )}
            {selected.presentation
              ? <ResultDetail result={selected.presentation} onShow={() => dialog.current?.close()} />
              : selected.source === "dagsbrief" && typeof selected.result === "string"
                ? <BriefDetail text={selected.result} />
                : resultLines(selected).map((line, index) => <p key={index}>{withLinks(line)}</p>)}
              {selected.source === "sökning" && typeof selected.result === "string" && (
                <Sources items={splitSources(selected.result).sources} />
              )}
          </section>
        ) : (
          <>
            {unread.length > 0 && (
              <button className="text-control notice-read-all" onClick={() => void readAll()}>
                Markera alla som lästa
              </button>
            )}
            {list(unread, "Olästa")}
            {list(earlier, "Tidigare")}
            {loaded && !error && notices.length === 0 && <div className="empty-state">
              <Icon name="bell" size={30} /><strong>Inga notiser</strong><p>Påminnelser och resultat visas här.</p>
            </div>}
            <section className="notice-settings" aria-label="Notisinställningar">
              <h3>På den här enheten</h3>
              <PushSettings />
            </section>
          </>
        )}
      </dialog>
    </>
  );
}
