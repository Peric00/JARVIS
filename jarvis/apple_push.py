"""Opt-in VAPID delivery for Apple Home Screen subscriptions."""

import asyncio
import base64
import binascii
import json
import os
from pathlib import Path
import re
from time import time
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from jarvis.agent_outcome import headline
from jarvis.codex_feedback import collect_codex_notifications

AGENT_SOURCES = {"codex", "hermes", "agent", "sökning"}
HOLD_SECONDS = 120  # In a running call JARVIS says the outcome himself. If he could not, it is pushed after this.


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: dict[str, str]


def apple_audience(endpoint):
    url = urlsplit(endpoint)
    host = url.hostname or ""
    if (url.scheme != "https" or url.netloc != host or not url.path.startswith("/")
            or url.fragment or not (host == "push.apple.com" or host.endswith(".push.apple.com"))):
        raise ValueError("Only HTTPS Apple Push Service endpoints are allowed")
    return f"https://{host}"


def validate(subscription):
    apple_audience(subscription.endpoint)
    for name, length in (("auth", 16), ("p256dh", 65)):
        key = subscription.keys.get(name, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,90}", key):
            raise ValueError("Invalid push key")
        try:
            decoded = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
        except binascii.Error as error:
            raise ValueError("Invalid push key") from error
        if len(decoded) != length or (name == "p256dh" and decoded[0] != 4):
            raise ValueError("Invalid push key")


def push_kind(source):
    """A general category for the lock screen, the same labels as the Windows notices."""
    if source == "kalender":
        return "reminder"
    if source in AGENT_SOURCES:
        return "agent"
    return {"dagsbrief": "brief", "nexus": "nexus"}.get(source, "update")


class ApplePush:
    def __init__(self, inbox, sender, public_key, in_call=None):
        self.inbox = inbox
        self.sender = sender
        self.public_key = public_key
        self.in_call = in_call or (lambda: False)

    @classmethod
    def configured(cls, inbox, in_call=None):
        key = os.getenv("JARVIS_VAPID_PRIVATE_KEY_FILE")
        contact = os.getenv("JARVIS_VAPID_CONTACT")
        if not key or not contact:
            return None
        from py_vapid import Vapid
        from cryptography.hazmat.primitives import serialization

        signer = Vapid.from_file(str(Path(key)))
        point = signer.public_key.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        public = base64.urlsafe_b64encode(point).decode().rstrip("=")

        tokens = {}

        async def send(subscription, notice, kind="update", text=None):
            from pywebpush import WebPusher

            endpoint = subscription["endpoint"]
            audience = apple_audience(endpoint)
            now = int(time())
            refreshed, headers = tokens.get(audience, (0, {}))
            if now - refreshed >= 3600:
                headers = signer.sign({"aud": audience, "sub": contact, "exp": now + 7200})
                tokens[audience] = (now, headers)
            headers = dict(headers)
            # Only the id, a general kind and fixed words about an agent ("Codex är klar.") are sent. Never the
            # project, the request or the result: the notice can show on a locked phone.
            payload = json.dumps({"id": notice, "kind": kind, **({"text": text} if text else {})}).encode("utf-8")
            encrypted = WebPusher(subscription).encode(payload, "aes128gcm")
            # High urgency so a locked or power-saving iPhone shows it now; kept for four hours
            # if the phone is offline, after which it is old news and only waits in the list.
            headers.update({"content-encoding": "aes128gcm", "ttl": "14400", "urgency": "high", "topic": notice})
            async with httpx.AsyncClient(follow_redirects=False, timeout=8, trust_env=False) as client:
                response = await client.post(endpoint, content=encrypted["body"], headers=headers)
                return response.status_code

        return cls(inbox, send, public, in_call)

    def subscribe(self, subscription):
        validate(subscription)
        with self.inbox.connect() as database:
            existing = database.execute("SELECT endpoint FROM push_subscriptions").fetchall()
            if len(existing) >= 8 and subscription.endpoint not in {entry["endpoint"] for entry in existing}:
                raise ValueError("Too many registered devices")
            database.execute("""
                INSERT INTO push_subscriptions (endpoint, details, since) VALUES (?, ?, ?)
                ON CONFLICT(endpoint) DO UPDATE SET details = excluded.details
            """, (subscription.endpoint, subscription.model_dump_json(), int(time())))

    def unsubscribe(self, endpoint):
        with self.inbox.connect() as database:
            database.execute("DELETE FROM push_deliveries WHERE endpoint = ?", (endpoint,))
            database.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))

    def pending(self):
        with self.inbox.connect() as database:
            return [dict(row) for row in database.execute("""
                SELECT s.endpoint, s.details, n.id, n.source, n.project, n.task, n.state,
                       unixepoch(n.created_at) AS created
                FROM push_subscriptions s JOIN notifications n
                    ON unixepoch(n.created_at) >= s.since AND n.read_at IS NULL AND n.told_at IS NULL
                LEFT JOIN push_deliveries d ON d.endpoint = s.endpoint AND d.notice_id = n.id
                WHERE NOT EXISTS (SELECT 1 FROM notification_exclusions e WHERE e.id = n.id)
                  AND (d.notice_id IS NULL OR (d.retry_at > 0 AND d.retry_at <= ?))
                ORDER BY n.created_at LIMIT 12
            """, (int(time()),))]

    def mark(self, item, retry_at):
        with self.inbox.connect() as database:
            database.execute("""
                INSERT OR REPLACE INTO push_deliveries (endpoint, notice_id, retry_at)
                SELECT endpoint, ?, ? FROM push_subscriptions WHERE endpoint = ?
            """, (item["id"], retry_at, item["endpoint"]))

    def held(self, item):
        """JARVIS is about to say this himself in the call that is open right now."""
        return self.in_call() and item["source"] in AGENT_SOURCES and time() - item["created"] < HOLD_SECONDS

    async def dispatch(self, tasks):
        await asyncio.to_thread(collect_codex_notifications, tasks)
        for item in await asyncio.to_thread(self.pending):
            if self.held(item):
                continue
            text = await asyncio.to_thread(headline, tasks, item) if item["source"] in AGENT_SOURCES else None
            try:
                status = await self.sender(json.loads(item["details"]), item["id"], push_kind(item["source"]), text)
            except (httpx.HTTPError, ValueError):
                status = 503
            if status in {404, 410}:
                await asyncio.to_thread(self.unsubscribe, item["endpoint"])
            else:
                retry = status in {429, 503} or status >= 500
                retry_at = int(time()) + 300 if retry else (0 if 200 <= status < 300 else -1)
                await asyncio.to_thread(self.mark, item, retry_at)
