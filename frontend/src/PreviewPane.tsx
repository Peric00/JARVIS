import { useEffect, useState } from "react";
import { api } from "./assistantApi";
import Icon from "./Icon";
import { closePreview, showPreview, type ResultView } from "./resultView";

// The agent's real, built result beside the orb. The page runs in a sandboxed frame on its own
// private origin: it cannot reach JARVIS, its data or its keys. When a newer preview of the same
// project is ready, a button shows it (nothing reloads by itself while you are looking).
export default function PreviewPane({ preview }: { preview: NonNullable<ResultView["preview"]> }) {
  const [newer, setNewer] = useState<string>();
  const [reload, setReload] = useState(0);

  useEffect(() => {
    setNewer(undefined);
    const controller = new AbortController();
    const check = () => {
      if (document.hidden) return;
      void api(`/projects/${encodeURIComponent(preview.project)}/preview`, { signal: controller.signal })
        .then((response) => response.json())
        .then((body) => {
          const url = body?.preview?.url;
          setNewer(typeof url === "string" && url !== preview.url ? url : undefined);
        })
        .catch(() => {});
    };
    const timer = window.setInterval(check, 15000);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [preview.url, preview.project]);

  return (
    <section className="preview-pane" aria-label={`Förhandsvisning av ${preview.name}`}>
      <div className="preview-heading">
        <span>Förhandsvisning · {preview.name}</span>
        <div>
          {newer && (
            <button className="text-control" onClick={() => showPreview({ ...preview, url: newer })}>
              Ny version klar · Visa
            </button>
          )}
          <button className="icon-button" aria-label="Ladda om förhandsvisningen" onClick={() => setReload(reload + 1)}>
            <Icon name="arrow" />
          </button>
          <button className="icon-button" aria-label="Stäng förhandsvisningen" onClick={closePreview}>
            <Icon name="close" />
          </button>
        </div>
      </div>
      <iframe
        key={preview.url + reload}
        title={`Förhandsvisning av ${preview.name}`}
        src={preview.url}
        sandbox="allow-scripts allow-forms allow-modals"
        referrerPolicy="no-referrer"
      />
    </section>
  );
}
