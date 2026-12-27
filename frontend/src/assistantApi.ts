// Same-origin requests go through Vite to our loopback-only Python proxy.
export class SessionExpired extends Error {}
export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function api(path: string, init: RequestInit = {}) {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { "X-Jarvis-Client": "browser", ...init.headers },
  });
  if (!response.ok) {
    let message = `Anslutningsfel (${response.status}).`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* A stopped proxy may return a non-JSON response. */
    }
    if (response.status === 404 && path.startsWith("/sessions/")) throw new SessionExpired(message);
    throw new ApiError(message, response.status);
  }
  return response;
}

export function jsonBody(value: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  };
}

export type TurnEvent = {
  event: "delta" | "completed" | "failed" | "approval";
  text: string;
};

export async function readTurn(
  response: Response,
  onEvent: (event: TurnEvent) => void,
) {
  if (!response.body) throw new Error("Svarströmmen saknas.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let terminal = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let end: number;
      while ((end = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 1);
        if (!line.trim()) continue;
        const event: TurnEvent = JSON.parse(line);
        terminal ||= event.event === "completed" || event.event === "failed";
        onEvent(event);
      }
      if (done) break;
    }
    if (!terminal)
      throw new Error(
        "Anslutningen bröts utan ett färdigt svar. Kontrollera Hermes.",
      );
  } finally {
    reader.releaseLock();
  }
}
