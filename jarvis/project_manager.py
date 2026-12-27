"""Small persistent project register using Python's built-in SQLite support."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3


DEFAULT_PROJECTS = {"studyspot": "StudySpot", "nexus": "NEXUS", "jarvis": "JARVIS"}
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "projects"


# What "Godkänn löpande utveckling" approves. The limits are enforced in code and repeated for the agents.
DEVELOPMENT_PLAN = {
    "description": "Löpande utveckling på användarens uttryckliga begäran, i projektets arbetskopia hos JARVIS. "
                   "Befintlig funktion, design och arkitektur bevaras. Bara lokala commits: ingen push, publicering "
                   "eller driftsättning, inga hemligheter och inga ändringar av firmware eller molnkonfiguration.",
    "goals": ["Utföra de avgränsade ändringar, felsökningar och granskningar som användaren ber om"],
    "features": ["Felrättningar, förbättringar och mindre funktioner som användaren beskriver"],
    "technology": [{"name": "Projektets befintliga teknik", "reason": "Arkitekturen och beroendena återanvänds"}],
    "steps": [{"title": "Varje uppdrag", "tasks": ["Följ projektets AGENTS.md", "Gör bara det som begärts",
                                                  "Kör projektets relevanta tester och redovisa resultatet"]}],
    "structure": [],
}


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def require_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Text must not be empty")
    return value.strip()


class ProjectManager:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir or os.environ.get("JARVIS_DATA_DIR") or DEFAULT_DATA_DIR)

    def _path(self, project_id):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project_id):
            raise ValueError("Project ID must contain 1-64 lowercase letters, digits or hyphens")
        path = self.data_dir / project_id / "memory.sqlite3"
        # Do not follow a project-directory symlink outside the memory root.
        if not path.resolve().is_relative_to(self.data_dir.resolve()):
            raise ValueError("Project path must stay inside the memory directory")
        return path

    @contextmanager
    def _connect(self, project_id):
        path = self._path(project_id)
        if not path.is_file():
            raise ValueError(f"Unknown project: {project_id}")
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                # Additive migration: existing project records and entries are untouched.
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS plans (
                        version INTEGER PRIMARY KEY,
                        content TEXT NOT NULL,
                        status TEXT NOT NULL,
                        change_note TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        approved_at TEXT,
                        approval_note TEXT
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS coding_tasks (
                        id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        details TEXT NOT NULL
                    )
                """)
                yield connection
        finally:
            connection.close()

    def create_project(self, project_id, name):
        name = require_text(name)
        path = self._path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        try:
            with connection:
                connection.execute("CREATE TABLE IF NOT EXISTS project (id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
                connection.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL)")
                now = timestamp()
                connection.execute("INSERT INTO project VALUES (?, ?, NULL, ?, ?)", (project_id, name, now, now))
        except sqlite3.IntegrityError as error:
            raise ValueError(f"Project already exists: {project_id}") from error
        finally:
            connection.close()
        return self.get_project(project_id)

    def get_project(self, project_id):
        with self._connect(project_id) as connection:
            row = connection.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
            if row is None:
                raise ValueError(f"Missing project record: {project_id}")
            project = dict(row)
            project["entries"] = [dict(row) for row in connection.execute("SELECT * FROM entries ORDER BY id")]
            project["plan"] = self._read_plan(connection)
            project["approved_plan"] = self._read_plan(connection, approved=True)
            return project

    def _read_plan(self, connection, version=None, approved=False):
        if version is not None:
            row = connection.execute("SELECT * FROM plans WHERE version = ?", (version,)).fetchone()
        elif approved:
            row = connection.execute("SELECT * FROM plans WHERE status = 'approved' ORDER BY version DESC LIMIT 1").fetchone()
        else:
            row = connection.execute("SELECT * FROM plans ORDER BY version DESC LIMIT 1").fetchone()
        if row is None:
            return None
        plan = dict(row)
        plan["content"] = json.loads(plan["content"])
        return plan

    def get_plan(self, project_id, version=None, approved=False):
        """Read latest, a numbered version, or latest approved plan."""
        if version is not None and (type(version) is not int or version < 1):
            raise ValueError("Plan version must be a positive integer")
        if version is not None and approved:
            raise ValueError("Choose either a version or the approved plan")
        with self._connect(project_id) as connection:
            return self._read_plan(connection, version, approved)

    def plan_history(self, project_id):
        with self._connect(project_id) as connection:
            return [dict(row) for row in connection.execute(
                "SELECT version, status, change_note, created_at, approved_at, approval_note FROM plans ORDER BY version"
            )]

    def save_plan(self, project_id, changes, expected_version, change_note):
        """Merge supplied fields into a new draft; never overwrite a previous version."""
        change_note = require_text(change_note)
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("Expected version must be a nonnegative integer")
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Plan changes must be a nonempty JSON object")
        with self._connect(project_id) as connection:
            # Lock before reading so concurrent conversations cannot save stale changes.
            connection.execute("BEGIN IMMEDIATE")
            previous = self._read_plan(connection)
            current_version = previous["version"] if previous else 0
            if expected_version != current_version:
                raise ValueError("Plan version changed; read the latest plan before saving")
            content = previous["content"] if previous else {
                "description": "", "goals": [], "features": [],
                "technology": [], "steps": [], "structure": [],
            }
            unknown_fields = changes.keys() - content.keys()
            if unknown_fields:
                raise ValueError(f"Unknown plan fields: {', '.join(sorted(unknown_fields))}")
            content.update(changes)
            validate_plan(content)
            now = timestamp()
            version = current_version + 1
            connection.execute(
                "INSERT INTO plans (version, content, status, change_note, created_at) VALUES (?, ?, 'draft', ?, ?)",
                (version, json.dumps(content, ensure_ascii=False), change_note, now),
            )
            connection.execute("UPDATE project SET updated_at = ? WHERE id = ?", (now, project_id))
            result = self._read_plan(connection, version)
        return result

    def approve_plan(self, project_id, version, approval_note):
        """Record explicit user approval of the exact latest draft and its scope."""
        if type(version) is not int or version < 1:
            raise ValueError("Plan version must be a positive integer")
        approval_note = require_text(approval_note)
        with self._connect(project_id) as connection:
            connection.execute("BEGIN IMMEDIATE")
            plan = self._read_plan(connection)
            if plan is None or plan["version"] != version:
                raise ValueError("Only the latest plan version can be approved; read it first")
            if plan["status"] != "draft":
                raise ValueError("Plan is already approved")
            validate_plan(plan["content"], for_approval=True)
            now = timestamp()
            connection.execute(
                "UPDATE plans SET status = 'approved', approved_at = ?, approval_note = ? WHERE version = ?",
                (now, approval_note, version),
            )
            connection.execute(
                "INSERT INTO entries (kind, text, created_at) VALUES ('decision', ?, ?)",
                (f"Approved plan v{version}: {approval_note}", now),
            )
            connection.execute("UPDATE project SET updated_at = ? WHERE id = ?", (now, project_id))
            result = self._read_plan(connection, version)
        return result

    def approve_development(self, project_id, expected_version):
        """The user's one-time approval of ordinary development in a project without a plan of its own.

        It is a normal plan version, shown before approval, and never replaces an existing plan."""
        if self.get_plan(project_id) is not None:
            raise ValueError("The project already has a plan")
        plan = self.save_plan(project_id, DEVELOPMENT_PLAN, expected_version, "Löpande utveckling")
        return self.approve_plan(project_id, plan["version"], "Användaren godkände löpande utveckling i JARVIS")

    def export_plan(self, project_id, version):
        """Render an explicitly selected approved version, without starting Codex."""
        if type(version) is not int or version < 1:
            raise ValueError("Export requires an explicit positive plan version")
        plan = self.get_plan(project_id, version=version)
        if plan is None or plan["status"] != "approved":
            raise ValueError("Export requires an existing approved plan version")
        project = self.get_project(project_id)
        content = plan["content"]
        lines = [
            f"# Implementation brief: {project['name']} ({project_id})",
            f"Plan version: {version} | Approved: {plan['approved_at']}",
            "", "This document is a plan, not evidence of completed work.",
            "No delegation or execution has been started. Review repository rules before implementation.",
            "", "## Description", "", content["description"], "", "## Goals", "",
        ]
        lines.extend(f"- {goal}" for goal in content["goals"])
        lines.extend(["", "## Approved features", ""])
        lines.extend(f"- {feature}" for feature in content["features"])
        lines.extend(["", "## Technology and rationale", ""])
        lines.extend(f"- {item['name']}: {item['reason']}" for item in content["technology"])
        lines.extend(["", "## Development steps and tasks"])
        for number, step in enumerate(content["steps"], start=1):
            lines.extend(["", f"### {number}. {step['title']}", ""])
            lines.extend(f"- [ ] {task}" for task in step["tasks"])
        lines.extend(["", "## Suggested project structure", ""])
        lines.extend(f"- {path}" for path in content["structure"])
        lines.extend(["", "## Approval", "", plan["approval_note"]])
        return "\n".join(lines) + "\n"

    def list_projects(self):
        if not self.data_dir.exists():
            return []
        return [self.get_project(path.parent.name) for path in sorted(self.data_dir.glob("*/memory.sqlite3"))]

    def initialize_defaults(self):
        for project_id, name in DEFAULT_PROJECTS.items():
            if not self._path(project_id).exists():
                self.create_project(project_id, name)
        return self.list_projects()

    def update_progress(self, project_id, text, status=None):
        return self._add_entry(project_id, "progress", text, status)

    def save_decision(self, project_id, text):
        return self._add_entry(project_id, "decision", text)

    def _add_entry(self, project_id, kind, text, status=None):
        text = require_text(text)
        if status is not None:
            status = require_text(status)
        with self._connect(project_id) as connection:
            now = timestamp()
            connection.execute("INSERT INTO entries (kind, text, created_at) VALUES (?, ?, ?)", (kind, text, now))
            connection.execute("UPDATE project SET updated_at = ?, status = COALESCE(?, status) WHERE id = ?", (now, status, project_id))
        return self.get_project(project_id)


def validate_plan(content, for_approval=False):
    """Validate simple JSON data. Drafts may leave undecided fields empty."""
    if not isinstance(content["description"], str):
        raise ValueError("description must be text")
    for field in ("goals", "features", "structure"):
        if not isinstance(content[field], list):
            raise ValueError(f"{field} must be a list of nonempty strings")
        for text in content[field]:
            require_text(text)
    if not isinstance(content["technology"], list):
        raise ValueError("technology must be a list of objects")
    for choice in content["technology"]:
        if not isinstance(choice, dict) or choice.keys() != {"name", "reason"}:
            raise ValueError("Each technology choice must have name and reason")
        require_text(choice["name"])
        require_text(choice["reason"])
    if not isinstance(content["steps"], list):
        raise ValueError("steps must be a list of objects")
    for step in content["steps"]:
        if not isinstance(step, dict) or step.keys() != {"title", "tasks"}:
            raise ValueError("Each step must have title and tasks")
        require_text(step["title"])
        if not isinstance(step["tasks"], list) or not step["tasks"]:
            raise ValueError("Each step must have a nonempty tasks list")
        for task in step["tasks"]:
            require_text(task)
    if for_approval:
        require_text(content["description"])
        if not all(content[field] for field in ("goals", "features", "technology", "steps")):
            raise ValueError("Approval requires description, goals, features, technology and steps")
