"""Automatic long-term memory: learned from the user's own words, never sensitive, temporary or forgotten."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

from jarvis.calendar_store import CalendarStore
from jarvis.local_router import LocalRouter
from jarvis.personal_memory import MemoryStore
from jarvis.personal_tools import PersonalConversation, PersonalTools
from jarvis.voice_server import create_app


class AutoMemoryStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "memory.sqlite3"
        self.store = MemoryStore(self.path)

    def test_learns_lasting_facts_and_marks_them_automatic(self):
        result = self.store.learn("Jag föredrar kaffe utan mjölk", "preferens")
        self.assertEqual(result["status"], "sparad")
        self.assertEqual(result["entry"]["source"], "automatiskt")
        self.assertEqual(result["entry"]["category"], "preferens")

    def test_near_duplicates_are_not_stored_twice(self):
        self.store.learn("Jag bygger en gymapp som heter GymTracker", "projekt")
        again = self.store.learn("Jag bygger gymappen GymTracker", "projekt")
        self.assertEqual(again["status"], "redan_känt")
        self.assertEqual(len(self.store.search(None, 10, False)), 1)

    def test_sensitive_and_temporary_details_are_refused(self):
        for text in ("Jag har diagnosen ADHD", "Mitt telefonnummer är 0700000000", "Jag röstar på ett parti",
                     "Mitt lösenord är sommar2026", "Nyckeln är AIzaSyA1234567890abcdefghijk"):
            with self.subTest(text=text), self.assertRaises(PermissionError):
                self.store.learn(text, "fakta")
        for text in ("Jag är trött idag", "Jag ska handla i kväll", "Jag äter lunch just nu"):
            with self.subTest(text=text):
                self.assertEqual(self.store.learn(text, "övrigt")["status"], "tillfälligt")
        self.assertEqual(self.store.search(None, 10, False), [])

    def test_forgotten_facts_are_not_learned_again_and_text_is_gone(self):
        entry = self.store.learn("Jag spelar padel på torsdagar", "vana")["entry"]
        self.assertTrue(self.store.forget(entry["id"]))
        self.assertEqual(self.store.learn("Jag spelar padel på torsdagar", "vana")["status"], "glömt_tidigare")
        self.assertNotIn("padel".encode("utf-8"), self.path.read_bytes())
        # Asking explicitly still works and lifts the block.
        self.store.save("Jag spelar padel på torsdagar", "vana")
        self.assertEqual(len(self.store.search("padel", 5, False)), 1)

    def test_automatic_memory_can_be_turned_off(self):
        self.assertTrue(self.store.auto_enabled())
        self.assertFalse(self.store.set_auto(False))
        self.assertEqual(self.store.learn("Jag föredrar te", "preferens")["status"], "av")
        self.assertFalse(MemoryStore(self.path).auto_enabled())  # Survives a restart.
        self.store.save("Jag föredrar te", "preferens")  # Explicit saving still works.

    def test_changed_fact_replaces_the_old_entry(self):
        old = self.store.learn("Jag bor i Göteborg", "fakta")["entry"]
        result = self.store.learn("Jag bor i Malmö numera", "fakta", replaces=old["id"])
        self.assertEqual(result["status"], "uppdaterad")
        self.assertEqual([entry["text"] for entry in self.store.search(None, 10, False)], ["Jag bor i Malmö numera"])


class AutoMemoryAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.conversation = PersonalConversation()

    def test_needs_the_users_own_recent_words_but_no_trigger(self):
        self.conversation.heard("Jag har bestämt mig för att bygga gymappen i React")
        self.assertTrue(self.conversation.reserve(
            "minne_lar", {"text": "Jag har bestämt mig för att bygga gymappen i React", "kategori": "beslut"}))
        self.assertFalse(self.conversation.reserve(
            "minne_lar", {"text": "Användaren är en erfaren utvecklare som älskar TypeScript", "kategori": "fakta"}))

    def test_nothing_is_learned_without_speech_or_after_the_turn(self):
        self.assertFalse(self.conversation.reserve("minne_lar", {"text": "Jag gillar te", "kategori": "preferens"}))
        self.conversation.heard("Jag gillar te")
        self.conversation.close_batch()
        self.assertFalse(self.conversation.reserve("minne_lar", {"text": "Jag gillar te", "kategori": "preferens"}))

    def test_do_not_remember_request_blocks_learning(self):
        self.conversation.heard("Jag funderar på att byta jobb")
        self.conversation.heard("Kom inte ihåg det där")
        self.assertFalse(self.conversation.reserve(
            "minne_lar", {"text": "Jag funderar på att byta jobb", "kategori": "plan"}))

    def test_replacement_only_for_a_memory_shown_in_the_conversation(self):
        self.conversation.heard("Jag bor i Malmö numera")
        arguments = {"text": "Jag bor i Malmö numera", "kategori": "fakta", "ersatt": 7}
        self.assertFalse(self.conversation.reserve("minne_lar", arguments))
        self.conversation.remember("minne_sok", {"minnen": [{"id": 7}]})
        self.assertTrue(self.conversation.reserve("minne_lar", arguments))

    def test_negation_cannot_be_removed_by_model(self):
        self.conversation.heard("Jag gillar inte svart kaffe")
        self.assertFalse(self.conversation.reserve("minne_lar", {"text": "Jag gillar svart kaffe"}))

    def test_tool_refuses_without_authorization(self):
        with TemporaryDirectory() as folder:
            tools = PersonalTools(CalendarStore(Path(folder) / "c.sqlite3"), MemoryStore(Path(folder) / "m.sqlite3"))
            refused = tools.run_sync("minne_lar", {"text": "Jag gillar te", "kategori": "preferens"}, None)
            self.assertEqual(refused["status"], "förtydliga")
            saved = tools.run_sync("minne_lar", {"text": "Jag gillar te", "kategori": "preferens"}, True)
            self.assertEqual(saved["status"], "sparad")
            self.assertTrue(saved["minne"]["automatiskt"])
            sensitive = tools.run_sync("minne_lar", {"text": "Jag tar medicin mot migrän", "kategori": "fakta"}, True)
            self.assertEqual(sensitive["status"], "nekat_känsligt")


class AutoMemoryApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_interface_reads_and_changes_the_setting(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        personal = PersonalTools(CalendarStore(root / "calendar.sqlite3"), MemoryStore(root / "memory.sqlite3"))
        upstream = httpx.AsyncClient()
        self.addAsyncCleanup(upstream.aclose)
        app = create_app(client=upstream, key="test", router=LocalRouter(personal=personal))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8787",
                                     headers={"X-Jarvis-Client": "browser"}) as browser:
            self.assertEqual((await browser.get("/api/memory/settings")).json(), {"auto": True})
            self.assertEqual((await browser.put("/api/memory/settings", json={"auto": False})).json(), {"auto": False})
            self.assertEqual((await browser.get("/api/memory/settings")).json(), {"auto": False})
            self.assertEqual((await browser.put("/api/memory/settings", json={"auto": "kanske"})).status_code, 422)
            personal.run_sync("minne_lar", {"text": "Jag gillar kaffe"}, True)
            last = (await browser.get("/api/memory/settings")).json()["last"]
            self.assertEqual(set(last), {"status", "at"})
            self.assertEqual(last["status"], "av")


if __name__ == "__main__":
    unittest.main()
