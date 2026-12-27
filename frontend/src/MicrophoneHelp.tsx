import { useEffect, useState } from "react";
import More from "./More";

type State = "granted" | "prompt" | "denied" | "unknown";

// iOS decides whether the microphone permission is kept; a web page cannot store it itself.
// Safari keeps "Allow" per website when it is set in the website settings. This section shows
// the current state where iOS reports it, and the exact steps.
export default function MicrophoneHelp() {
  const [state, setState] = useState<State>("unknown");

  useEffect(() => {
    let status: PermissionStatus | undefined;
    const update = () => setState((status?.state as State) ?? "unknown");
    void navigator.permissions?.query({ name: "microphone" as PermissionName })
      .then((result) => {
        status = result;
        update();
        result.addEventListener("change", update);
      })
      .catch(() => setState("unknown"));
    return () => status?.removeEventListener("change", update);
  }, []);

  const text: Record<State, string> = {
    granted: "Mikrofonen är tillåten för JARVIS.",
    prompt: "iOS frågar om mikrofonen när JARVIS startar.",
    denied: "Mikrofonen är nekad för JARVIS.",
    unknown: "iOS visar inte om mikrofonen är sparad.",
  };
  return (
    <>
      <p>{text[state]}</p>
      <More open={state === "denied"}>
      {state !== "granted" && (
        <ol className="siri-steps">
          <li>Öppna JARVIS i Safari och tryck på aA i adressfältet.</li>
          <li>Välj Webbplatsinställningar › Mikrofon › Tillåt.</li>
          <li>Eller: Inställningar › Appar › Safari › Mikrofon › Tillåt.</li>
        </ol>
      )}
      <p>Hemskärmsappen kan ändå fråga vid start, beroende på iOS-version. Inom en öppen session frågar
        iOS inte igen.</p>
      </More>
    </>
  );
}
