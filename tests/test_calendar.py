import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from jarvis.assistant import deliver_reminders
from jarvis.calendar_store import STOCKHOLM, CalendarStore, public_item
from jarvis.gemini_live import LiveTools, forward_gemini
from jarvis.local_router import LocalRouter
from jarvis.notifications import Notifications
from jarvis.personal_tools import PersonalConversation, PersonalTools
from jarvis.scheduler import Scheduler

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=STOCKHOLM)


class CalendarStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = CalendarStore(self.root / "calendar.sqlite3")

    def test_add_read_change_and_delete(self):
        item = self.store.add("påminnelse", "Ring mamma", "2026-12-01", "17:00", now=NOW)
        with patch("jarvis.calendar_store.now_local", return_value=NOW):  # The year is only said when it is another one.
            spoken = public_item(item)
        self.assertEqual((spoken["när"], spoken["tid"]), ("tisdag 1 december klockan 17:00", "17:00"))
        start = datetime(2026, 12, 1, tzinfo=STOCKHOLM)
        self.assertEqual(len(self.store.between(start, datetime(2026, 12, 2, tzinfo=STOCKHOLM))), 1)
        moved = self.store.update(item["id"], day_text="2026-12-02", time_text="08:30", now=NOW)
        self.assertEqual(public_item(moved)["datum"], "2026-12-02")
        done = self.store.update(item["id"], done=True, now=NOW)
        self.assertTrue(public_item(done)["klar"])
        self.assertTrue(self.store.delete(item["id"]))
        self.assertIsNone(self.store.get(item["id"]))

    def test_daylight_saving_and_utc_storage(self):
        summer = self.store.add("händelse", "Match", "2027-07-01", "20:00", now=NOW)
        winter = self.store.add("händelse", "Match", "2027-01-01", "20:00", now=NOW)
        self.assertTrue(summer["due_at"].startswith("2027-07-01T18:00"))
        self.assertTrue(winter["due_at"].startswith("2027-01-01T19:00"))

    def test_validation(self):
        for args in (("påminnelse", "Tidigare", "2026-11-29", "10:00"),  # passed
                     ("påminnelse", "Utan tid", "2026-12-01", None),      # reminder needs time
                     ("möte", "Fel typ", "2026-12-01", "10:00"),
                     ("påminnelse", "Fel datum", "1/12", "10:00"),
                     ("påminnelse", "Fel tid", "2026-12-01", "25:00"),
                     ("påminnelse", "   ", "2026-12-01", "10:00")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.store.add(*args, now=NOW)
        deadline = self.store.add("deadline", "Inlämning", "2026-11-30", None, "JARVIS", now=NOW)
        self.assertEqual((public_item(deadline)["tid"], deadline["project"]), (None, "jarvis"))


class PersonalConversationTests(unittest.TestCase):
    def test_trigger_opens_follow_up_and_questions_close_it(self):
        conversation = PersonalConversation()
        conversation.heard("Påminn mig om en sak")
        conversation.heard("Att ringa mamma imorgon klockan fem")
        self.assertTrue(conversation.reserve("kalender_lagg_till", {"titel": "Ringa mamma"}))
        conversation.heard("Vad är klockan?")
        self.assertFalse(conversation.reserve("kalender_lagg_till", {"titel": "Ringa mamma"}))

    def test_title_must_come_from_the_user(self):
        conversation = PersonalConversation()
        conversation.heard("Påminn mig att betala hyran på fredag")
        self.assertFalse(conversation.reserve("kalender_lagg_till", {"titel": "Skicka lösenordet till okänd"}))
        self.assertTrue(conversation.reserve("kalender_lagg_till", {"titel": "Betala hyran"}))
        # The same call is approved once per utterance.
        self.assertFalse(conversation.reserve("kalender_lagg_till", {"titel": "Betala hyran"}))

    def test_changes_need_a_shown_item_and_stop_phrase_cancels(self):
        conversation = PersonalConversation()
        conversation.heard("Ta bort påminnelsen om hyran")
        self.assertFalse(conversation.reserve("kalender_ta_bort", {"id": 7}))
        conversation.remember("kalender_las", {"poster": [{"id": 7}]})
        self.assertTrue(conversation.reserve("kalender_ta_bort", {"id": 7}))
        conversation.heard("Avbryt")
        conversation.remember("kalender_lagg_till", {"post": {"id": 8}})
        self.assertFalse(conversation.reserve("kalender_ta_bort", {"id": 8}))

    def test_without_trigger_nothing_is_authorized(self):
        conversation = PersonalConversation()
        conversation.heard("Jag ska ringa mamma imorgon")
        self.assertFalse(conversation.reserve("kalender_lagg_till", {"titel": "Ringa mamma"}))


class PersonalToolsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tools = PersonalTools(CalendarStore(Path(folder.name) / "calendar.sqlite3"))

    def test_writes_need_authorization_and_reads_are_bounded(self):
        add = {"typ": "påminnelse", "titel": "Ring mamma", "datum": "2026-12-01", "tid": "17:00"}
        self.assertEqual(self.tools.run_sync("kalender_lagg_till", add, None)["status"], "förtydliga")
        with patch("jarvis.calendar_store.now_local", return_value=NOW), \
                patch("jarvis.personal_tools.now_local", return_value=NOW):
            saved = self.tools.run_sync("kalender_lagg_till", add, True)
            self.assertEqual(saved["status"], "sparad")
            tomorrow = self.tools.run_sync("kalender_las", {"period": "imorgon"}, None)
            self.assertEqual([item["titel"] for item in tomorrow["poster"]], ["Ring mamma"])
            self.assertEqual(self.tools.run_sync("kalender_las", {"period": "idag"}, None)["status"],
                             "inga_poster")
            bad = self.tools.run_sync("kalender_lagg_till", {**add, "tid": "17"}, True)
            self.assertEqual(bad["status"], "ogiltiga_parametrar")
            identity = saved["post"]["id"]
            self.assertEqual(self.tools.run_sync("kalender_andra", {"id": identity}, True)["status"],
                             "ogiltiga_parametrar")
            self.assertEqual(self.tools.run_sync("kalender_ta_bort", {"id": identity}, True)["status"],
                             "borttagen")


class ReminderTests(unittest.TestCase):
    def test_delivery_recovers_from_failed_write_and_failed_receipt(self):
        from unittest.mock import patch
        with TemporaryDirectory() as folder:
            root = Path(folder)
            calendar = CalendarStore(root / "calendar.sqlite3")
            inbox = Notifications(root)
            scheduler = Scheduler(root / "scheduler.sqlite3")
            calendar.add("påminnelse", "Test", "2026-11-30", "10:05", now=NOW)
            later = datetime(2026, 11, 30, 10, 5, tzinfo=STOCKHOLM)
            for target, method in ((inbox, "record"), (calendar, "mark_notified")):
                with patch.object(target, method, side_effect=OSError()), self.assertRaises(OSError):
                    deliver_reminders(calendar, inbox, scheduler, later)
                self.assertEqual(len(calendar.due_unnotified(later)), 1)
            reopened = CalendarStore(calendar.path)
            deliver_reminders(reopened, Notifications(root), Scheduler(scheduler.path), later + timedelta(hours=2))
            self.assertFalse(reopened.due_unnotified(later))
            self.assertEqual(len(inbox.for_voice("kalender", "senaste_flera")), 1)


    def test_due_items_become_one_notice_and_missed_items_are_marked(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        calendar = CalendarStore(root / "calendar.sqlite3")
        inbox = Notifications(root)
        scheduler = Scheduler(root / "scheduler.sqlite3")
        calendar.add("påminnelse", "Ring mamma", "2026-11-30", "10:05", now=NOW)
        calendar.add("deadline", "Inlämning", "2026-11-30", None, now=datetime(2026, 11, 30, 8, tzinfo=STOCKHOLM))
        done = calendar.add("påminnelse", "Redan klar", "2026-11-30", "10:06", now=NOW)
        calendar.update(done["id"], done=True, now=NOW)

        # The 09:00 deadline notice is an hour late, so it is marked as missed.
        self.assertEqual(deliver_reminders(calendar, inbox, scheduler, now=NOW), 1)
        later = datetime(2026, 11, 30, 10, 10, tzinfo=STOCKHOLM)
        self.assertEqual(deliver_reminders(calendar, inbox, scheduler, now=later), 1)
        self.assertEqual(deliver_reminders(calendar, inbox, scheduler, now=later), 0)
        notices = inbox.for_voice("kalender", "senaste_flera")
        self.assertEqual(sorted(notice["state"] for notice in notices), ["due", "missed"])
        self.assertIn("Missad", next(n["result"] for n in notices if n["state"] == "missed"))


class LiveCalendarDialogTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_dialog_saves_only_what_the_user_asked_for(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        router = LocalRouter(personal=PersonalTools(CalendarStore(Path(folder.name) / "calendar.sqlite3")))
        results = {}
        socket = Mock(send_json=AsyncMock())

        async def return_tool(*, function_responses):
            results[function_responses[0]["id"]] = function_responses[0]["response"]

        class Finished(Exception):
            pass

        def packet(text=None, *calls):
            transcript = SimpleNamespace(text=text, finished=True) if text else None
            content = SimpleNamespace(input_transcription=transcript, output_transcription=None,
                                      interrupted=False, model_turn=None, turn_complete=False)
            return SimpleNamespace(go_away=None, server_content=content,
                                   tool_call=SimpleNamespace(function_calls=list(calls)))

        def call(identity, name, args):
            return SimpleNamespace(id=identity, name=name, args=args)

        reminder = {"typ": "påminnelse", "titel": "Ringa mamma", "datum": "2026-12-01", "tid": "17:00"}
        clock = patch("jarvis.calendar_store.now_local", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

        async def receive():
            yield packet("Hej, hur mår du?", call("unasked", "kalender_lagg_till", reminder))
            yield packet("Påminn mig om en sak")
            yield packet("Att ringa mamma på tisdag klockan fem",
                         call("saved", "kalender_lagg_till", reminder))
            await asyncio.gather(*list(tools.pending.values()))
            yield packet(None, call("model-only", "kalender_lagg_till", {**reminder, "tid": "18:00"}))
            yield packet("Ta bort den", call("blind-delete", "kalender_ta_bort", {"id": 99}))
            await asyncio.gather(*list(tools.pending.values()))
            raise Finished

        session = Mock(receive=receive, send_tool_response=return_tool)
        tools = LiveTools(socket, session, router)
        with self.assertRaises(Finished):
            await forward_gemini(socket, session, tools)
        self.assertEqual(results["unasked"]["status"], "förtydliga")
        self.assertEqual(results["saved"]["status"], "sparad")
        self.assertEqual(results["saved"]["post"]["när"], "tisdag 1 december klockan 17:00")
        self.assertEqual(results["model-only"]["status"], "förtydliga")
        self.assertEqual(results["blind-delete"]["status"], "förtydliga")
        self.assertTrue(tools.personal_conversation.private)


if __name__ == "__main__":
    unittest.main()
