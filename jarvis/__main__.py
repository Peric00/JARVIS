"""Run with python -m jarvis. Output is JSON, or Markdown for plan export."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

from .project_manager import ProjectManager
from .codex_tasks import CodexTasks, check_codex
from .agent_workflow import AgentWorkflows
from .claude_agent import check_claude
from .personality import Personality


def main():
    parser = argparse.ArgumentParser(description="JARVIS persistent project memory")
    parser.add_argument("--data-dir", help="Memory directory (overrides JARVIS_DATA_DIR)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create default records with unknown status")
    commands.add_parser("list")
    create = commands.add_parser("create", help="Create a SQLite memory record, not a code project")
    create.add_argument("project_id")
    create.add_argument("--name", required=True)
    show = commands.add_parser("show")
    show.add_argument("project_id")
    progress = commands.add_parser(
        "progress", help="Record reported work; never a replacement for plan-save",
        description="Record reported work in the activity history. This does not create a plan version.",
    )
    progress.add_argument("project_id")
    progress.add_argument("--text", required=True)
    progress.add_argument("--status")
    decision = commands.add_parser("decision")
    decision.add_argument("project_id")
    decision.add_argument("--text", required=True)
    plan = commands.add_parser("plan", help="Read latest, numbered or approved plan")
    plan.add_argument("project_id")
    selection = plan.add_mutually_exclusive_group()
    selection.add_argument("--version", type=int)
    selection.add_argument("--approved", action="store_true")
    history = commands.add_parser("plan-history")
    history.add_argument("project_id")
    save = commands.add_parser(
        "plan-save", help="Save JSON fields as a new draft version",
        description="Save a UTF-8 JSON object as a new draft. Do not wrap it in content or plan.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''Accepted fields (case-sensitive; unknown fields are rejected):
  description: text
  goals, features, structure: lists of nonempty strings
  technology: list of {"name": "...", "reason": "..."}
  steps: list of {"title": "...", "tasks": ["..."]} (tasks must not be empty)

At least one field is required. Omitted fields are preserved; supplied lists
replace the whole field. Unresolved draft fields may be empty; null is invalid.
Do not include project_id, status, version, content or approval metadata.

Example file: {"description": "A personal workout tracker", "goals": ["Review workouts"]}
First draft: plan-save demo --file local/demo.json --expected-version 0 --note "Initial draft"
Later edit: read plan demo, then pass its version as --expected-version.
Read back with show demo and plan demo --version N before reporting success.
On validation errors, correct the JSON; never use progress as a fallback.''',
    )
    save.add_argument("project_id")
    save.add_argument("--file", required=True, help="UTF-8 JSON file containing changed fields")
    save.add_argument("--expected-version", type=int, required=True, help="Last read version, or 0 for first draft")
    save.add_argument("--note", required=True, help="What changed and why")
    approve = commands.add_parser("plan-approve", help="Record user approval of the latest exact version")
    approve.add_argument("project_id")
    approve.add_argument("--version", type=int, required=True)
    approve.add_argument("--note", required=True, help="Record of explicit user approval")
    export = commands.add_parser("plan-export", help="Print approved plan as a Markdown implementation brief")
    export.add_argument("project_id")
    export.add_argument("--version", type=int, required=True)
    commands.add_parser("codex-check", help="Inspect Codex CLI version/help without starting work")
    prepare = commands.add_parser("task-prepare", help="Prepare a coding brief for review; does not start Codex")
    prepare.add_argument("project_id")
    prepare.add_argument("--version", type=int, required=True)
    prepare.add_argument("--projects-dir", help="Separate root for NEW code projects (or JARVIS_PROJECTS_DIR)")
    prepare.add_argument("--existing-path", help="Explicit absolute path to a clean existing Git repository")
    for name in ("task-show", "task-status"):
        task = commands.add_parser(name)
        task.add_argument("project_id")
        task.add_argument("task_id")
    task_list = commands.add_parser("task-list", help="List saved coding tasks for a project")
    task_list.add_argument("project_id")
    start = commands.add_parser("task-start", help="Start ONLY after separate user approval of the prepared task")
    start.add_argument("project_id")
    start.add_argument("task_id")
    start.add_argument("--confirm", action="store_true", help="Record explicit approval of THIS task, path and plan version")
    start.add_argument("--note", required=True)
    start.add_argument("--allow-existing", action="store_true", help="Explicit authorization to modify the displayed existing project")
    commands.add_parser("claude-check", help="Inspect Claude Code version and subscription login without starting work")
    workflow = commands.add_parser("workflow-prepare", help="Prepare an agent workflow for review; starts nothing")
    workflow.add_argument("project_id")
    workflow.add_argument("--version", type=int, required=True)
    workflow.add_argument("--kind", choices=["implementera", "ändra", "felsöka", "granska"])
    workflow.add_argument("--agent", choices=["auto", "codex", "claude"], default="auto")
    workflow.add_argument("--follow-up", action="store_true",
                          help="Add Claude review after code, or a Codex fix after a review")
    workflow.add_argument("--rounds", type=int, default=1, help="Review rounds, 1 or 2")
    workflow.add_argument("--description", default="", help="Problem or review focus in the user's words")
    workflow.add_argument("--projects-dir", help="Separate root for NEW code projects (or JARVIS_PROJECTS_DIR)")
    workflow.add_argument("--existing-path", help="Explicit absolute path to a clean existing Git repository")
    workflow_start = commands.add_parser("workflow-start", help="Start ONLY after explicit approval of the shown workflow")
    workflow_start.add_argument("project_id")
    workflow_start.add_argument("workflow_id")
    workflow_start.add_argument("--confirm", action="store_true")
    workflow_start.add_argument("--note", required=True)
    workflow_start.add_argument("--allow-existing", action="store_true")
    for name in ("workflow-status", "workflow-list"):
        status = commands.add_parser(name)
        status.add_argument("project_id")
        if name == "workflow-status":
            status.add_argument("workflow_id")
    stop = commands.add_parser("task-stop", help="Stop a running agent task; no next workflow step is started")
    stop.add_argument("project_id")
    stop.add_argument("task_id")
    export = commands.add_parser("transfer-export", help="Private export for a server: databases, settings and Git bundles; no keys")
    export.add_argument("--destination", help="New folder in ignored local/ or outside the repo")
    export.add_argument("--repo", action="append", default=[], help="Extra Git repository to bundle (repeatable)")
    receive = commands.add_parser("transfer-import", help="On the server: verify an export and place it; never overwrites")
    receive.add_argument("source")
    receive.add_argument("--projects-dir", help="Where project bundles are cloned (or JARVIS_PROJECTS_DIR)")
    send = commands.add_parser("transfer-send-keys", help="Preview, or with --confirm stream DPAPI keys over SSH")
    send.add_argument("host", help="user@server in your tailnet")
    send.add_argument("--confirm", action="store_true")
    close = commands.add_parser("task-close", help="Release a stuck task only after manually verifying all processes stopped")
    close.add_argument("project_id")
    close.add_argument("task_id")
    close.add_argument("--confirmed-stopped", action="store_true")
    close.add_argument("--note", required=True)
    for name in ("personality-show", "personality-save", "greet", "phrase"):
        personality = commands.add_parser(name, help="Local personality text/settings; no audio or API calls")
        personality.add_argument("--config", help="Private settings file (or JARVIS_PERSONALITY_CONFIG)")
        if name == "personality-save":
            personality.add_argument("--file", required=True, help="UTF-8 JSON updates; omitted settings are preserved or use defaults")
        if name in {"greet", "phrase"}:
            personality.add_argument("--at", help="Optional ISO timestamp with timezone offset, for previews")
        if name == "phrase":
            personality.add_argument("--event", required=True,
                                     choices=["coding_completed", "coding_failed", "coding_interrupted", "listening"])
    args = parser.parse_args()
    manager = ProjectManager(args.data_dir)
    try:
        if args.command == "init":
            result = manager.initialize_defaults()
        elif args.command == "list":
            result = manager.list_projects()
        elif args.command == "create":
            result = manager.create_project(args.project_id, args.name)
        elif args.command == "show":
            result = manager.get_project(args.project_id)
        elif args.command == "progress":
            result = manager.update_progress(args.project_id, args.text, args.status)
        elif args.command == "decision":
            result = manager.save_decision(args.project_id, args.text)
        elif args.command == "plan":
            result = manager.get_plan(args.project_id, args.version, args.approved)
        elif args.command == "plan-history":
            result = manager.plan_history(args.project_id)
        elif args.command == "plan-save":
            changes = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
            result = manager.save_plan(args.project_id, changes, args.expected_version, args.note)
        elif args.command == "plan-approve":
            result = manager.approve_plan(args.project_id, args.version, args.note)
        elif args.command == "plan-export":
            result = manager.export_plan(args.project_id, args.version)
        elif args.command == "codex-check":
            result = check_codex()
        elif args.command == "task-prepare":
            result = CodexTasks(manager, args.projects_dir).prepare(args.project_id, args.version, args.existing_path)
        elif args.command == "task-show":
            result = CodexTasks(manager).get(args.project_id, args.task_id)
        elif args.command == "task-status":
            result = CodexTasks(manager).status(args.project_id, args.task_id)
        elif args.command == "task-list":
            result = [{key: value for key, value in task.items() if key != "prompt"}
                      for task in CodexTasks(manager).list_tasks(args.project_id)]
        elif args.command == "task-start":
            result = CodexTasks(manager).start(args.project_id, args.task_id, args.note,
                                             args.confirm, args.allow_existing)
        elif args.command == "claude-check":
            result = check_claude()
        elif args.command == "workflow-prepare":
            prepared = AgentWorkflows(CodexTasks(manager, args.projects_dir)).prepare(
                args.project_id, args.version, args.kind, None if args.agent == "auto" else args.agent,
                args.follow_up, args.description, args.existing_path, args.rounds)
            result = {"workflow": prepared["workflow"]["id"], "plan": prepared["plan"],
                      "first_instruction": prepared["first_task"]["prompt"]}
        elif args.command == "workflow-start":
            result = AgentWorkflows(CodexTasks(manager)).start(args.project_id, args.workflow_id, args.note,
                                                              args.confirm, args.allow_existing)
        elif args.command == "workflow-status":
            result = AgentWorkflows(CodexTasks(manager)).status(args.project_id, args.workflow_id)
        elif args.command == "workflow-list":
            result = AgentWorkflows(CodexTasks(manager)).list(args.project_id)
        elif args.command == "task-stop":
            result = CodexTasks(manager).request_stop(args.project_id, args.task_id)
        elif args.command == "transfer-export":
            from .transfer import export_transfer
            result = export_transfer(args.destination, args.repo)
        elif args.command == "transfer-import":
            from .transfer import import_transfer
            result = import_transfer(args.source, projects_dir=args.projects_dir)
        elif args.command == "transfer-send-keys":
            from .transfer import send_keys
            result = send_keys(args.host, args.confirm)
        elif args.command == "task-close":
            result = CodexTasks(manager).close_interrupted(args.project_id, args.task_id,
                                                         args.note, args.confirmed_stopped)
        elif args.command == "personality-show":
            result = Personality(args.config).load()
        elif args.command == "personality-save":
            result = Personality(args.config).save(json.loads(Path(args.file).read_text(encoding="utf-8-sig")))
        elif args.command in {"greet", "phrase"}:
            now = datetime.fromisoformat(args.at) if args.at else None
            event = "greeting" if args.command == "greet" else args.event
            result = Personality(args.config).phrase(event, now)
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if args.command == "plan-export":
        print(result, end="")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    # JSON is consumed by Hermes and future clients, including Swedish text on Windows.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
