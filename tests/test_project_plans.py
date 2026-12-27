"""Plan lifecycle tests use only disposable project databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from jarvis.project_manager import ProjectManager


def example_plan():
    return {
        "description": "En app för att följa träning",
        "goals": ["Enkelt att se tidigare pass"],
        "features": ["Registrera pass", "Visa historik"],
        "technology": [{"name": "SQLite", "reason": "Lokal lagring utan server"}],
        "steps": [{"title": "Första version", "tasks": ["Spara pass", "Testa historik"]}],
        "structure": ["app/", "tests/"],
    }


class ProjectPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manager = ProjectManager(self.root)
        self.manager.create_project("training", "Träning")

    def save(self, changes=None, version=0):
        return self.manager.save_plan("training", changes or example_plan(), version, "Diskussion om planen")

    def test_create_read_and_approve_plan(self):
        draft = self.save()
        self.assertEqual(draft["content"], example_plan())
        self.assertEqual(draft["status"], "draft")
        self.assertIsNone(self.manager.get_plan("training", approved=True))
        approved = self.manager.approve_plan("training", 1, "Användaren godkände version 1")
        self.assertEqual(approved["status"], "approved")
        self.assertIsNotNone(approved["approved_at"])
        restored = ProjectManager(self.root).get_project("training")
        self.assertEqual(restored["approved_plan"], approved)
        self.assertEqual(restored["entries"][-1]["kind"], "decision")
        self.assertIsNone(restored["status"])  # Approval does not claim completed work.

    def test_changes_keep_omitted_fields_and_all_previous_versions(self):
        first = self.save()
        self.manager.approve_plan("training", 1, "Godkänd")
        second = self.save({"description": "Ändrad beskrivning"}, version=1)
        self.assertEqual(second["status"], "draft")
        self.assertEqual(second["content"]["steps"], first["content"]["steps"])
        self.assertEqual(second["content"]["features"], first["content"]["features"])
        # Explicit list replacements affect the new draft, never the approved snapshot.
        self.save({"features": ["En ny idé"]}, version=2)
        self.assertEqual(self.manager.get_plan("training", approved=True)["content"], example_plan())
        self.assertEqual(self.manager.get_plan("training", version=2), second)
        self.manager.approve_plan("training", 3, "Godkänn den nya omfattningen")
        self.assertEqual(self.manager.get_plan("training", version=1)["content"], example_plan())
        history = self.manager.plan_history("training")
        self.assertEqual([p["status"] for p in history], ["approved", "draft", "approved"])
        self.assertTrue(all(p["change_note"] for p in history))

    def test_stale_save_and_approval_leave_memory_unchanged(self):
        self.save()
        self.save({"goals": ["Nytt mål"]}, version=1)
        with self.assertRaises(ValueError):
            self.save({"features": ["Gammal konversation"]}, version=1)
        with self.assertRaises(ValueError):
            self.manager.approve_plan("training", 1, "Godkänn gammal version")
        self.assertEqual(len(self.manager.plan_history("training")), 2)
        self.assertEqual(self.manager.get_project("training")["entries"], [])

    def test_invalid_data_is_not_saved(self):
        invalid_changes = [
            [], {}, {"unknown": "fält"}, {"status": "approved"},
            {"description": None}, {"features": "inte en lista"},
            {"features": [""]}, {"goals": [3]}, {"structure": [None]},
            {"technology": [{"name": "Python"}]},
            {"technology": [{"name": "Python", "reason": " "}]},
            {"steps": [{"title": "Steg", "tasks": []}]},
            {"steps": [{"title": "Steg", "tasks": "Fel typ"}]},
        ]
        for changes in invalid_changes:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.manager.save_plan("training", changes, 0, "Test")
        self.assertEqual(self.manager.plan_history("training"), [])

    def test_incomplete_draft_and_missing_approval_note(self):
        self.save({"description": "En tidig idé"})
        for note in ("", "Godkänn"):
            with self.assertRaises(ValueError):
                self.manager.approve_plan("training", 1, note)
        self.assertEqual(self.manager.get_plan("training")["status"], "draft")
        self.assertEqual(self.manager.get_project("training")["entries"], [])

    def test_approval_cannot_be_duplicated_or_use_implicit_version(self):
        self.save()
        self.manager.approve_plan("training", 1, "Godkänd version 1")
        for version in (1, None, True, 0, "1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.manager.approve_plan("training", version, "Godkänn igen")
        for version in (None, True, 0, "1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.manager.export_plan("training", version)
        self.assertEqual(len(self.manager.get_project("training")["entries"]), 1)

    def test_project_isolation_and_existing_records(self):
        self.manager.create_project("other", "Annat projekt")
        self.manager.save_decision("training", "Befintligt beslut")
        self.manager.update_progress("training", "Befintligt arbete", "pågår")
        self.save()
        self.manager.approve_plan("training", 1, "Godkänd plan")
        self.assertIsNone(self.manager.get_plan("other"))
        self.assertEqual(self.manager.plan_history("other"), [])
        self.assertEqual(self.manager.get_project("other")["entries"], [])
        project = self.manager.get_project("training")
        self.assertEqual(project["status"], "pågår")
        self.assertEqual(project["entries"][0]["text"], "Befintligt beslut")
        self.assertEqual(project["entries"][1]["text"], "Befintligt arbete")

    def test_additive_migration_of_stage_one_database(self):
        directory = self.root / "legacy"
        directory.mkdir()
        with closing(sqlite3.connect(directory / "memory.sqlite3")) as connection:
            with connection:
                connection.execute("CREATE TABLE project (id TEXT PRIMARY KEY, name TEXT, status TEXT, created_at TEXT, updated_at TEXT)")
                connection.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, kind TEXT, text TEXT, created_at TEXT)")
                connection.execute("INSERT INTO project VALUES ('legacy', 'Legacy', 'aktiv', 'before', 'before')")
                connection.execute("INSERT INTO entries VALUES (1, 'decision', 'Behåll beslutet', 'before')")
        project = self.manager.get_project("legacy")
        self.assertEqual(project["updated_at"], "before")
        self.assertEqual(project["entries"][0]["text"], "Behåll beslutet")
        self.assertIsNone(project["plan"])
        self.manager.save_plan("legacy", example_plan(), 0, "Första planen")
        self.assertEqual(self.manager.get_project("legacy")["status"], "aktiv")

    def test_export_requires_approved_explicit_version(self):
        self.save()
        for version in (1, 99):
            with self.assertRaises(ValueError):
                self.manager.export_plan("training", version)
        self.manager.approve_plan("training", 1, "Ja till planen")
        self.save({"features": ["Inte godkänt ännu"]}, version=1)
        brief = self.manager.export_plan("training", 1)
        self.assertIn("Registrera pass", brief)
        self.assertIn("Lokal lagring utan server", brief)
        self.assertIn("- [ ] Testa historik", brief)
        self.assertIn("Plan version: 1", brief)
        self.assertNotIn("Inte godkänt ännu", brief)
        self.assertEqual(self.manager.get_plan("training")["status"], "draft")
        with self.assertRaises(ValueError):
            self.manager.approve_plan("training", 2, " ")

    def test_concurrent_conversations_cannot_save_same_base_version(self):
        self.save()

        def update(goal):
            try:
                ProjectManager(self.root).save_plan("training", {"goals": [goal]}, 1, goal)
                return "saved"
            except ValueError:
                return "stale"

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(update, ["Mål A", "Mål B"]))
        self.assertCountEqual(results, ["saved", "stale"])
        self.assertEqual(len(self.manager.plan_history("training")), 2)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "jarvis", "--data-dir", str(self.root), *args],
            cwd=Path(__file__).resolve().parents[1], capture_output=True,
            text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_cli_plan_lifecycle_in_separate_processes(self):
        plan_file = self.root / "draft.json"
        plan_file.write_text(json.dumps(example_plan(), ensure_ascii=False), encoding="utf-8-sig")
        result = self.cli("plan-save", "training", "--file", str(plan_file), "--expected-version", "0", "--note", "Första planen")
        self.assertEqual(result.returncode, 0, result.stderr)
        draft = json.loads(self.cli("plan", "training").stdout)
        self.assertEqual(draft["content"], example_plan())
        result = self.cli("plan-approve", "training", "--version", "1", "--note", "Godkänd av användaren")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.cli("plan", "training", "--approved").stdout)["status"], "approved")
        result = self.cli("plan-export", "training", "--version", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Träning", result.stdout)
        self.assertEqual(len(json.loads(self.cli("plan-history", "training").stdout)), 1)
        plan_file.write_text('{"description": "Ändrad"}', encoding="utf-8")
        result = self.cli("plan-save", "training", "--file", str(plan_file), "--expected-version", "1", "--note", "Ändring")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.cli("plan", "training", "--version", "1").stdout)["content"], example_plan())

    def test_cli_errors_are_readable_and_do_not_save(self):
        plan_file = self.root / "invalid.json"
        for text in ("{invalid", "[]", '{"features": null}'):
            plan_file.write_text(text, encoding="utf-8")
            result = self.cli("plan-save", "training", "--file", str(plan_file), "--expected-version", "0", "--note", "Test")
            self.assertEqual(result.returncode, 1)
            self.assertIn("error", json.loads(result.stderr))
        result = self.cli("plan-save", "training", "--file", str(self.root / "missing.json"), "--expected-version", "0", "--note", "Test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("error", json.loads(result.stderr))
        self.assertEqual(self.manager.plan_history("training"), [])

    def test_new_idea_draft_is_read_back_without_creating_a_code_project(self):
        # The CLI may run from any working directory where the module is available.
        # Use a disposable directory as a stand-in for Hermes' working directory.
        workspace = self.root / "workspace"
        workspace.mkdir()
        memory = self.root / "memory"
        plan_file = workspace / "local" / "traningsdemo.json"
        plan_file.parent.mkdir()
        known_facts = {"description": "En träningsapp för eget bruk"}
        plan_file.write_text(json.dumps(known_facts), encoding="utf-8")

        def run(*args):
            result = subprocess.run(
                [sys.executable, "-m", "jarvis", "--data-dir", str(memory), *args],
                cwd=workspace, capture_output=True, text=True, encoding="utf-8",
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                     "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        self.assertEqual(run("list"), [])
        run("create", "traningsdemo", "--name", "Träningsdemo")
        self.assertIsNone(run("show", "traningsdemo")["plan"])
        run("plan-save", "traningsdemo", "--file", str(plan_file),
            "--expected-version", "0", "--note", "Enbart kända fakta")
        project = run("show", "traningsdemo")
        plan = run("plan", "traningsdemo", "--version", "1")
        self.assertEqual(project["id"], "traningsdemo")
        self.assertEqual(project["name"], "Träningsdemo")
        self.assertEqual(project["plan"], plan)
        self.assertEqual(plan["status"], "draft")
        self.assertEqual(plan["content"]["description"], known_facts["description"])
        self.assertEqual(plan["content"]["features"], [])
        self.assertIsNone(project["approved_plan"])
        self.assertIsNone(project["status"])
        self.assertEqual(project["entries"], [])
        self.assertEqual(list(workspace.iterdir()), [plan_file.parent])
        self.assertEqual(list(memory.rglob("*")),
                         [memory / "traningsdemo", memory / "traningsdemo" / "memory.sqlite3"])

    def test_markdown_file_is_not_a_saved_project_plan(self):
        # Reproduce the failed approach in a temporary directory only.
        folder = self.root / "Träningsdemo"
        folder.mkdir()
        (folder / "plan.md").write_text("# Ett planutkast", encoding="utf-8")
        self.assertNotIn("traningsdemo", [p["id"] for p in self.manager.list_projects()])
        result = self.cli("show", "traningsdemo")
        self.assertEqual(result.returncode, 1)
        self.assertIn("error", json.loads(result.stderr))
        self.assertFalse((self.root / "traningsdemo").exists())

    def test_complete_skill_json_example_through_cli(self):
        # Execute the documented JSON itself so documentation and validation stay aligned.
        skill = Path(__file__).resolve().parents[1] / "skills" / "jarvis-projects" / "SKILL.md"
        match = re.search(r"```json\n(.*?)\n```", skill.read_text(encoding="utf-8"), re.DOTALL)
        self.assertIsNotNone(match, "The skill must provide a complete plan JSON example")
        content = json.loads(match.group(1))
        plan_file = self.root / "documented-plan.json"
        plan_file.write_text(json.dumps(content), encoding="utf-8")
        result = self.cli("create", "plan-demo", "--name", "Plan demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(json.loads(self.cli("plan", "plan-demo").stdout))
        result = self.cli("plan-save", "plan-demo", "--file", str(plan_file),
                          "--expected-version", "0", "--note", "Initial discussed draft")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("show", "plan-demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        project = json.loads(result.stdout)
        result = self.cli("plan", "plan-demo", "--version", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        first = json.loads(result.stdout)
        self.assertEqual(project["id"], "plan-demo")
        self.assertEqual(project["plan"], first)
        self.assertEqual(first["content"], content)
        self.assertEqual(first["version"], 1)
        self.assertEqual(first["status"], "draft")
        self.assertIsNone(first["approved_at"])
        self.assertIsNone(project["approved_plan"])
        self.assertEqual(project["entries"], [])

        # A guessed field fails without becoming a progress note or a plan version.
        plan_file.write_text('{"tech_stack": ["SQLite"]}', encoding="utf-8")
        result = self.cli("plan-save", "plan-demo", "--file", str(plan_file),
                          "--expected-version", "1", "--note", "Invalid field")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown plan fields", json.loads(result.stderr)["error"])
        self.assertEqual(json.loads(self.cli("show", "plan-demo").stdout)["entries"], [])
        self.assertEqual(len(json.loads(self.cli("plan-history", "plan-demo").stdout)), 1)

        plan_file.write_text('{"description": "A workout tracker with an updated goal"}', encoding="utf-8")
        result = self.cli("plan-save", "plan-demo", "--file", str(plan_file),
                          "--expected-version", "1", "--note", "Revised description")
        self.assertEqual(result.returncode, 0, result.stderr)
        second = json.loads(self.cli("plan", "plan-demo", "--version", "2").stdout)
        self.assertEqual(second["version"], 2)
        self.assertEqual(second["content"]["description"], "A workout tracker with an updated goal")
        self.assertEqual(second["content"]["steps"], content["steps"])
        self.assertEqual(json.loads(self.cli("plan", "plan-demo", "--version", "1").stdout), first)


if __name__ == "__main__":
    unittest.main()
