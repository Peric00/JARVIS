"""Browser-approved Hermes work scoped to one Live connection."""

import asyncio
from contextlib import aclosing
import json
import re
from secrets import token_urlsafe

from jarvis.codex_tasks import safe_text
from jarvis.plain_text import split_sources, without_code

RUN_TIMEOUT = 120
# Research the user asked for runs in the background while the conversation goes on, so it may take longer.
RESEARCH_TIMEOUT = 600


class LiveDelegation:
    def __init__(self, send, run, approve, stop):
        self.send_to_client = send
        self.run = run
        self.approve = approve
        self.stop = stop
        self.proposal = None
        self.tool_approval = None
        self.control_tasks = set()
        self.running = False
        self.stopping = False
        self.closed = False

    async def request(self, text, automatic=False):
        """Run a Hermes task. automatic=True only for read-only research the user asked for in their own
        words (checked by the caller); everything else waits for the user's review first. Hermes's own
        tool approvals are always relayed to the user, also for automatic research."""
        if self.proposal is not None or self.running:
            return {"status": "upptagen", "fakta": "Det finns redan en uppgift för granskning eller under körning."}
        identity = token_urlsafe(18)
        decision = asyncio.get_running_loop().create_future()
        self.proposal = (identity, decision)
        try:
            if automatic:
                approved = True
            else:
                await self.send({"event": "hermes_review", "id": identity, "text": text})
                try:
                    approved = await asyncio.wait_for(decision, 60)
                except TimeoutError:
                    approved = False
            if not approved:
                await self.update("Uppgiften godkändes inte och startades aldrig.")
                return {"status": "nekad"}
            self.running = True
            await self.update("Hermes undersöker i bakgrunden." if automatic else "Hermes arbetar i bakgrunden.")
            async with asyncio.timeout(RESEARCH_TIMEOUT if automatic else RUN_TIMEOUT):
                async with aclosing(self.run(text, research=True) if automatic else self.run(text)) as events:
                    async for event in events:
                        if event["event"] == "approval":
                            if self.closed:
                                await self.request_stop()
                                return {"status": "stopp_begärt"}
                            identity = token_urlsafe(18)
                            self.tool_approval = (identity, event["approval_ref"])
                            await self.send({"event": "hermes_approval", "id": identity,
                                             "text": event["text"]})
                        if event["event"] == "completed":
                            if self.stopping:
                                return {"status": "stopp_begärt"}
                            result = event.get("text")
                            if isinstance(result, str) and result.strip():
                                clean, sources = split_sources(without_code(result))
                                shown = {"event": "router_result", "text": clean}
                                await self.send({**shown, "sources": sources} if sources else shown)
                                await self.update("Hermes har lämnat ett slutsvar.")
                                if safe_text(result) != result or re.search(r"AIza[\w-]{30,}", result):
                                    return {"status": "slutsvar", "fakta": "Slutsvaret visas enbart lokalt."}
                                return {"status": "slutsvar", "fakta": clean[:1600]}
                        if event["event"] == "failed":
                            break
            await self.update("Hermes gav inget bekräftat slutsvar.")
            return {"status": "fel"}
        except TimeoutError:
            await self.update("Hermes hann inte lämna ett slutsvar. Stopp har begärts om körningen kunde identifieras.")
            return {"status": "tidsgräns"}
        except Exception:
            await self.update("Hermes-uppgiftens utfall kunde inte bekräftas.")
            return {"status": "fel"}
        finally:
            self.proposal = None
            self.tool_approval = None
            self.running = False
            self.stopping = False
            if not self.closed:
                await self.send({"event": "hermes_clear"})

    async def send(self, event):
        if self.closed:
            return
        try:
            await self.send_to_client(event)
        except (OSError, RuntimeError):
            self.closed = True
            # Lost browser delivery leaves any tool approval pending and unapproved.
            if self.tool_approval:
                await self.request_stop()

    async def update(self, text):
        await self.send({"event": "hermes_status", "text": text,
                         "id": self.proposal[0] if self.running and self.proposal else None})

    def control(self, raw):
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if not isinstance(message, dict) or set(message) != {"action", "id", "choice"}:
            return
        identity, choice = message["id"], message["choice"]
        if choice not in ("once", "deny"):
            return
        if message["action"] == "review" and self.proposal:
            token, future = self.proposal
            if identity == token and not future.done():
                # Mark approved before resuming the task so a barge-in cannot retract it.
                self.running = choice == "once"
                future.set_result(self.running)
        if message["action"] == "approval" and self.tool_approval and identity == self.tool_approval[0]:
            _, approval_ref = self.tool_approval
            self.tool_approval = None
            self.start_control(self.resolve(choice, approval_ref))
        if (message["action"] == "cancel" and choice == "deny" and self.running
                and self.proposal and identity == self.proposal[0] and not self.stopping):
            self.stopping = True
            self.start_control(self.request_stop())

    async def request_stop(self):
        try:
            await self.stop()
            await self.update("Stopp har begärts för Hermes-uppgiften.")
        except Exception:
            await self.update("Stopp kunde inte bekräftas.")

    async def resolve(self, choice, approval_ref):
        try:
            await self.approve(choice, approval_ref)
        except Exception:
            await self.update("Verktygsbeslutet kunde inte bekräftas.")

    def start_control(self, operation):
        task = asyncio.create_task(operation)
        self.control_tasks.add(task)
        task.add_done_callback(self.control_tasks.discard)

    async def close(self):
        self.closed = True
        for task in self.control_tasks:
            task.cancel()
        await asyncio.gather(*self.control_tasks, return_exceptions=True)
        if self.tool_approval and not self.stopping:
            self.stopping = True
            await self.request_stop()
