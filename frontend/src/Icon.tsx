type IconName =
  | "bell"
  | "mic"
  | "arrow"
  | "expand"
  | "close"
  | "minus"
  | "settings"
  | "chat"
  | "shield"
  | "window"
  | "spark"
  | "pause"
  | "play"
  | "speaker"
  | "orb"
  | "agents"
  | "codex"
  | "claude"
  | "hermes"
  | "chevron"
  | "alert"
  | "calendar"
  | "home"
  | "sun"
  | "check"
  | "eye"
  | "link"
  | "info"
  | "search";

const paths: Record<IconName, string> = {
  bell: "M18 8a6 6 0 0 0-12 0v5l-2 3h16l-2-3V8ZM10 20h4",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3ZM5 11v1a7 7 0 0 0 14 0v-1M12 19v3M9 22h6",
  arrow: "M5 12h14M13 6l6 6-6 6",
  expand: "M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5",
  close: "m6 6 12 12M6 18 18 6",
  minus: "M5 12h14",
  settings:
    "M4 7h9M17 7h3M4 17h3M11 17h9M15 5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM9 15a2 2 0 1 1 0 4 2 2 0 0 1 0-4Z",
  chat: "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 4V6a2 2 0 0 1 2-2ZM8 9h8M8 13h5",
  shield: "m12 3 8 3v5c0 5-4 8-8 10-4-2-8-5-8-10V6l8-3Zm-4 9 3 3 5-6",
  window: "M3 5h18v14H3V5Zm0 4h18M7 5v4",
  spark: "m12 3 2.6 6.4L21 12l-6.4 2.6L12 21l-2.6-6.4L3 12l6.4-2.6L12 3Z",
  pause: "M8 5v14M16 5v14",
  play: "m8 4 12 8-12 8V4Z",
  orb: "M12 5.5a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13ZM2.8 14.6c1.6 2 6.2 1.3 10.7-1.4s7.6-6.3 6.9-8.6M9.6 9.4a2.8 2.8 0 0 1 2.4-1.2",
  // Three linked agents around JARVIS.
  agents: "M12 4.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM5.5 15.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM18.5 15.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM11 8.2 6.6 15.7M13 8.2l4.4 7.5M7.5 17.5h9",
  // Codex writes code: a terminal prompt.
  codex: "M5 5.5h14a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 17V7A1.5 1.5 0 0 1 5 5.5ZM7.5 10l2.5 2-2.5 2M12.5 14.5h4",
  // Claude Code reviews: a lens over a line of code.
  claude: "M10.5 4.5a6 6 0 1 1 0 12 6 6 0 0 1 0-12ZM15 15l4.5 4.5M8.5 8.8l-1.8 1.7 1.8 1.7M12.5 8.8l1.8 1.7-1.8 1.7",
  // Hermes researches and carries messages: a winged stroke.
  hermes: "M4 15c3.5.2 6.5-1 8-4M4 11.5c3-.3 5.4-1.6 6.6-3.8M5.5 8c2-.6 3.6-1.7 4.4-3.5M12 11c1.6 2.6 4.4 4.4 8 4.5M12 19.5V11",
  chevron: "M9.5 6.5 15 12l-5.5 5.5",
  alert: "M12 4 3 19.5h18L12 4ZM12 10v4.5M12 17v.2",
  calendar: "M4.5 6h15v14h-15V6ZM4.5 10.5h15M8.5 3.5V8M15.5 3.5V8",
  home: "m4 11 8-7 8 7v9h-5.5v-6h-5v6H4v-9Z",
  sun: "M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4",
  check: "m5 12.5 4.5 4.5L19 7.5",
  eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12ZM12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5Z",
  link: "M9.5 14.5l5-5M8 11l-2.5 2.5a3.5 3.5 0 0 0 5 5L13 16M16 13l2.5-2.5a3.5 3.5 0 0 0-5-5L11 8",
  info: "M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17ZM12 11v5M12 8v.2",
  search: "M10.5 4.5a6 6 0 1 1 0 12 6 6 0 0 1 0-12ZM15 15l5 5",
  speaker: "M4 9h4l5-4v14l-5-4H4V9Zm12.5-.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12",
};

export default function Icon({
  name,
  size = 20,
}: {
  name: IconName;
  size?: number;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
