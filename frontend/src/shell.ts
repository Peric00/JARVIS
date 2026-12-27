// Where the shared interface runs. Used only for presentation and for choosing the
// notification route; the server's own checks decide what is allowed.

// The Windows app adds this marker to WebView2's user agent.
export const windowsApp = /\bJarvisWindows\//.test(navigator.userAgent);

export const appleMobile = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const homeScreen = (navigator as Navigator & { standalone?: boolean }).standalone === true
  || window.matchMedia?.("(display-mode: standalone)").matches === true;

// Which notification route this device uses.
//   windows:     the Windows app shows real Windows notices from the notification area.
//   apple-push:  the iPhone Home Screen app can use Web Push (iOS 16.4 or later).
//   apple-safari: iPhone in Safari; push needs the Home Screen app first.
//   none:        other browsers; notices are shown in JARVIS only.
export type NoticeRoute = "windows" | "apple-push" | "apple-safari" | "none";
export const noticeRoute: NoticeRoute = windowsApp
  ? "windows"
  : appleMobile ? (homeScreen ? "apple-push" : "apple-safari") : "none";

// One sentence for the settings page about how this device receives notices.
export const noticeRouteText: Record<NoticeRoute, string> = {
  "windows": "Windows-notiser visas av JARVIS-appen i systemfältet, även när fönstret är stängt.",
  "apple-push": "Pushnotiser slås på och av under notisklockan.",
  "apple-safari": "Lägg till JARVIS på hemskärmen och öppna appen därifrån för att få pushnotiser.",
  "none": "Pushnotiser finns i iPhone-appen. På Windows visar JARVIS-appen notiser.",
};
