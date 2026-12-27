import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from jarvis.project_manager import ProjectManager


class ProjectManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = ProjectManager(self.temp.name)

    def test_defaults_are_unknown_and_initialization_preserves_updates(self):
        projects = self.manager.initialize_defaults()
        self.assertEqual({p["id"] for p in projects}, {"studyspot", "nexus", "jarvis"})
        self.assertTrue(all(p["status"] is None and p["entries"] == [] for p in projects))
        self.manager.update_progress("nexus", "Krav diskuterade", "planering")
        self.manager.initialize_defaults()
        self.assertEqual(self.manager.get_project("nexus")["status"], "planering")

    def test_memory_survives_new_manager_and_is_isolated(self):
        self.manager.initialize_defaults()
        self.manager.update_progress("studyspot", "En prototyp har granskats", "pågår")
        self.manager.save_decision("studyspot", "Nästa steg är användartest")
        restored = ProjectManager(self.temp.name)
        project = restored.get_project("studyspot")
        self.assertEqual(project["status"], "pågår")
        self.assertEqual([e["kind"] for e in project["entries"]], ["progress", "decision"])
        self.assertEqual(project["entries"][1]["text"], "Nästa steg är användartest")
        self.assertEqual(restored.get_project("nexus")["entries"], [])

    def test_duplicate_does_not_overwrite(self):
        self.manager.create_project("demo", "Demo")
        self.manager.save_decision("demo", "Behåll detta")
        with self.assertRaises(ValueError):
            self.manager.create_project("demo", "Annat namn")
        self.assertEqual(self.manager.get_project("demo")["name"], "Demo")
        self.assertEqual(len(self.manager.get_project("demo")["entries"]), 1)

    def test_invalid_paths_missing_projects_and_empty_text(self):
        for project_id in ("../outside", "", "Demo", "a/b", "C:\\outside", "a" * 65):
            with self.subTest(project_id=project_id), self.assertRaises(ValueError):
                self.manager.create_project(project_id, "Demo")
        with self.assertRaises(ValueError):
            self.manager.get_project("missing")
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])
        self.manager.create_project("demo", "Demo")
        for text, status in ((" ", None), ("Anteckning", " ")):
            with self.assertRaises(ValueError):
                self.manager.update_progress("demo", text, status)
        self.assertEqual(self.manager.get_project("demo")["entries"], [])

    def test_parameterized_text_and_progress_without_status(self):
        text = "'); DROP TABLE project; --"
        self.manager.create_project("demo", "Demo")
        self.manager.update_progress("demo", "Start", "pågår")
        self.manager.update_progress("demo", text)
        project = self.manager.get_project("demo")
        self.assertEqual(project["status"], "pågår")
        self.assertEqual(project["entries"][-1]["text"], text)

    def test_data_directory_precedence(self):
        with patch.dict(os.environ, {"JARVIS_DATA_DIR": str(Path(self.temp.name) / "environment")}):
            self.assertEqual(ProjectManager().data_dir, Path(self.temp.name) / "environment")
            self.assertEqual(ProjectManager(self.temp.name).data_dir, Path(self.temp.name))

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "jarvis", "--data-dir", self.temp.name, *args],
            cwd=Path(__file__).resolve().parents[1], capture_output=True,
            text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_cli_persistence_across_processes_and_errors(self):
        result = self.cli("create", "demo", "--name", "Demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("progress", "demo", "--text", "Testat", "--status", "klart")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("decision", "demo", "--text", "Spara beslut")
        self.assertEqual(result.returncode, 0, result.stderr)
        project = json.loads(self.cli("show", "demo").stdout)
        self.assertEqual(project["status"], "klart")
        self.assertEqual(len(project["entries"]), 2)
        result = self.cli("show", "missing")
        self.assertEqual(result.returncode, 1)
        self.assertIn("error", json.loads(result.stderr))


if __name__ == "__main__":
    unittest.main()
