import { useEffect, useState } from "react";
import { api, jsonBody } from "./assistantApi";
import { noticeRoute, noticeRouteText } from "./shell";

export default function PushSettings() {
  const [config, setConfig] = useState<{ key: string; worker: ServiceWorkerRegistration }>();
  const [enabled, setEnabled] = useState(false);
  const [changing, setChanging] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    // Only Apple's Web Push is accepted by the server: offer it only in the iPhone Home Screen app.
    if (noticeRoute !== "apple-push") return;
    if (!import.meta.env.PROD || !("serviceWorker" in navigator) || !("PushManager" in window)) return;
    const controller = new AbortController();
    void (async () => {
      const response = await api("/push/config", { signal: controller.signal });
      const { public_key } = await response.json();
      if (!public_key) return;
      const worker = await navigator.serviceWorker.ready;
      const subscription = await worker.pushManager.getSubscription();
      if (!controller.signal.aborted) {
        setEnabled(!!subscription);
        setConfig({ key: public_key, worker });
      }
    })().catch(() => {});
    return () => controller.abort();
  }, []);

  if (noticeRoute === "windows") {
    return <p className="push-note">{noticeRouteText["windows"]}</p>;
  }
  if (noticeRoute === "apple-safari") {
    return <p className="push-note">{noticeRouteText["apple-safari"]}</p>;
  }
  if (noticeRoute === "none") {
    return <p className="push-note">{noticeRouteText["none"]}</p>;
  }
  if (!config) return null;
  const { key, worker } = config;
  async function change() {
    setChanging(true);
    setError("");
    try {
      if (enabled) {
        const subscription = await worker.pushManager.getSubscription();
        if (subscription) {
          await api("/push/unsubscribe", jsonBody(subscription.toJSON()));
          await subscription.unsubscribe();
        }
        setEnabled(false);
      } else {
        const encoded = key.replaceAll("-", "+").replaceAll("_", "/");
        const bytes = Uint8Array.from(atob(encoded.padEnd(Math.ceil(encoded.length / 4) * 4, "=")),
          (character) => character.charCodeAt(0));
        const subscription = await worker.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: bytes,
        });
        try {
          await api("/push/subscribe", jsonBody(subscription.toJSON()));
        } catch (error) {
          await subscription.unsubscribe().catch(() => {});
          throw error;
        }
        setEnabled(true);
      }
    } catch {
      setError("Push kunde inte ändras. Kontrollera hemskärmsappen och notisbehörigheten.");
    } finally {
      setChanging(false);
    }
  }

  return (
    <div>
      <button className="setting-option" disabled={changing} onClick={() => void change()}>
        {enabled ? "Stäng av pushnotiser" : "Aktivera pushnotiser"}
      </button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
