import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from jarvis.gemini_live import LiveTools
from jarvis.local_router import LocalRouter
from jarvis.project_manager import ProjectManager


class LocalRouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_commands_use_stockholm_and_exact_phrases(self):
        router = LocalRouter(hermes_status=AsyncMock(return_value=True))
        time = await router.direct("Vad är klockan?")
        self.assertEqual(time["tidszon"], "Europe/Stockholm")
        self.assertRegex(time["klockslag"], r"^\d\d:\d\d$")
        self.assertRegex((await router.direct("Dagens datum"))["datum"], r"^\d{4}-\d\d-\d\d$")
        self.assertEqual((await router.direct("Visa JARVIS status"))["hermes"], "ansluten")
        self.assertIsNone(await router.direct("Vad är klockan och radera en fil?"))

    async def test_only_requested_project_fact_is_returned(self):
        with TemporaryDirectory() as directory:
            memory = ProjectManager(Path(directory))
            memory.create_project("gym", "GymTracker")
            memory.update_progress("gym", "Senaste arbete", status="Pågår")
            memory.save_decision("gym", "Ett annat beslutsunderlag")
            router = LocalRouter(manager=memory)
            result = await router.run("projektfakta", {"fält": "senaste", "projekt": "gym"}, AsyncMock())
            self.assertEqual(result["fakta"]["post"]["text"], "Senaste arbete")
            self.assertNotIn("beslutsunderlag", str(result))

    async def test_hermes_proposal_goes_to_review_only(self):
        display = AsyncMock()
        result = await LocalRouter().run("hermes_forslag", {"uppgift": "Undersök tågtider"}, display)
        self.assertEqual(result["status"], "väntar_på_granskning")
        display.assert_awaited_once_with({"event": "hermes_review", "text": "Undersök tågtider"})
        self.assertNotIn("tågtider", str(result))

    async def test_codex_requires_exact_approved_plan_and_only_prepares(self):
        manager, tasks, display = Mock(), Mock(), AsyncMock()
        manager.export_plan.side_effect = ValueError("not approved")
        router = LocalRouter(manager=manager, tasks=tasks)
        arguments = {"projekt": "gym", "version": 2}
        self.assertEqual((await router.run("forbered_codex", arguments, display))["status"], "nekat")
        tasks.prepare.assert_not_called()
        manager.export_plan.side_effect = None
        manager.get_plan.return_value = {"version": 3}
        saved = {"id": "c" * 32, "target": "C:/target", "prompt": "Exakt instruktion",
                 "status": "prepared", "existing": False, "reviewed_latest_version": 3,
                 "plan_version": 2}
        tasks.list_tasks.side_effect = [[], [saved]]
        tasks.prepare.return_value = saved
        for _ in range(2):
            result = await router.run("forbered_codex", arguments, display)
            self.assertEqual(result["status"], "förberett")
            self.assertNotIn("C:/target", str(result))
        self.assertIn("Exakt instruktion", display.await_args.args[0]["text"])
        tasks.prepare.assert_called_once_with("gym", 2)
        for name, invalid in (("start_codex", arguments), ("forbered_codex", {**arguments, "version": True}),
                              ("terminal", {"command": "anything"}),
                              ("forbered_codex", {**arguments, "målmapp": "C:/other"})):
            self.assertNotEqual((await router.run(name, invalid, display))["status"], "förberett")
        tasks.start.assert_not_called()


class LiveToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_ids_for_same_arguments_execute_once(self):
        router = Mock(run=AsyncMock(return_value={"status": "klart"}))
        session = Mock(send_tool_response=AsyncMock())
        tools = LiveTools(Mock(), session, router)
        one = SimpleNamespace(id="1", name="projektfakta", args={"fält": "lista"})
        two = SimpleNamespace(id="2", name=one.name, args=one.args)
        tools.submit([one, one, two])
        await asyncio.gather(*tools.pending.values())
        router.run.assert_awaited_once()
        self.assertEqual(session.send_tool_response.await_count, 2)
        response = session.send_tool_response.await_args.kwargs["function_responses"][0]
        self.assertNotIn("scheduling", response)
        self.assertEqual(response["response"]["status"], "klart")

    async def test_cancelled_and_timed_out_calls(self):
        started = asyncio.Event()

        async def slow(*args):
            started.set()
            await asyncio.Future()

        session = Mock(send_tool_response=AsyncMock())
        tools = LiveTools(Mock(), session, Mock(run=slow))
        tools.submit([SimpleNamespace(id="old", name="projektfakta", args={})])
        await started.wait()
        await tools.cancel(["old"])
        session.send_tool_response.assert_not_awaited()

        async def timeout(*args):
            raise TimeoutError

        with patch.object(tools.router, "run", timeout):
            tools.submit([SimpleNamespace(id="timeout", name="projektfakta", args={})])
            await asyncio.gather(*tools.pending.values())
        result = session.send_tool_response.await_args.kwargs["function_responses"][0]["response"]
        self.assertEqual(result["status"], "tidsgräns")
