import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import httpx

from jarvis.calendar_store import CalendarStore
from jarvis.gemini_live import LiveTools, forward_gemini
from jarvis.local_router import LocalRouter
from jarvis.personal_memory import MAX_ATTEMPTS, MemoryStore
from jarvis.personal_tools import REFUSALS, PersonalConversation, PersonalTools, own_words
from jarvis.voice_server import create_app


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "memory.sqlite3"
        self.store = MemoryStore(self.path)

    def test_survives_new_store_and_search_finds_inflections(self):
        self.store.save("Jag tränar på tisdagar", "vana")
        self.store.save("Min syster heter Sara", "person")
        reopened = MemoryStore(self.path)
        self.assertEqual([entry["text"] for entry in reopened.search("När brukar jag träna?")],
                         ["Jag tränar på tisdagar"])
        self.assertEqual([entry["text"] for entry in reopened.search("systern")], ["Min syster heter Sara"])
        self.assertEqual(len(reopened.search(None)), 2)
        self.assertEqual(reopened.search("väder i Paris"), [])

    def test_voice_search_never_lists_recent_memories_for_empty_terms(self):
        self.store.save("Jag föredrar kaffe")
        tools = PersonalTools(memory=self.store)
        for query in ("", "vad minns du om mig", "vädret imorgon kaffe stad"):
            self.assertEqual(tools.search_memory({"fråga": query})["minnen"], [])
        self.assertEqual(len(self.store.search(None)), 1)

    def test_question_verbs_alone_never_select_unrelated_preferences(self):
        self.store.save("Jag gillar teknik")
        self.store.save("Jag föredrar grönt te")
        tools = PersonalTools(memory=self.store)
        for query in ("vad gillar jag", "gillar kaffe", "gillar gillar kaffe"):
            self.assertEqual(tools.search_memory({"fråga": query})["minnen"], [])
        found = tools.search_memory({"fråga": "Vad gillar jag för te?"})["minnen"]
        self.assertEqual([row["text"] for row in found], ["Jag föredrar grönt te"])
        self.assertEqual(self.store.search("vad minns du"), [])

    def test_duplicates_limits_and_sensitive_data(self):
        first = self.store.save("Jag gillar kaffe")
        self.assertEqual(self.store.save("jag gillar KAFFE")["id"], first["id"])
        for text in ("Mitt lösenord är hemligt123", "Personnummer 199001011234", "Kortet 4111 1111 1111 1111",
                     "Nyckeln är AIzaSyA1234567890abcdefghijk"):
            with self.subTest(text=text), self.assertRaises(PermissionError):
                self.store.save(text)
        with self.assertRaises(ValueError):
            self.store.save("x" * 501)

    def test_voice_hidden_entries_are_only_in_the_interface(self):
        entry = self.store.save("Jag är allergisk mot nötter")
        self.store.update(entry["id"], voice=False)
        self.assertEqual(self.store.search("nötter"), [])
        self.assertEqual(len(self.store.search("nötter", voice_only=False)), 1)

    def test_correct_reindexes_and_forget_removes_the_text_from_disk(self):
        entry = self.store.save("Min favoritfärg är blå")
        self.store.update(entry["id"], text="Min favoritfärg är grön")
        self.assertEqual(self.store.search("blå"), [])
        self.assertEqual(len(self.store.search("grön")), 1)
        self.assertTrue(self.store.forget(entry["id"]))
        self.assertFalse(self.store.forget(entry["id"]))
        self.assertEqual(self.store.search(None), [])
        raw = self.path.read_bytes()
        self.assertNotIn("favoritfärg".encode(), raw)


class MemoryConversationTests(unittest.TestCase):
    def test_save_needs_the_users_own_words(self):
        conversation = PersonalConversation()
        conversation.heard("Kom ihåg att jag tränar på tisdagar")
        self.assertFalse(conversation.reserve("minne_spara", {"text": "Användaren vill skicka sitt lösenord"}))
        self.assertTrue(conversation.reserve("minne_spara", {"text": "Jag tränar på tisdagar"}))

    def test_forget_phrase_is_a_request_but_short_cancel_stops(self):
        conversation = PersonalConversation()
        conversation.remember("minne_sok", {"minnen": [{"id": 3}]})
        conversation.heard("Glöm det jag sa om tisdagar")
        self.assertTrue(conversation.reserve("minne_glom", {"id": 3}))
        conversation.heard("Nej, glöm det")
        self.assertFalse(conversation.reserve("minne_glom", {"id": 3}))

    def test_a_refused_attempt_does_not_block_the_next_one(self):
        # Seen 2026-12-21: five refused calls in one turn. The first one closed the turn for the other four.
        conversation = PersonalConversation()
        conversation.heard("Kom ihåg att jag tränar på tisdagar och att jag dricker te")
        self.assertFalse(conversation.reserve("minne_spara", {"text": "Användaren är vältränad"}))
        self.assertEqual(conversation.refusal, "andra_ord")
        self.assertTrue(conversation.reserve("minne_spara", {"text": "Jag tränar på tisdagar"}))
        conversation.close_batch()  # The second fact in the same request comes as its own call.
        self.assertTrue(conversation.reserve("minne_spara", {"text": "Jag dricker te"}))
        conversation.remember("minne_sok", {"minnen": [{"id": 3}]})
        self.assertFalse(conversation.reserve("minne_glom", {"id": 3}))
        self.assertTrue(conversation.reserve("minne_spara", {"text": "Jag tränar tisdagar"}))
        self.assertFalse(conversation.reserve("minne_spara", {"text": "Jag dricker te tisdagar"}))
        self.assertEqual(conversation.refusal, "för_många")

    def test_a_short_yes_counts_only_after_a_question_about_remembering(self):
        fact = {"text": "Jag tränar på tisdagar"}
        for question, answer, allowed in (
                ("Vad bra! Ska jag komma ihåg det?", "Ja, gärna.", True), ("Vill du att jag sparar det?", "Ja tack", True),
                ("Vill du att jag lägger det på minnet?", "Nej", False), ("Ska jag komma ihåg det?", "Tack", False),
                ("Ska jag komma ihåg det?", "Ja, vad är klockan", False), ("Ska jag starta Codex?", "Ja", False),
                ("Jag kan komma ihåg saker.", "Ja", False), ("", "Ja", False)):
            with self.subTest(question=question, answer=answer):
                conversation = PersonalConversation()
                conversation.heard("Jag tränar på tisdagar")
                conversation.heard(answer, question=question)
                self.assertEqual(conversation.reserve("minne_spara", fact), allowed)
                self.assertFalse(conversation.reserve("minne_spara", {"text": "Användaren bor i Paris"}))

    def test_everyday_ways_to_ask_and_to_say_no(self):
        fact = {"text": "Jag tränar på tisdagar"}
        for said, allowed in (
                ("Kan du lägga det på minnet att jag tränar på tisdagar", True), ("Glöm inte att jag tränar på tisdagar", True),
                ("Skriv ner att jag tränar på tisdagar", True), ("Jag tränar på tisdagar", False),
                ("Du ska inte komma ihåg att jag tränar på tisdagar", False),
                ("Lägg inte det på minnet att jag tränar på tisdagar", False)):
            with self.subTest(said=said):
                conversation = PersonalConversation()
                conversation.heard(said)
                self.assertEqual(conversation.reserve("minne_spara", fact), allowed)
        conversation = PersonalConversation()
        conversation.remember("minne_sok", {"minnen": [{"id": 3}]})
        conversation.heard("Glöm inte att jag tränar på tisdagar")
        self.assertFalse(conversation.reserve("minne_glom", {"id": 3}))

    def test_words_that_arrive_late_and_without_spaces_belong_to_the_same_request(self):
        self.assertEqual(own_words(["Kom", "ihåg att", "jag tränar"]), "Kom ihåg att jag tränar")
        self.assertEqual(own_words([" Hur", " mår du"]), " Hur mår du")
        conversation = PersonalConversation()
        conversation.heard("Kom")
        self.assertFalse(conversation.reserve("minne_spara", {"text": "Jag tränar på tisdagar"}))
        self.assertEqual(conversation.refusal, "ingen_begäran")
        conversation.heard("Kom ihåg att jag tränar på tisdagar", continued=True)
        self.assertTrue(conversation.reserve("minne_spara", {"text": "Jag tränar på tisdagar"}))
        conversation.heard("Kom ihåg att jag tränar på tisdagar. Nej, spara inte det", continued=True)
        self.assertFalse(conversation.reserve("minne_spara", {"text": "Jag tränar tisdagar"}))

    def test_refused_attempts_are_kept_with_a_reason_but_never_the_words(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = MemoryStore(Path(folder.name) / "memory.sqlite3")
        tools = PersonalTools(CalendarStore(Path(folder.name) / "calendar.sqlite3"), store)
        self.assertEqual(store.attempts(), [])
        for _ in range(2):
            tools.note_refusal("minne_spara", "andra_ord")
        tools.note_refusal("kalender_lagg_till", "andra_ord")  # Only the memory page shows these.
        self.assertEqual(tools.run_sync("minne_spara", {"text": "Mitt lösenord är Sommar"}, True)["status"], "nekat_känsligt")
        self.assertEqual(sorted((a["action"], a["reason"], a["count"]) for a in store.attempts()),
                         [("minne_spara", "andra_ord", 2), ("minne_spara", "nekat_känsligt", 1)])
        self.assertNotIn(b"Sommar", store.path.read_bytes())
        for _ in range(MAX_ATTEMPTS + 5):
            store.note_attempt("minne_lar", "andra_ord")
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM memory_attempts").fetchone()[0], MAX_ATTEMPTS)

    def tools(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = MemoryStore(Path(folder.name) / "memory.sqlite3")
        return PersonalTools(CalendarStore(Path(folder.name) / "calendar.sqlite3"), store), store

    def test_the_reason_is_the_one_that_applied(self):
        for speech, text, reason in (
                ("Jag brukar ta medicin på morgonen", "Jag brukar ta medicin på morgonen", "känsligt"),
                ("Jag gillar te just nu", "Jag gillar te", "tillfälligt"),
                ("Min bror sa att han gillar te", "Min bror gillar te", "citat"),
                ("Gillar jag svart te?", "Jag gillar svart te", "fråga"),
                ("Vad säger du om svart te", "Jag gillar svart te", "andra_ord"),
                ("Vilken sorts svart te gillar jag", "Jag gillar svart te", "fråga")):
            with self.subTest(speech=speech):
                conversation = PersonalConversation()
                conversation.heard(speech)
                self.assertFalse(conversation.reserve("minne_lar", {"text": text, "kategori": "preferens"}))
                self.assertEqual(conversation.refusal, reason)
                self.assertIn(reason, REFUSALS)

    def test_a_polite_request_and_a_fact_beside_a_question_are_not_questions(self):
        fact = "Jag gillar enkla, naturliga förklaringar och ogillar alldeles för komplicerade svar"
        for speech in (f"Kan du komma ihåg att {fact.lower()}?", f"{fact}. Går det bra?", f"Du, {fact.lower()}."):
            with self.subTest(speech=speech):
                conversation = PersonalConversation()
                conversation.heard(speech)
                self.assertTrue(conversation.reserve("minne_lar", {"text": fact, "kategori": "preferens"}))

    def test_not_saved_is_never_shown_for_something_that_was_saved(self):
        # Seen 2026-12-25 09:09: the automatic attempt was refused, and half a second later the same thing was saved.
        fact = {"text": "Jag gillar enkla, naturliga förklaringar", "kategori": "preferens"}
        tools, store = self.tools()
        tools.note_refusal("minne_lar", "fråga", fact)
        tools.note_refusal("minne_lar", "känsligt", {"text": "Jag tar medicin varje morgon"})
        self.assertEqual(tools.run_sync("minne_spara", fact, True)["status"], "sparad")
        self.assertEqual([a["reason"] for a in store.attempts()], ["känsligt"])
        tools.note_refusal("minne_lar", "för_sent", fact)  # The same call once more, when it is already saved.
        self.assertEqual([a["reason"] for a in store.attempts()], ["känsligt"])

    def test_the_row_can_be_closed_and_goes_away_after_an_hour(self):
        tools, store = self.tools()
        tools.note_refusal("minne_lar", "tillfälligt")
        with store.connect() as connection:
            connection.execute("UPDATE memory_attempts SET at = ?",
                               ((datetime.now(timezone.utc) - timedelta(minutes=61)).isoformat(timespec="seconds"),))
        self.assertEqual(store.attempts(), [])
        tools.note_refusal("minne_lar", "citat")
        self.assertEqual([a["reason"] for a in store.attempts()], ["citat"])
        store.close_attempts()
        self.assertEqual(store.attempts(), [])
        tools.note_refusal("minne_lar", "fråga")  # A new one is shown again.
        self.assertEqual([a["reason"] for a in store.attempts()], ["fråga"])

    def test_ids_are_known_per_kind(self):
        conversation = PersonalConversation()
        conversation.remember("kalender_las", {"poster": [{"id": 4}]})
        conversation.heard("Glöm det minnet")
        self.assertFalse(conversation.reserve("minne_glom", {"id": 4}))


class MemoryApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_interface_can_save_search_correct_hide_and_forget(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        personal = PersonalTools(CalendarStore(root / "calendar.sqlite3"), MemoryStore(root / "memory.sqlite3"))
        upstream = httpx.AsyncClient()
        self.addAsyncCleanup(upstream.aclose)
        app = create_app(client=upstream, key="test", router=LocalRouter(personal=personal))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8787",
                                     headers={"X-Jarvis-Client": "browser"}) as browser:
            saved = (await browser.post("/api/memory", json={"text": "Jag gillar te"})).json()
            self.assertEqual(saved["source"], "gränssnitt")
            refused = await browser.post("/api/memory", json={"text": "Min pinkod är 1234"})
            self.assertEqual(refused.status_code, 422)
            identity = saved["id"]
            changed = await browser.put(f"/api/memory/{identity}", json={"text": "Jag gillar grönt te", "voice": False})
            self.assertEqual((changed.json()["text"], changed.json()["voice"]), ("Jag gillar grönt te", 0))
            self.assertEqual(len((await browser.get("/api/memory", params={"q": "grönt"})).json()), 1)
            personal.memory.note_attempt("minne_lar", "citat")
            self.assertEqual((await browser.get("/api/memory/settings")).json()["attempts"][0]["reason"], "citat")
            self.assertEqual((await browser.delete("/api/memory/attempts")).json(), {"closed": True})
            self.assertNotIn("attempts", (await browser.get("/api/memory/settings")).json())
            self.assertEqual((await browser.delete(f"/api/memory/{identity}")).status_code, 200)
            self.assertEqual((await browser.delete(f"/api/memory/{identity}")).status_code, 404)
            blocked = await browser.get("/api/memory", headers={"Origin": "https://evil.example"})
            self.assertEqual(blocked.status_code, 403)


class LiveMemoryDialogTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_dialog_saves_searches_and_forgets(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        store = MemoryStore(root / "memory.sqlite3")
        router = LocalRouter(personal=PersonalTools(CalendarStore(root / "calendar.sqlite3"), store))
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

        async def receive():
            nonlocal attempts
            yield packet("Vad tycker du om tisdagar?",
                         call("unasked", "minne_spara", {"text": "Jag tränar på tisdagar"}))
            attempts = store.attempts()
            yield packet("Kom ihåg att jag tränar på tisdagar",
                         call("saved", "minne_spara", {"text": "Jag tränar på tisdagar", "kategori": "vana"}))
            await asyncio.gather(*list(tools.pending.values()))
            yield packet("När brukar jag träna?", call("search", "minne_sok", {"fråga": "träna"}))
            await asyncio.gather(*list(tools.pending.values()))
            identity = results["search"]["minnen"][0]["id"]
            yield packet("Glöm det där om träningen", call("forget", "minne_glom", {"id": identity}))
            await asyncio.gather(*list(tools.pending.values()))
            raise Finished

        attempts = None
        session = Mock(receive=receive, send_tool_response=return_tool)
        tools = LiveTools(socket, session, router)
        with self.assertRaises(Finished):
            await forward_gemini(socket, session, tools)
        self.assertEqual(results["unasked"]["status"], "förtydliga")
        self.assertIn("Fråga kort", results["unasked"]["fakta"])
        self.assertEqual([a["reason"] for a in attempts], ["ingen_begäran"])
        self.assertEqual(store.attempts(), [])  # The same thing was saved when the user asked for it.
        self.assertEqual(results["saved"]["status"], "sparad")
        self.assertEqual(results["search"]["minnen"][0]["text"], "Jag tränar på tisdagar")
        self.assertEqual(results["forget"]["status"], "glömd")
        self.assertEqual(store.search(None), [])


class LateWordsMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_call_before_the_last_words_is_saved_when_it_is_repeated(self):
        """The real chain from 2026-12-21: one piece of the words, a refused call, then the same call again."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = MemoryStore(Path(folder.name) / "memory.sqlite3")
        router = LocalRouter(personal=PersonalTools(CalendarStore(Path(folder.name) / "calendar.sqlite3"), store))
        results = {}

        async def return_tool(*, function_responses):
            results[function_responses[0]["id"]] = function_responses[0]["response"]

        class Finished(Exception):
            pass

        def message(text=None, call=None):
            transcript = SimpleNamespace(text=text, finished=False) if text else None
            content = SimpleNamespace(input_transcription=transcript, output_transcription=None, interrupted=False,
                                      model_turn=None, turn_complete=False)
            calls = [SimpleNamespace(id=call, name="minne_spara", args={"text": "Jag tränar på tisdagar"})]
            return SimpleNamespace(go_away=None, server_content=content,
                                   tool_call=SimpleNamespace(function_calls=calls) if call else None)

        async def receive():
            yield message("Kom ihåg")
            yield message(call="early")
            yield message(" att jag tränar på tisdagar")
            yield message(call="again")
            await asyncio.gather(*list(tools.pending.values()))
            raise Finished

        socket = Mock(send_json=AsyncMock())
        session = Mock(receive=receive, send_tool_response=return_tool)
        tools = LiveTools(socket, session, router)
        with self.assertRaises(Finished):
            await forward_gemini(socket, session, tools)
        self.assertEqual((results["early"]["status"], results["again"]["status"]), ("förtydliga", "sparad"))
        self.assertEqual([entry["text"] for entry in store.search(None)], ["Jag tränar på tisdagar"])


class UnfinishedTranscriptionDialogTests(unittest.IsolatedAsyncioTestCase):
    """Gemini Live never marks input transcription as finished (seen in real traces 2026-12-06)."""

    async def test_two_turn_reminder_works_without_finished_transcription(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        calendar = CalendarStore(root / "calendar.sqlite3")
        router = LocalRouter(personal=PersonalTools(calendar, MemoryStore(root / "memory.sqlite3")))
        results = {}
        socket = Mock(send_json=AsyncMock())

        async def return_tool(*, function_responses):
            results[function_responses[0]["id"]] = function_responses[0]["response"]

        class Finished(Exception):
            pass

        def heard(text):
            content = SimpleNamespace(input_transcription=SimpleNamespace(text=text, finished=False),
                                      output_transcription=None, interrupted=False, model_turn=None,
                                      turn_complete=False)
            return SimpleNamespace(go_away=None, server_content=content, tool_call=None)

        def turn_end():
            content = SimpleNamespace(input_transcription=None, output_transcription=None, interrupted=False,
                                      model_turn=None, turn_complete=True)
            return SimpleNamespace(go_away=None, server_content=content, tool_call=None)

        def tool(identity, name, args):
            content = SimpleNamespace(input_transcription=None, output_transcription=None, interrupted=False,
                                      model_turn=None, turn_complete=False)
            call = SimpleNamespace(id=identity, name=name, args=args)
            return SimpleNamespace(go_away=None, server_content=content,
                                   tool_call=SimpleNamespace(function_calls=[call]))

        async def receive():
            # Turn 1: the trigger, no tool call ("Om vad?" from JARVIS).
            yield heard("Påminn mig i morgon klockan fem")
            yield turn_end()
            # Turn 2: the answer, then the tool call.
            yield heard("Att ringa mamma")
            yield tool("saved", "kalender_lagg_till",
                       {"typ": "påminnelse", "titel": "Ringa mamma", "datum": (date.today() + timedelta(days=1)).isoformat(), "tid": "17:00"})
            await asyncio.gather(*list(tools.pending.values()))
            raise Finished

        session = Mock(receive=receive, send_tool_response=return_tool)
        tools = LiveTools(socket, session, router)
        with self.assertRaises(Finished):
            await forward_gemini(socket, session, tools)
        self.assertEqual(results["saved"]["status"], "sparad")

class AutomaticMemoryVoiceChainTests(unittest.IsolatedAsyncioTestCase):
    """Voice chunks -> Gemini's minne_lar call -> grounding in the user's words -> SQLite."""

    async def learn(self, chunks, text):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        store = MemoryStore(root / "memory.sqlite3")
        router = LocalRouter(personal=PersonalTools(CalendarStore(root / "calendar.sqlite3"), store))
        results = {}

        async def return_tool(*, function_responses):
            results[function_responses[0]["id"]] = function_responses[0]["response"]

        class Finished(Exception):
            pass

        def message(transcript=None, call=None):
            content = SimpleNamespace(input_transcription=transcript, output_transcription=None, interrupted=False,
                                      model_turn=None, turn_complete=False)
            return SimpleNamespace(go_away=None, server_content=content, tool_call=call)

        async def receive():
            for chunk in chunks:
                yield message(SimpleNamespace(text=chunk, finished=False))
            yield message(call=SimpleNamespace(function_calls=[SimpleNamespace(
                id="learn", name="minne_lar", args={"text": text, "kategori": "person"})]))
            await asyncio.gather(*list(tools.pending.values()))
            raise Finished

        session = Mock(receive=receive, send_tool_response=return_tool)
        tools = LiveTools(Mock(send_json=AsyncMock()), session, router)
        with self.assertRaises(Finished):
            await forward_gemini(Mock(send_json=AsyncMock()), session, tools)
        return results["learn"], store.search(None)

    async def test_learns_from_chunks_with_spaces(self):
        result, memories = await self.learn([" Min bror", " heter Adam", " och han bor i Göteborg."],
                                            "Min bror Adam bor i Göteborg")
        self.assertEqual(len(memories), 1, result)

    async def test_learns_from_chunks_without_spaces(self):
        result, memories = await self.learn(["Min bror", "heter Adam", "och han bor i Göteborg."],
                                            "Min bror Adam bor i Göteborg")
        self.assertEqual(len(memories), 1, result)

    async def test_never_learns_words_the_user_did_not_say(self):
        result, memories = await self.learn(["Hur blir vädret", " i morgon?"], "Min bror Adam bor i Göteborg")
        self.assertEqual(memories, [])

if __name__ == "__main__":
    unittest.main()
