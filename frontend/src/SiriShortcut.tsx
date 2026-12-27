import { useState } from "react";
import More from "./More";

// Guide for the Siri shortcut "Jarvis". Apple does not let a web page create a shortcut,
// so the steps are shown with the exact address to paste.
export default function SiriShortcut() {
  const address = new URL("/?start=voice", location.origin).href;
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(address);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <>
      <p>Säg ”Hej Siri, Jarvis” för att öppna röstläget direkt.</p>
      <div className="memory-tools">
        <input aria-label="Adress för Siri-genvägen" readOnly value={address}
          onFocus={(event) => event.target.select()} />
        <button className="setting-option" onClick={() => void copy()}>{copied ? "Kopierad" : "Kopiera"}</button>
      </div>
      <More>
      <ol className="siri-steps">
        <li>Öppna appen Genvägar och tryck på +.</li>
        <li>Lägg till åtgärden Öppna webbadresser och klistra in adressen.</li>
        <li>Döp genvägen till Jarvis och spara.</li>
      </ol>
      <p>iOS öppnar adressen i Safari och kan be dig låsa upp telefonen. Tailscale behöver vara anslutet.</p>
      </More>
    </>
  );
}
