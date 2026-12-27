import unittest

from jarvis.plain_text import DETAILS, short_summary, without_code


class PlainTextTests(unittest.TestCase):
    def test_code_diffs_and_logs_never_reach_the_conversation(self):
        for raw in ("```python\nprint('x')\n```", "~~~\nnpm run build\n~~~", "```js\nconst a = 1;",
                    "diff --git a/a.py b/a.py\nindex 1234567..89abcde 100644\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y",
                    "Traceback (most recent call last):\n  File \"a.py\", line 3, in <module>\nValueError: fel",
                    "2026-12-25 09:02:29 ERROR kunde inte starta\n[INFO] klar", "const total = items.map((i) => i.price);",
                    "import os\nfrom pathlib import Path", "def spara(namn):\n    return namn", '{"status": "failed"}',
                    "Första instruktionen:\nYou are an independent, read-only reviewer.\ndiff --git a/a b/a"):
            with self.subTest(raw=raw):
                clean = without_code(f"Menyn är rättad.\n{raw}")
                self.assertEqual(clean, f"Menyn är rättad.\n{DETAILS}")
                self.assertEqual(without_code(raw), DETAILS)

    def test_ordinary_answers_are_untouched(self):
        for text in ("Jag har rättat menyn och kört testerna. Allt är godkänt.", "PS5 är på.",
                     "Tre saker:\n- Mjölk\n- Bröd\n- Ägg", "Klockan är 09:05.", "Tanka 40 liter för 700 kr.",
                     "Import av bilen kostar 700 kr.", "För att spara: tryck på knappen (den blå).", "1. Öppna appen\n2. Tryck på Starta", "", "Hej!"):
            with self.subTest(text=text):
                self.assertEqual(without_code(text), text)

    def test_the_text_after_a_diff_is_kept(self):
        text = "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-x\n+y\n\nNu fungerar menyn."
        self.assertEqual(without_code(text), f"Nu fungerar menyn.\n{DETAILS}")

    def test_a_short_summary_has_no_paths_and_a_limit(self):
        summary = short_summary("Rättade felet i /srv/jarvis/NEXUS/web/app.js. " + "Allt fungerar nu. " * 60)
        self.assertNotIn("/srv", summary)
        self.assertLessEqual(len(summary), 301)
        self.assertNotIn("\n", summary)
        self.assertEqual(short_summary("test/kampanj.test.js och rabatt.spec.ts kräver olika svar."),
                         "ett test och ett test kräver olika svar.")


if __name__ == "__main__":
    unittest.main()
