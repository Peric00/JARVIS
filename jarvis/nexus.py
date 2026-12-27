"""Fixed, server-side client for the published NEXUS widget API."""

import asyncio
from contextlib import asynccontextmanager, suppress
import os
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4

import httpx

from jarvis.live_trace import trace

ORIGIN = "https://nexus.example.invalid"
DEVICE_TTL = {"ps5": 15000, "govee": 30000}
NAMES = {"ps5": "PS5", "govee": "Govee-belysningen"}
CONFIRMATION_SECONDS = 10
# Measured 2026-12-06: starting the PS5 (alone or via Gaming Mode) takes longer than 10 s to show
# in telemetry, so those commands wait longer before reporting "väntar".
STARTUP_CONFIRMATION_SECONDS = 25
POLL_SECONDS = 1
# Short telemetry gaps recover within seconds, so a command waits this long before it gives up. Nothing is sent.
UNKNOWN_WAIT_SECONDS = 5
# NEXUS keeps widget commands 60 s apart; JARVIS adds a margin.
BLOCK_SECONDS = 64
CONFIRMED = {"bekräftat", "redan_i_önskat_läge"}
READ_ACTIONS = {"status", "gaming_status", "ps5_status", "govee_status"}
DEVICE_ACTIONS = {"ps5_on", "ps5_off", "govee_on", "govee_off"}
CONTROL_ACTIONS = {"activate", "deactivate"} | DEVICE_ACTIONS
REJECTIONS = {
    "STATUS_UNKNOWN": "NEXUS saknar aktuell enhetsstatus.",
    "STATE_CHANGED": "Enhetsläget tillåter inte begärd åtgärd enligt NEXUS.",
    "PS5_STANDBY_UNAVAILABLE": "NEXUS kan inte sätta PS5 i viloläge just nu.",
    "PS5_COOLDOWN": "PS5 har en pågående väntetid.",
    "ESP32_OFFLINE": "NEXUS enhetsbrygga är offline.",
    "WIDGET_BUSY": ("NEXUS tar emot ett nytt styrkommando först när det förra är klart, upp till en "
                    "minut efter det. Försök igen om en liten stund."),
    "DEVICE_COMMAND_PENDING": "Ett kommando för enheten väntar redan i NEXUS.",
    "WIDGET_REQUEST_LIMIT": "NEXUS har nått sin gräns för styranrop.",
}


class NexusError(ValueError):
    pass


def read_key_file(path):
    """Read a key from a private file (Linux server). Used instead of DPAPI outside Windows."""
    with Path(path).open(encoding="ascii") as file:
        return file.read(1025).strip()


def widget_token(kind):
    # Windows: the same DPAPI file format as Gemini, with separate privileges.
    # Linux server: a private key file per privilege, for example from systemd credentials.
    linux_file = os.getenv(f"JARVIS_NEXUS_{kind.upper()}_KEY_FILE") if os.name == "posix" else None
    if linux_file:
        reader, path = read_key_file, Path(linux_file)
    else:
        from jarvis.gemini_live import read_dpapi_key

        home = os.getenv("LOCALAPPDATA")
        if not home:
            raise NexusError("NEXUS-nycklar är inte konfigurerade.")
        reader, path = read_dpapi_key, Path(home) / "JARVIS" / f"nexus-{kind}-token.xml"
    try:
        token = reader(path)
    except Exception:
        raise NexusError("NEXUS-nyckeln saknas eller kunde inte läsas lokalt.") from None
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
        raise NexusError("NEXUS-nyckeln har fel format.")
    return token


def telemetry(body):
    """(on, reported at, seconds since the report) per device. An old report has no value and no time."""
    if not isinstance(body, dict) or type(body.get("serverNow")) is not int:
        raise NexusError("NEXUS gav ett ogiltigt statussvar.")
    states = {}
    for device, ttl in DEVICE_TTL.items():
        report = body.get(device)
        if not isinstance(report, dict):
            raise NexusError("NEXUS gav ett ogiltigt statussvar.")
        value, at = report.get("on"), report.get("updatedAt")
        fresh = type(at) is int and 0 <= body["serverNow"] - at <= ttl
        age = round((body["serverNow"] - at) / 1000) if type(at) is int and at <= body["serverNow"] else None
        states[device] = (value if type(value) is bool and fresh else None, at if fresh else None, age)
    return states


def summary(states):
    values = {device: report[0] for device, report in states.items()}
    values["gaming_active"] = all(values.values()) if None not in values.values() else None
    return values


def wanted_state(action):
    """The devices an action concerns and whether they should be on."""
    targets = {action.split("_")[0]} if action in DEVICE_ACTIONS else set(DEVICE_TTL)
    return targets, action == "activate" or action.endswith("_on")


def initial_time(states):
    """A report must be newer than this to say anything about the command that is sent now."""
    return max(report[1] or 0 for report in states.values()) + 1


def outcome_text(action, result):
    facts = result.get("förklaring") or result.get("fakta")
    detail = f" {facts}" if isinstance(facts, str) else ""
    return f"NEXUS · {action} · {result['status'].replace('_', ' ')}.{detail}"


def spoken_age(seconds):
    if seconds is None:
        return "okänd tid"
    return f"{seconds} sekunder" if seconds < 120 else f"{seconds // 60} minuter"


def explain_unknown(states, targets=tuple(DEVICE_TTL)):
    """Which link is silent. PS5 and Govee are both reported by the ESP32, so one fresh report proves that it is up."""
    missing = [device for device in DEVICE_TTL if device in targets and states[device][0] is None]
    if not missing:
        return None
    if any(report[1] is not None for report in states.values()):
        names = " och ".join(NAMES[device] for device in missing)
        return (f"NEXUS och ESP32-bryggan svarar, men bryggan får just nu inget läge från {names}. "
                "Felet ligger mellan bryggan och enheten.")
    ages = [report[2] for report in states.values() if report[2] is not None]
    return (f"NEXUS svarar, men ESP32-bryggan har inte rapporterat på {spoken_age(min(ages, default=None))}. "
            "Bryggan eller dess nätverk är troligen nere eller startar om.")


class NexusClient:
    def __init__(self, client=None, token=widget_token):
        self.current = None  # (action, task) for the control command that is running.
        self.last = None  # {"action", "submitted", "confirmed"} for the latest command NEXUS may have received.
        self.sent = False  # The running command may have reached NEXUS, so it can no longer be taken back.
        self.states = {}
        self.client = client
        self.token = token
        self.lock = asyncio.Lock()
        self.block_until = 0

    @asynccontextmanager
    async def connection(self):
        if self.client is not None:
            yield self.client
        else:
            async with httpx.AsyncClient(timeout=4, trust_env=False, follow_redirects=False) as client:
                yield client

    async def read(self, client, token):
        trace("nexus_contact", operation="status")
        response = await client.get(f"{ORIGIN}/api/widget/status",
                                    headers={"Authorization": f"Bearer {token}"})
        if response.status_code in (401, 403):
            raise NexusError("NEXUS nekade statusnyckeln.")
        if response.status_code != 200 or "application/json" not in response.headers.get("content-type", ""):
            raise NexusError("NEXUS-status kunde inte hämtas.")
        self.states = telemetry(response.json())
        return self.states

    async def run(self, action, display):
        if not isinstance(action, str) or action not in READ_ACTIONS | CONTROL_ACTIONS:
            return {"status": "otillåtet_anrop"}
        device = action.split("_")[0] if action.startswith(("ps5_", "govee_")) else "gaming"
        if action in READ_ACTIONS:
            return await self.traced(action, device, display)
        if self.current and self.current[0] == action:
            return await asyncio.shield(self.current[1])  # The same command again: share the running one.
        task = asyncio.create_task(self.traced(action, device, display))
        if self.current is None:
            self.current = (action, task)
            task.add_done_callback(self.finished)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # A sent command cannot be taken back, so its outcome is still followed up and shown.
            if self.sent and self.current and self.current[1] is task:
                task.add_done_callback(lambda done: self.show_outcome(done, action, display))
            else:
                task.cancel()
            raise

    def finished(self, task):
        self.current = None
        self.sent = False

    @staticmethod
    def show_outcome(task, action, display):
        async def show():
            with suppress(Exception):
                result = task.result()
                await display({"event": "router_result", "text": outcome_text(action, result)})
        if not task.cancelled():
            keep = asyncio.ensure_future(show())
            keep.add_done_callback(lambda done: done.cancelled() or done.exception())

    def recent(self, action):
        """True when this command is running or was sent within the time NEXUS keeps commands apart."""
        running = self.current is not None and self.current[0] == action
        return running or bool(self.last and self.last["action"] == action and monotonic() < self.block_until)

    async def traced(self, action, device, display):
        result = await self.perform(action, display)
        if action in CONTROL_ACTIONS:
            result["lyckades"] = result["status"] in CONFIRMED
            if self.last and self.last["action"] == action and result["status"] in CONFIRMED:
                self.last["confirmed"] = True
        # Ages and codes only: they tell an ESP32 outage from a lamp that does not answer.
        trace("nexus_outcome", device=device, action=action, status=result["status"],
              telemetry_confirmed=result["status"] in CONFIRMED,
              unknown=[name for name, report in self.states.items() if report[0] is None],
              age_s={name: report[2] for name, report in self.states.items()}, reason=result.pop("kod", None))
        return result

    async def perform(self, action, display):
        try:
            read_token = await asyncio.to_thread(self.token, "status")
            async with self.connection() as client:
                if action in READ_ACTIONS:
                    states = await self.read(client, read_token)
                    facts = summary(states)
                    field = {"gaming_status": "gaming_active", "ps5_status": "ps5",
                             "govee_status": "govee"}.get(action)
                    result = {"status": "avläst", "fakta": {field: facts[field]} if field else facts}
                    stale = [device for device in (DEVICE_TTL if field in (None, "gaming_active") else [field])
                             if states[device][0] is None]
                    if stale:
                        # NEXUS answered, but a device has not reported recently. Say which link is silent,
                        # instead of a bare null that sounds like "no answer from the devices".
                        result["förklaring"] = explain_unknown(states, stale)
                    return result
                if self.lock.locked() or monotonic() < self.block_until:
                    return await self.while_blocked(client, read_token, action)
                async with self.lock:
                    return await self.change(client, read_token, action, display)
        except (httpx.HTTPError, ValueError) as error:
            return {"status": "fel", "fakta": str(error) if isinstance(error, NexusError)
                    else "NEXUS-status kunde inte kontrolleras."}

    async def while_blocked(self, client, read_token, action):
        """NEXUS takes the next command about a minute after the previous one. Nothing is sent here."""
        targets, desired = wanted_state(action)
        repeated = self.last and self.last["action"] == action
        if not self.lock.locked() and self.last and (repeated or self.last["confirmed"]):
            states = await self.read(client, read_token)
            facts = self.target_facts(states, targets)
            if all(states[device][0] == desired for device in targets):
                if self.last["confirmed"]:
                    return {"status": "redan_i_önskat_läge", "fakta": facts}
                if all(states[device][1] >= self.last["submitted"] for device in targets):
                    return {"status": "bekräftat", "fakta": facts}
            if repeated and not self.last["confirmed"]:
                return {"status": "väntar", "fakta": facts,
                        "förklaring": "Kommandot är redan skickat men enheten har inte bekräftat det. "
                                      "Inget nytt kommando skickades."}
        wait = max(1, round(self.block_until - monotonic()))
        return {"status": "upptaget", "väntetid_s": wait,
                "fakta": f"Inget kommando skickades. NEXUS tar emot nästa kommando om ungefär {wait} sekunder."}

    async def read_known(self, client, read_token, targets):
        """Read the states and wait out a short telemetry gap."""
        deadline = monotonic() + UNKNOWN_WAIT_SECONDS
        states = await self.read(client, read_token)
        while any(states[device][0] is None for device in targets) and monotonic() < deadline:
            await asyncio.sleep(POLL_SECONDS)
            states = await self.read(client, read_token)
        return states

    async def change(self, client, read_token, action, display):
        individual = action in DEVICE_ACTIONS
        targets, desired = wanted_state(action)
        initial = await self.read_known(client, read_token, targets)
        facts = self.target_facts(initial, targets)
        if any(initial[device][0] is None for device in targets):
            return {"status": "okänd", "fakta": facts,
                    "förklaring": f"{explain_unknown(initial, targets)} Inget kommando skickades."}
        if all(initial[device][0] == desired for device in targets):
            return {"status": "redan_i_önskat_läge", "fakta": facts}
        if not individual and not desired and not all(report[0] for report in initial.values()):
            return {"status": "nekat", "fakta": "NEXUS avaktiverar Gaming Mode bara när båda enheterna är på."}
        control = await asyncio.to_thread(self.token, "control")
        if control == read_token:
            raise NexusError("NEXUS kräver separata nycklar för status och styrning.")
        await display({"event": "router_result", "text": "JARVIS begär åtgärden och väntar på NEXUS enhetsstatus."})
        identity = str(uuid4())
        # A timed-out POST may already have enqueued commands. Do not retry.
        self.block_until = monotonic() + BLOCK_SECONDS
        self.sent = True
        self.last = {"action": action, "submitted": initial_time(initial), "confirmed": False}
        try:
            route = "device" if individual else "gaming-mode"
            trace("nexus_contact", operation="control", action=action)
            response = await client.post(f"{ORIGIN}/api/widget/{route}",
                                         headers={"Authorization": f"Bearer {control}"},
                                         json={"action": action, "requestId": identity})
            if response.status_code in (401, 403):
                self.block_until = 0
                raise NexusError("NEXUS nekade styrnyckeln.")
            body = response.json()
            if not isinstance(body, dict) or body.get("requestId") != identity:
                return {"status": "okänd", "fakta": "NEXUS bekräftade inte mottagandet."}
            outcome = body.get("status")
            if outcome == "rejected":
                reason = body.get("error")
                if body.get("lockUntil") == 0 and reason != "WIDGET_BUSY":
                    self.block_until = 0
                self.last = None
                code = reason if isinstance(reason, str) and reason in REJECTIONS else None
                return {"status": "nekat", "fakta": REJECTIONS.get(code, "NEXUS nekade åtgärden."), "kod": code}
            if outcome not in ("queued", "partial"):
                return {"status": "väntar" if outcome == "processing" else "okänd",
                        "fakta": "Enhetsläget efter åtgärden är ännu inte bekräftat."}
            submitted = body.get("submittedAt")
            commands = body.get("commands")
            if (response.status_code != 202 or body.get("action") != action
                    or type(submitted) is not int or submitted <= 0
                    or not isinstance(commands, dict)
                    or any(not isinstance(commands.get(device), dict) for device in DEVICE_TTL)):
                return {"status": "okänd", "fakta": "NEXUS gav inget verifierbart inlämningssvar."}
            if individual and any(commands[device].get("status") !=
                                  ("queued" if device in targets else "not_needed") for device in DEVICE_TTL):
                return {"status": "okänd", "fakta": "NEXUS gav inget verifierbart inlämningssvar."}
            self.last["submitted"] = submitted
            trace("nexus_accepted", action=action, status=outcome)
            changed = {device for device in targets
                       if initial[device][0] != desired or commands[device].get("status") == "queued"}
            seconds = STARTUP_CONFIRMATION_SECONDS if action in {"ps5_on", "activate"} else CONFIRMATION_SECONDS
            return await self.confirm(client, read_token, desired, submitted, changed, outcome, targets, seconds)
        except NexusError:
            raise
        except (httpx.HTTPError, ValueError):
            return {"status": "okänd", "fakta": "Utfallet kan inte bekräftas. Ingen ny styrbegäran skickades."}

    @staticmethod
    def target_facts(states, targets):
        if len(targets) == 1:
            device, = targets
            return {device: states[device][0]}
        return summary(states)

    async def confirm(self, client, token, desired, submitted, changed, outcome, targets,
                      seconds=CONFIRMATION_SECONDS):
        deadline = monotonic() + seconds
        states = None
        while monotonic() < deadline:
            try:
                states = await self.read(client, token)
            except (httpx.HTTPError, ValueError):
                # One lost reading says nothing about the device. Keep reading until the time is up.
                await asyncio.sleep(POLL_SECONDS)
                continue
            matches = all(states[device][0] == desired for device in targets)
            fresh = all(states[device][1] is not None and states[device][1] >= submitted for device in changed)
            if matches and fresh:
                return {"status": "bekräftat", "fakta": self.target_facts(states, targets)}
            await asyncio.sleep(POLL_SECONDS)
        if states is None:
            return {"status": "okänd", "fakta": "NEXUS tog emot kommandot men status kunde inte verifieras."}
        return {"status": "delvis" if outcome == "partial" else "väntar",
                "fakta": self.target_facts(states, targets),
                "förklaring": " ".join(filter(None, (
                    "Kommandot är skickat, men enheten har inte bekräftat det nya läget.",
                    explain_unknown(states, targets))))}
