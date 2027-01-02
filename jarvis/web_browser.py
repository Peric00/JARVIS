"""JARVIS' side of the read-only browser (ops/server/jarvis-browser).

On the server the browser runs in a service of its own, as a user that can read neither keys nor JARVIS' data. On a
development computer the same program is started from the ignored folder local/browser-env, if it is installed.
"""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys

SOCKET = os.getenv("JARVIS_BROWSER_SOCKET", "/run/jarvis-browser.sock")
REPO = Path(__file__).resolve().parent.parent
PROGRAM = REPO / "ops" / "server" / "jarvis-browser"
LOCAL_PYTHON = REPO / "local" / "browser-env" / "Scripts" / "python.exe"
MAX_LINE = 2_000_000
ANSWER_SECONDS = 22  # The browser gives up on a page after 15 seconds. The rest is time to start it.


class BrowserUnavailable(Exception):
    pass


def available():
    return LOCAL_PYTHON.is_file() if sys.platform == "win32" else Path(SOCKET).exists()


class WebBrowser:
    """One search's browser. It starts with the first page and ends with `async with`."""

    def __init__(self):
        self.reader = self.writer = self.process = self.listening = None
        self.waiting = {}
        self.count = 0
        self.starting = asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        if self.listening:
            self.listening.cancel()
            await asyncio.gather(self.listening, return_exceptions=True)
        if self.writer:
            self.writer.close()
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError, TimeoutError):
                await asyncio.wait_for(self.process.wait(), 3)
            if self.process.returncode is None:
                self.process.kill()

    async def connect(self):
        try:
            if sys.platform == "win32":
                self.process = await asyncio.create_subprocess_exec(
                    str(LOCAL_PYTHON), str(PROGRAM), "--stdio", stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=MAX_LINE)
                self.reader, self.writer = self.process.stdout, self.process.stdin
            else:
                self.reader, self.writer = await asyncio.open_unix_connection(SOCKET, limit=MAX_LINE)
        except OSError as error:
            raise BrowserUnavailable(type(error).__name__) from None
        self.listening = asyncio.create_task(self.listen())

    async def listen(self):
        """Hand each answer to the one waiting for it. When the browser goes away, nobody waits in vain."""
        try:
            while line := await self.reader.readline():
                answer = json.loads(line)
                future = self.waiting.pop(answer.pop("id", None), None)
                if future and not future.done():
                    future.set_result(answer)
        except (OSError, ValueError):
            pass
        finally:
            for future in self.waiting.values():
                if not future.done():
                    future.set_result({"ok": False, "error": "closed"})
            self.waiting.clear()

    async def warm(self):
        """Start the browser before the first page is known: it takes about a second. A failure shows at the first page."""
        async with self.starting:
            if self.writer is None:
                with suppress(BrowserUnavailable):
                    await self.connect()

    async def open(self, url, quick=False):
        """{"ok": True, "url", "title", "text", "links"} or {"ok": False, "error"}. Never raises for a bad page.

        quick: read the page as plain HTML, without its scripts. "thin" means that it has to be opened the slow way."""
        async with self.starting:
            if self.writer is None:
                await self.connect()
        if self.listening.done():
            return {"ok": False, "error": "closed"}
        self.count += 1
        identity, future = self.count, asyncio.get_running_loop().create_future()
        self.waiting[identity] = future
        try:
            self.writer.write(json.dumps({"id": identity, "url": url, **({"quick": True} if quick else {})}).encode() + b"\n")
            await self.writer.drain()
            return await asyncio.wait_for(future, ANSWER_SECONDS)
        except (OSError, TimeoutError):
            return {"ok": False, "error": "timeout"}
        finally:
            self.waiting.pop(identity, None)
