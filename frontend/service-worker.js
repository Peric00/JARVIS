const shellFiles = __SHELL_FILES__;
const cacheName = "__SHELL_CACHE__";
const shell = new Set(shellFiles.map((path) => new URL(path, self.location.origin).href));

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(cacheName).then((cache) =>
    cache.addAll(shellFiles.map((path) =>
      new Request(path, { cache: "reload", credentials: "omit", redirect: "error" })),
    ),
  ));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((name) => name.startsWith("jarvis-shell-") && name !== cacheName)
      .map((name) => caches.delete(name)),
  )));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === "navigate" && url.pathname === "/") {
    event.respondWith(fetch(request).catch(async () => {
      const cached = await (await caches.open(cacheName)).match("/index.html");
      return cached ?? Response.error();
    }));
  } else if (shell.has(url.href)) {
    event.respondWith(caches.open(cacheName).then(async (cache) =>
      await cache.match(url.pathname, { ignoreVary: true }) ?? fetch(request),
    ));
  }
});
// General labels only, the same as the Windows notices. For agent work the server sends fixed words with the agent and
// the outcome ("Codex är klar."). Never a reminder's text, a project, a request or a result.
const pushTexts = {
  reminder: "Du har en påminnelse.",
  agent: "Ett uppdrag har en ny uppdatering.",
  brief: "Din dagsbrief är klar.",
  nexus: "Ny uppdatering från NEXUS.",
};

self.addEventListener("push", (event) => {
  let id;
  let kind;
  let text;
  try { ({ id, kind, text } = event.data?.json() ?? {}); } catch { /* Show the generic notice. */ }
  if (typeof id !== "string" || !/^[a-f0-9]{32}$/.test(id)) id = "";
  event.waitUntil(self.registration.showNotification("JARVIS", {
    body: typeof text === "string" && text && text.length <= 80 ? text : pushTexts[kind] ?? "Du har en ny uppdatering.",
    icon: "/icon-192.png",
    tag: id || "jarvis-update",
    data: { id },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const id = event.notification.data?.id;
  const path = typeof id === "string" && /^[a-f0-9]{32}$/.test(id) ? "/?notice=" + id : "/";
  event.waitUntil((async () => {
    // Reuse the JARVIS window that is already open: focus it and hand it the notice. A new page
    // load would make iOS ask for the microphone again; the same page keeps its permission.
    const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const existing = clients.find((client) => new URL(client.url).origin === self.location.origin);
    if (existing) {
      await existing.focus();
      if (path !== "/") existing.postMessage({ type: "jarvis-notice", id });
    } else {
      await self.clients.openWindow(new URL(path, self.location.origin).href);
    }
  })());
});
