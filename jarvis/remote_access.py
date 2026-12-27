"""Which browsers may talk to the JARVIS proxy, locally or on a server.

Local mode (default) is unchanged: only the loopback addresses of the proxy and the
Vite frontend are accepted.

Server mode is turned on with JARVIS_PUBLIC_ORIGIN, for example
https://jarvis.example-tailnet.ts.net. The proxy still listens on 127.0.0.1 only.
Tailscale Serve terminates HTTPS inside the private tailnet, forwards to the proxy and
adds the Tailscale-User-Login header for the signed-in tailnet user. Serve removes that
header if a client sends it. Every request must then come from one of the logins in
JARVIS_ALLOWED_LOGINS. Nothing is reachable from the public internet.
"""

from dataclasses import dataclass
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlparse

IDENTITY_HEADER = "tailscale-user-login"
PROXY_HOST = "127.0.0.1:8787"
# Files that must be revalidated so an update reaches the iPhone; hashed assets never change.
REVALIDATE = {"index.html", "service-worker.js", "manifest.webmanifest"}


@dataclass(frozen=True)
class ClientPolicy:
    hosts: frozenset
    origins: frozenset
    logins: frozenset = frozenset()  # Empty in local mode.

    @property
    def server_mode(self):
        return bool(self.logins)

    def identity_allowed(self, headers):
        if not self.server_mode:
            return True
        login = (headers.get(IDENTITY_HEADER) or "").strip().casefold()
        return login in self.logins


def client_policy(frontend_port, environ=None):
    environ = os.environ if environ is None else environ
    public = environ.get("JARVIS_PUBLIC_ORIGIN", "").strip()
    if not public and environ.get("JARVIS_REQUIRE_SERVER") == "1":
        raise ValueError("JARVIS_PUBLIC_ORIGIN krävs i serverläget.")
    if not public:
        hosts = {PROXY_HOST, f"127.0.0.1:{frontend_port}"}
        return ClientPolicy(frozenset(hosts), frozenset(f"http://{host}" for host in hosts))
    parsed = urlparse(public)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.port or parsed.username or parsed.password
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("JARVIS_PUBLIC_ORIGIN måste vara https://VÄRDNAMN utan port, sökväg eller inloggning.")
    logins = frozenset(login.strip().casefold() for login in environ.get("JARVIS_ALLOWED_LOGINS", "").split(",")
                       if login.strip())
    if not logins:
        raise ValueError("JARVIS_ALLOWED_LOGINS måste ange minst en Tailscale-inloggning i serverläge.")
    host = parsed.hostname.lower()
    # Serve may forward the public Host or the loopback address; both reach only this proxy.
    return ClientPolicy(frozenset({host, PROXY_HOST}), frozenset({f"https://{host}"}), logins)


class FrontendFiles:
    """Serves the built interface (frontend/dist) on a server, where no Vite runs."""

    def __init__(self, directory):
        self.root = Path(directory).resolve()
        if not (self.root / "index.html").is_file():
            raise ValueError("JARVIS_FRONTEND_DIST måste peka på ett frontendbygge med index.html.")

    @classmethod
    def configured(cls, environ=None):
        environ = os.environ if environ is None else environ
        directory = environ.get("JARVIS_FRONTEND_DIST", "").strip()
        return cls(directory) if directory else None

    def find(self, url_path):
        """Return (file, cache header) for a URL path, or None. Never leaves the build folder."""
        relative = url_path.lstrip("/") or "index.html"
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            return None
        if not candidate.is_file():
            if "." in Path(relative).name:
                return None  # A missing file is a 404, not the app shell.
            candidate = self.root / "index.html"
        name = candidate.relative_to(self.root).as_posix()
        if name.startswith("assets/"):
            cache = "public, max-age=31536000, immutable"
        elif name in REVALIDATE:
            cache = "no-cache"
        else:
            cache = "public, max-age=3600"
        return candidate, cache

    @staticmethod
    def media_type(path):
        # Fixed types first: the system's mimetypes table can differ between machines.
        return MEDIA_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".webmanifest": "application/manifest+json", ".woff2": "font/woff2",
}
