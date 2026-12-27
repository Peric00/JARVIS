"""What counts as "kör testerna", and what JARVIS says when the run has ended. Only words, no agent is started."""

import unittest

from jarvis.agent_routing import route
from jarvis.check_outcome import check_outcome, failed_tests, fallen
from jarvis.check_request import REPAIR, REPORT, forbids_changes, test_request
from jarvis.local_router import SpokenAgentRequest, agent_work_intent, as_spoken, voice_refusal

PROJECTS = [("nexus", "NEXUS"), ("jarvis", "JARVIS"), ("fueltracker", "FuelTracker"), ("demo", "Demo")]


class TestRequestTests(unittest.TestCase):
    def check(self, expected, sentences):
        for spoken in sentences:
            with self.subTest(spoken=spoken):
                self.assertEqual(test_request(spoken, PROJECTS), expected)
                if expected:
                    self.assertEqual(agent_work_intent(spoken, PROJECTS), "ändra")

    def test_natural_ways_to_ask_for_the_tests(self):
        self.check(REPAIR, (
            "Kör testerna", "Kör testerna i Nexus.", "Testa Nexus", "Kolla så allt funkar i Nexus", "Är testerna gröna?",
            "Är testerna gröna i Nexus?", "Är alla tester godkända?", "Hej Jarvis, kör testerna i Nexus", "Jarvis, testa Nexus",
            "Kan du köra testerna i Nexus?", "Kör testerna, Jarvis", "Kör Nexus-testerna", "Kör alla tester i Fuel Tracker",
            "Kör testerna igen", "Jag vill att du kör testerna i Nexus", "Be Codex köra testerna i Nexus",
            "Codex, kör testerna i Nexus", "Kontrollera att allt i Nexus fungerar", "Funkar allt i Nexus?", "Går testerna igenom?",
            "Kör testarna i Nexus", "Kör testena i Nexus", "Kolla om testerna är gröna", "Kan du testa Nexus åt mig?",
            "Kan du kolla så att allting funkar som det ska i Nexus?"))

    def test_a_lost_first_word_is_still_the_same_request(self):
        # Heard in a real call on 2026-12-25: "Kör testerna." was written down as "testerna".
        self.check(REPAIR, ("testerna", "Testerna.", "testerna i Nexus", "alla testerna i Nexus"))
        self.check(REPORT, ("testerna i Nexus, men ändra inget",))
        self.check(None, ("tester", "rätta testerna i Nexus", "testerna var gröna", "testerna är klara", "inte testerna", "hur gick testerna"))

    def test_repairing_is_the_usual_way_also_when_it_is_said(self):
        self.check(REPAIR, (
            "Kör testerna i Nexus och rätta det som är fel", "Kör testerna i Nexus och rätta bara det som är fel",
            "Kör testerna och fixa felen", "Kör testerna i Nexus och om något faller, rätta det",
            "Kör testerna och berätta hur det gick"))

    def test_only_running_never_changes_anything(self):
        self.check(REPORT, (
            "Bara kör testerna i Nexus", "Kör bara testerna", "Kör testerna i Nexus men ändra inget", "Kör testerna, ändra inget",
            "Kör testerna utan att ändra något", "Kör testerna i Nexus, du ska inte ändra något", "Testa Nexus men rör inte koden",
            "Kör testerna utan ändringar", "Kör testerna och bara rapportera felen", "Kolla bara om testerna är gröna",
            "Gör inga ändringar, kör testerna i Nexus", "Kör testerna och rätta inte felen",
            "Kör testerna i Nexus och säg bara hur det gick"))

    def test_anything_else_follows_the_usual_rules(self):
        self.check(None, (
            "Kör inte testerna i Nexus", "Hur gick testerna i Nexus?", "Codex kör testerna i Nexus", "Han sa kör testerna i Nexus",
            "Kör testerna om du inte har något annat", "Kör testerna i Nexus och pusha", "Kör testerna och publicera",
            "Kör testerna i morgon", "Kör testerna i Nexus och lägg till en knapp", "Skriv tester för menyn i Nexus",
            "Är testerna klara?", "Kör ett hastighetstest", "Kan jag köra testerna?", '"Kör testerna"', "Ta bort testerna i Nexus",
            "Kör testerna i Nexus och rätta knappen", "Kör testerna, rätta felen men ändra inget", "Kör testerna och rätta det inte",
            "Kör testerna på servern", "Starta Nexus", "Kolla Nexus",
            # Without a project "allt" can be the lamps.
            "Kolla så allt funkar", "Testa allt", "Testa lampan", "Testa playstation"))
        for spoken in ("Kör inte testerna i Nexus", "Kör testerna i Nexus och pusha", "Kör testerna och publicera"):
            self.assertIsNone(agent_work_intent(spoken, PROJECTS), spoken)

    def spoken(self, text, project=None, model=None):
        arguments = as_spoken(text, {"projekt": model, "typ": "granska", "agent": "claude", "uppfoljning": True,
                                     "beskrivning": "Kör testerna och rätta det som är fel och pusha"}, PROJECTS, project)
        return arguments, voice_refusal(text, arguments, project, PROJECTS)

    def test_the_users_words_choose_the_project_and_the_model_adds_nothing(self):
        arguments, refusal = self.spoken("Kör testerna i Nexus", model="demo")
        self.assertEqual((arguments["projekt"], arguments["typ"], arguments["agent"], arguments["uppfoljning"], refusal),
                         ("nexus", "ändra", "auto", False, None))
        # "Jarvis" is who the user talks to, not a project.
        self.assertEqual(self.spoken("Jarvis, kör testerna", project="nexus")[0]["projekt"], "nexus")
        self.assertEqual(self.spoken("Är testerna gröna?", project="demo")[0]["projekt"], "demo")
        for spoken in ("Kör testerna", "Testa Nexus och Demo"):  # The model's guess is not enough.
            self.assertIsNotNone(self.spoken(spoken, model="nexus")[1], spoken)

    def test_a_short_answer_names_the_project_and_can_forbid_changes(self):
        request = SpokenAgentRequest(PROJECTS)
        self.assertEqual(request.heard("Hej Jarvis, kör testerna"), "Hej Jarvis, kör testerna")
        self.assertIsNone(request.project)
        self.assertEqual((request.heard("Nexus"), request.project), ("Hej Jarvis, kör testerna", "nexus"))
        request = SpokenAgentRequest(PROJECTS)
        request.heard("Kör testerna")
        self.assertEqual(test_request(request.heard("Nexus, men ändra inget"), PROJECTS), REPORT)
        self.assertEqual(request.project, "nexus")
        request.heard("Kör testerna i Nexus")
        self.assertFalse(request.heard("Nej, ändra inget"))
        self.assertFalse(forbids_changes("Nexus"))

    def test_only_codex_runs_tests(self):
        self.assertEqual(route("testa", "Kör testerna")["steg"], ["codex:testa"])


def ended(status="completed", mode="repair", first=(), **proof):
    proof = {"scope": "projekttest", "status": "passed", **proof}
    return {"status": status, "test_mode": mode, "correction": {"failures": list(first)} if first else None,
            "result": {"verification": proof}, "error": "Okänt."}


class CheckOutcomeTests(unittest.TestCase):
    two = [{"name": "Webbens tester", "tests": 2}]

    def test_the_answers_are_short_and_true(self):
        for task, expected in (
                (ended(), "Alla tester i NEXUS är godkända, inget behövde ändras."),
                (ended(first=self.two), "Två tester föll i NEXUS, Codex har rättat koden och nu är allt grönt."),
                (ended(first=[{"name": "Webbens tester", "tests": 1}]),
                 "Ett test föll i NEXUS, Codex har rättat koden och nu är allt grönt."),
                (ended(first=[{"name": "Webbens bygge", "tests": None}]),
                 "En kontroll föll i NEXUS, Codex har rättat koden och nu är allt grönt."),
                (ended(first=self.two, unchanged=True),
                 "Två tester föll först i NEXUS men gick igenom vid nästa körning. Inget är ändrat."),
                (ended(mode="report", status="completed", failures=self.two, **{"exit_code": 1}) |
                 {"result": {"verification": {"scope": "projekttest", "status": "failed", "failures": self.two}}},
                 "Två tester föll i NEXUS. Inget är ändrat.")):
            with self.subTest(expected=expected):
                self.assertEqual(check_outcome("NEXUS", task), expected)
        still = ended("failed", first=self.two)
        still["result"]["verification"].update(status="failed", failures=self.two)
        self.assertIn("Två tester faller fortfarande i NEXUS", check_outcome("NEXUS", still))
        self.assertIn("inget är sparat i Git", check_outcome("NEXUS", still))
        stopped = {"status": "failed", "result": {"verification": {"status": "blocked"}}, "error": "Sandlådan startade inte."}
        self.assertEqual(check_outcome("NEXUS", stopped), "Testerna i NEXUS kunde inte slutföras. Sandlådan startade inte.")

    def test_a_failed_repair_always_has_its_reason(self):
        """Seen 2026-12-25: Codex explained why it could not repair, but JARVIS only said that it could not finish."""
        stuck = {"summary": "Två tester kräver olika svar: test/kampanj.test.js vill ha 80 kronor och rabatt.test.js 90 kronor.",
                 "outcome": "blocked", "tests_status": "failed"}
        gave_up = ended("failed", first=self.two)
        gave_up["result"] = {**stuck, "verification": {"status": "not_run", "corrected": True}}
        self.assertEqual(check_outcome("NEXUS", gave_up),
                         "Två tester föll i NEXUS och Codex kunde inte rätta felen, så inget är sparat i Git. Codex säger: "
                         "Två tester kräver olika svar: ett test vill ha 80 kronor och ett test 90 kronor.")
        one = [{"name": "Webbens tester", "tests": 1}]
        tried = ended("failed", first=one, failures=one)
        tried["result"]["verification"]["status"] = "failed"
        tried["result"].update(stuck, outcome="completed")
        self.assertIn("Ett test faller fortfarande i NEXUS", check_outcome("NEXUS", tried))
        self.assertIn("Codex säger: Två tester kräver olika svar", check_outcome("NEXUS", tried))
        tried["result"]["tests_status"] = "passed"  # Codex claims that it works. That is no explanation.
        self.assertNotIn("Codex säger", check_outcome("NEXUS", tried))
        crashed = {"status": "failed", "correction": {"failures": one}, "result": None,
                   "error": "Codex exceeded the one-hour limit"}
        self.assertEqual(check_outcome("NEXUS", crashed), "Ett test föll i NEXUS och rättningen blev inte klar. "
                                                          "Codex blev inte klar inom en timme.")

    def test_without_own_checks_it_is_codex_word(self):
        task = {"status": "completed", "result": {"tests_status": "passed", "verification": {"scope": "grundkontroll"}}}
        self.assertEqual(check_outcome("Demo", task), "Codex säger att testerna i Demo är godkända, inget behövde ändras.")
        task["result"]["tests_status"] = "failed"
        self.assertIn("Codex säger att tester faller i Demo", check_outcome("Demo", task))

    def test_failed_tests_are_counted_from_the_runner_or_not_at_all(self):
        for output, expected in (("\x1b[2m      Tests \x1b[22m \x1b[31m2 failed\x1b[39m | 49 passed (51)", 2),
                                 (" Test Files  1 failed | 8 passed (9)\n      Tests  3 failed | 40 passed (43)", 3),
                                 ("Tests:       1 failed, 9 passed, 10 total", 1), ("# fail 4", 4), ("  2 failed\n  8 passed", 2),
                                 ("src/a.ts(3,1): error TS2304: Cannot find name", None), ("", None), ("# fail 0", None)):
            with self.subTest(output=output):
                self.assertEqual(failed_tests(output), expected)
        # One part without a number: whole checks are counted instead of a made-up sum.
        self.assertEqual(fallen([{"tests": 2}, {"tests": None}]), ("Två kontroller", "felen"))
        self.assertEqual(fallen([{"tests": 20}])[0], "20 tester")


if __name__ == "__main__":
    unittest.main()
