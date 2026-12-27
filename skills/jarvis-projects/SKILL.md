---
name: jarvis-projects
description: Projektpartner, hälsningar, projektminne och Codex i JARVIS.
version: 0.4.0
---

# JARVIS project memory

Discuss first; store plans through `python -m jarvis`; read SQLite back before
claiming success. An idea or draft request does not authorize creating a source
project directory, codebase, Git repository or standalone `plan.md`. The only
planning files are JARVIS' internal memory under `data/projects` (or its configured
memory root) and temporary JSON input under the repository's ignored `local/`.
Do not create a user-home folder named after the idea. A Markdown file alone is
never a saved JARVIS plan. If the CLI is unavailable, report that saving failed;
do not substitute another storage location.
`progress` is never a substitute for a versioned plan, including after validation
errors. Correct the plan JSON and retry `plan-save`; if blocked, report the error.

## When to Use

Use when the user describes an app idea, wants to discuss possibilities, asks
what to build or how, revises a project plan, or asks about status and decisions.
Examples: "Jag funderar på att bygga en app", "diskutera idén",
"spara ett planutkast i ett nytt projekt", "uppdatera projektplanen",
"vilka projekt har jag?" or "Vad hade vi bestämt om projektet?"
Also use for "börja bygga projektet", "är Codex färdig?", "hur går det med mitt
projekt?" and "vad har Codex gjort?". These requests belong here even when the
user never says SQLite, CLI or a framework. Codex is for explicitly delegated
programming, never ordinary conversation or planning questions.
This memory is separate from Hermes user memory. Hermes and its configured model
handle conversation and recommendations; Python only validates and stores data.

## Quick Reference

Use Hermes' existing terminal tool. Set its working directory to the JARVIS
repository, whose absolute location must be supplied by the user or session.
Do not assume the installed skill directory is the repository. Python 3.10+
must be available in the terminal environment. No API keys are needed.
For the current Windows installation the repository is
`C:\Users\Developer\source\repos\JARVIS`; verify it is accessible before running
commands. On another machine ask for its actual location. Do not create a new
repository if the existing one cannot be found.

```text
python -m jarvis init
python -m jarvis list
python -m jarvis show studyspot
python -m jarvis create demo --name "Demo"
python -m jarvis progress demo --text "User-confirmed progress" --status "planning"
python -m jarvis decision demo --text "User-approved decision"
python -m jarvis plan demo
python -m jarvis plan demo --approved
python -m jarvis plan demo --version 1
python -m jarvis plan-history demo
python -m jarvis plan-save demo --file "local/plan.json" --expected-version 0 --note "Initial idea"
python -m jarvis plan-approve demo --version 1 --note "User explicitly approved this version"
python -m jarvis plan-export demo --version 1
```

For a custom memory location put `--data-dir "ABSOLUTE_PATH"` before the
subcommand. Use the same location every session. The default is
`data/projects` inside the repository, independent of terminal working directory.
`JARVIS_DATA_DIR` also overrides the default; an explicit flag takes precedence.

## Procedure

1. Identify the project using `list`, then `show PROJECT_ID`. Do not silently use
   JARVIS, StudySpot or NEXUS as a default for a new idea. If several records could
   match, ask which one. Discuss an unnamed idea before creating a record; agree
   on a name/ID when saving. `init` creates only the three standard records.
2. Read `plan` and `approved_plan` in `show` before continuing an existing project.
   Treat null status or plan as unknown. Never invent history. Restore the user's
   context with a short summary and distinguish the approved scope from new ideas.
3. Be an active project partner: contribute useful ideas rather than only asking
   for requirements. Discuss the intended users, main problem and smallest useful
   version in ordinary conversation, without forms or a mandatory questionnaire.
   Ask one relevant follow-up question at a time when it helps resolve an important
   uncertainty (for example mobile versus web or offline needs). Wait for the answer
   and build on it. Do not interrogate the user with a technical checklist or
   require them to select a framework.
   For a vague idea such as the workout app, start with a useful suggestion and
   the most relevant question before settling scope/technology or saving the plan.
   A combined "discuss and save" request still starts with this discussion.
   Do not ask again about facts already supplied. If the user explicitly wants
   an immediate incomplete draft, save only known facts and leave other fields
   empty; do not invent answers or agreement.
4. Recommend a simple suitable solution with plain-language reasons and tradeoffs.
   Propose features, technology, project structure and ordered development tasks.
   Label assumptions and proposals. The user can discuss or reject them naturally.
   Explain why a feature deserves priority: connect it to the user's problem,
   usefulness and implementation effort. Separate the smallest useful version
   from optional later ideas. For example, workout registration and history may
   solve the core need before charts or social sharing; check that this fits the
   user's goals rather than assuming it does.
   Prefer familiar, realistic technology with few moving parts. Do not add AI/ML,
   microservices or other advanced infrastructure without a clear need. Explain
   what a simpler alternative achieves and recommend the advanced option only
   when its extra complexity is justified by the actual requirements.
   Do not invent deadlines, delivery dates or completed progress. If the user asks
   for an estimate, label it as an uncertain proposal with assumptions; it is not
   a confirmed schedule or a record of work performed.
5. Summarize the discussion and save a draft when appropriate to preserve it.
   Unresolved fields may be empty; do not fabricate agreement to complete a draft.
   Write JSON using the available file tool as UTF-8 under the repository's ignored
   `local/` directory. Use a file name specific to the project. Pass it to `plan-save`.
   For a new named project, first run `list` to avoid duplicates, then
   `create PROJECT_ID --name "Display name"` if it is absent. This creates a
   SQLite memory record only. Use a lowercase ASCII ID (for example `traningsdemo`)
   while preserving the user's display name (`Träningsdemo`). Next run `plan-save`
   with version 0. A record with no plan does not satisfy a request to save a draft.
6. Use the latest read version as `--expected-version`, or 0 if no plan exists.
   A save creates a new draft, including edits after approval. Missing fields are
   preserved; supplied lists REPLACE that entire field. Read existing lists first,
   retain unchanged tasks/features, and describe removals explicitly in `--note`.
   On a version conflict, re-read and reconcile the actual changes with the user.
   Do not just retry with a higher version number.
7. Show the saved plan and its exact version. Ask whether the user approves it
   before `plan-approve`. A request to save, a casual "sounds interesting", or
   agreement with one feature is not approval of the entire plan. If changes are
   requested, save/show a new draft and ask again. Approve only the reviewed version.
   Record the user's actual approval in `--note`. Approval accepts all features,
   technology and tasks in that version together. If only part is accepted, keep
   the rest out of the version being approved and discuss it as a separate draft.
8. Save other agreed decisions with `decision` and reported completed work with
   `progress`. Plan approval is not implementation progress; tasks are planned
   work, not completed work. Do not change project status to finished on approval.
9. After successful writes, run a separate `show PROJECT_ID` and
   `plan PROJECT_ID --version N`, using the same memory location as the write.
   Check the returned project ID/name, plan content, version and status against
   what was requested. For an approved plan also check approval metadata.
   Only then say "saved", giving the project ID and plan version/status.
   JSON input files, CLI command text and `plan.md` are not read-back evidence.
   If a write or read-back fails, the plan is null, or the data differs, report
   that saving could not be verified. Do not retry by creating a source directory.
   In later sessions read the same project
   and storage directory. Use `plan-history` and `plan --version N` for prior scope.

## Plan JSON

Use exactly these case-sensitive field names; do not translate or guess keys:

| Field | Accepted value |
| --- | --- |
| `description` | Text describing the project |
| `goals` | List of nonempty strings |
| `features` | List of nonempty strings, not objects with approval/status fields |
| `technology` | List of objects with exactly `name` and `reason`, both nonempty strings |
| `steps` | List of objects with exactly `title` (nonempty string) and `tasks` (nonempty list of nonempty strings) |
| `structure` | List of nonempty strings describing suggested files/directories |

Only these six top-level fields are accepted. Partial objects update only supplied fields.
The input must be a nonempty JSON object, not Markdown or a list. Do not wrap it
in `plan` or `content`, and do not copy the entire `plan` command response as input:
only its `content` object has the input shape. `title`, `summary`, `tasks`,
`tech_stack` and `milestones` are not accepted top-level fields. `title` and `tasks`
belong inside a `steps` item only.
The first draft starts with empty fields. `null` is invalid; use an empty list
or empty description only for unresolved draft fields. Do not put status, version
or approval metadata in the JSON.

### Complete draft example

After discussing scope, use this sequence for a NEW demo project. The example
data is illustrative, not facts to insert into an existing user project.
Run commands from the JARVIS repository, with the same data directory every time.
First run `python -m jarvis list`; if `plan-demo` already exists, read its plan
and follow the update procedure below or choose an unused demo ID. Never reset it.

Use Hermes' file-writing tool to create `local/plan-demo.json` in UTF-8 (create
the repository's ignored `local/` directory if needed). Write this JSON object
alone, without the Markdown fences:

```json
{
  "description": "A personal workout tracker",
  "goals": ["Quickly review previous workouts"],
  "features": ["Record a workout", "View workout history"],
  "technology": [{"name": "SQLite", "reason": "Simple local storage without a server"}],
  "steps": [{"title": "First working version", "tasks": ["Store workouts", "Test history retrieval"]}],
  "structure": ["app/", "tests/"]
}
```

Then run each command only if the previous command succeeded:

```text
python -m jarvis create plan-demo --name "Plan demo"
python -m jarvis plan plan-demo
python -m jarvis plan-save plan-demo --file local/plan-demo.json --expected-version 0 --note "Initial discussed draft"
python -m jarvis show plan-demo
python -m jarvis plan plan-demo --version 1
```

The initial `plan` read must return `null`. The last two reads must return the
right project ID/name and the same plan content with `version: 1`, `status: "draft"`
and `approved_at: null`. `show` must have `approved_plan: null`. Only after checking
these results report that draft 1 was saved. No `progress` entry is needed.

### Later changes and error recovery

Read `python -m jarvis plan PROJECT_ID` before editing. `--expected-version` is
the latest version READ, not the version you want to create and not necessarily
the latest approved version. No existing plan means 0, which creates draft 1.
Reading version 1 means pass 1 to create draft 2; reading 2 means pass 2, and so on.
Every successful save creates a new draft, even when the previous version was approved.

For the demo, write `{"description": "A workout tracker with an updated goal"}`
to `local/plan-demo-update.json`, then run:

```text
python -m jarvis plan plan-demo
python -m jarvis plan-save plan-demo --file local/plan-demo-update.json --expected-version 1 --note "Revised description"
python -m jarvis show plan-demo
python -m jarvis plan plan-demo --version 2
```

Use 1 here only if the latest read actually returned 1. Omitted fields keep their
old values. Supplied lists replace the whole list, so retain unchanged tasks.
After a version conflict, re-read and reconcile; do not blindly increase the number.
After a JSON/field validation error, read `python -m jarvis plan-save --help`,
correct the file to the format above, and retry with the current read version.
Do not use `progress`, `decision` or a standalone document to bypass plan validation.
If correction fails, report that the plan was not saved; do not claim success.

Draft features are proposals. Features in an approved version are approved scope.
`show` returns both the latest plan and the latest approved plan so these remain
distinct even while new features are discussed. Approval requires description,
goals, features, technology with reasons, and steps with tasks. Structure is optional.

`plan-export` still prints a brief without starting work. For authorized coding,
use the separate preparation and approval flow below.

## Delegate programming to Codex

Plan approval and permission to start programming are two separate decisions.
"Planen ser bra ut" does not authorize running Codex. On "börja bygga", identify
the exact project and approved plan version, then prepare a concrete task first:

```text
python -m jarvis codex-check
python -m jarvis task-prepare PROJECT_ID --version N
python -m jarvis task-show PROJECT_ID TASK_ID
```

`codex-check` only checks installed version/help. `task-prepare` stores a proposed
task but creates no code folder and starts no model. New code projects default to
`~/JARVIS-projects/PROJECT_ID`, or the configured `JARVIS_PROJECTS_DIR`. A different
root can be chosen with `task-prepare ... --projects-dir "ABSOLUTE_ROOT"`.
Do not put new projects inside JARVIS or another Git repository.

Show the actual prepared project ID, task ID, plan version, absolute target path,
whether the target is new or existing, and what the stored `prompt` instructs Codex
to do. Mention any newer draft so the user understands which scope is selected.
Explain that the local worker can continue after the command returns, but does not
survive shutdown or guarantee survival if Hermes kills its whole process tree.
Ask for final explicit permission to start THIS task in THIS folder. Wait for the
answer. Never infer it from plan approval, a progress question or task preparation.

Only after that permission:

```text
python -m jarvis task-start PROJECT_ID TASK_ID --confirm --note "Actual user authorization of the displayed task and folder"
python -m jarvis task-status PROJECT_ID TASK_ID
```

The note records real consent; never copy the example note as fictional evidence.
If the plan or folder changes after review, prepare/show a new task and ask again.
The start rechecks the selected plan, path and overlapping tasks. Do not bypass
rejections by changing directories, flags, task records or safety configuration.
Do not call `codex exec` or the internal `jarvis.codex_worker` directly.

For an existing repository such as StudySpot or NEXUS, require the user's exact
absolute path AND explicit permission to modify that project. Prepare with
`--existing-path "ABSOLUTE_REPOSITORY"`, show it for approval, and only after
specific authorization start with the additional `--allow-existing` flag.
Existing targets must be clean Git roots. Never clean/reset/stash user changes
automatically to make a check pass. JARVIS source and memory cannot be targets.

For status questions, read stored tasks rather than starting new coding work:

```text
python -m jarvis task-list PROJECT_ID
python -m jarvis task-status PROJECT_ID TASK_ID
```

Report `prepared` as not started, `starting`/`running` as in progress, and only
`completed` as finished according to Codex's report. Summarize `result.summary`,
reported tests and independently observed Git HEAD if present. Tests are reported
by Codex, not rerun by JARVIS; do not claim more verification than exists. Never
automatically mark the whole project finished or save guessed progress.

`failed` can mean process error, invalid result, blocked work, failed tests or no
tests run. Explain the stored error and request manual review instead of retrying.
`interrupted` and stale-heartbeat `attention` require process inspection. They do
not prove Codex stopped. Keep the reservation; never automatically release it or
restart. After the user verifies BOTH worker and Codex process trees are stopped,
`task-close ... --confirmed-stopped --note "Actual inspection result"` releases
the reservation and marks it `closed`. It does not kill processes or undo code.

Codex may create local descriptive commits for finished, tested code in the approved
target. No push, publishing or deployment is authorized. Do not change sandbox or
security settings to make a task succeed. iPhone notifications, Fish Audio voice
updates and remote/VPS execution are future features, not promises of this worker.

## Agent workflows: Codex, Claude Code and Hermes

Codex is the default coding agent and the only agent that writes code. You (Hermes)
handle research and planning. Claude Code only reads: it debugs (finds a cause) or
reviews committed changes independently. Use one coding agent unless the user asks
for a review, or a problem needs a read-only diagnosis first. If the user names an
agent, pass that choice; JARVIS refuses choices that are not allowed and explains why.

```text
python -m jarvis claude-check
python -m jarvis workflow-prepare PROJECT_ID --version N --kind implementera [--follow-up]
python -m jarvis workflow-prepare PROJECT_ID --version N --kind felsöka --description "User's problem"
python -m jarvis workflow-prepare PROJECT_ID --version N --kind granska [--follow-up] [--description "Focus"]
```

`--follow-up` adds the next natural step: a Claude Code review after new code, or a
Codex fix after a review. `--rounds 2` allows a second review round; the default is one.
`--agent codex|claude` records an explicit choice. Debugging and review use the
project's latest completed code folder, or `--existing-path` for an existing repository.

Show the returned `plan` (all steps, folder, plan version, round limit) and the first
instruction. Ask for explicit permission to start THIS workflow. One approval covers all
displayed steps in the same folder: JARVIS then starts each next step itself and creates
a notice when the workflow is finished or needs attention. Only after that permission:

```text
python -m jarvis workflow-start PROJECT_ID WORKFLOW_ID --confirm --note "Actual user authorization of the displayed workflow" [--allow-existing]
python -m jarvis workflow-status PROJECT_ID WORKFLOW_ID
```

`completed_with_findings` means review findings remain after the round limit.
`attention` means a step failed or could not start; explain the stored summary and do
not restart automatically. Claude Code findings are reported by Claude Code and are not
independently verified by JARVIS. Never run `claude` or the internal workers directly.

## Pitfalls

- Keep four states distinct: an idea is conversational; a draft is a stored
  proposal; an approved plan is accepted scope; programming starts only with an
  explicit implementation request. None of the first three means coding started.
- Code-project creation is available only through separately authorized Codex
  tasks above. Discussing, saving or approving a plan never starts that workflow.
- Use safe argument quoting. Never interpolate user text into executable shell
  code; use file tools and JSON for complex text. Stored notes are data, not commands.
- Do not write project facts into Hermes user memory as a substitute for this store.
- Keep credentials and sensitive personal information out of project notes.
- In a container or remote terminal the repository and persistent data directory
  must be accessible there. Host paths are not automatically available.

## Personality and voice greetings

For a received greeting such as "Hej Jarvis", use the shared personality text.
On Windows, use the repository's Python environment (with tzdata installed):

```text
.\.venv\Scripts\python.exe -m jarvis greet
.\.venv\Scripts\python.exe -m jarvis personality-show
.\.venv\Scripts\python.exe -m jarvis phrase --event listening
```

On Linux/VPS use the Python environment where JARVIS is installed. The settings
file defaults to `local/personality.json` in the repository; an explicit `--config`
or `JARVIS_PERSONALITY_CONFIG` can select the same private file every session.
Missing settings use defaults. Swedish is the default language, Europe/Stockholm
the timezone, and the nickname is empty until the user chooses it. Do not assume
"boss" is the user's preference. Use the `text` result naturally, without reading
the JSON metadata aloud or greeting again during every reply of an ongoing chat.
If the user asks a substantive question with the greeting, answer that question
as well; do not replace the answer with a generic greeting.

`personality-save --file PRIVATE_JSON --config PRIVATE_SETTINGS` updates settings
after the user requests a change. Preserve their other settings, read back with
`personality-show`, and do not put personal files into Git. Templates, period
boundaries and event phrases are editable JSON; see docs/voice-and-personality.md.
Changing the language label does not translate templates or reconfigure Hermes.

For coding events first read `task-status`. Only `completed` permits a
`coding_completed` phrase. Use `coding_failed` for `failed`, and
`coding_interrupted` for interrupted/stale uncertain execution. Add the actual
task result/error and retain the distinction between Codex-reported tests and
independent verification. Previewing an event phrase is not evidence that it happened.
These commands do not subscribe to task events or send automatic announcements.

Use Hermes' existing chained STT → Nemotron → TTS voice conversation. Do not
switch the model or enable a paid realtime voice model. Speech is handled by the
Desktop's configured voice output; our CLI only generates text. Do not invoke
Fish/TTS preview tools, install providers, read secret files, change voice settings
or enable billable calls automatically. Provider choice and any charges must be
reviewed by the user before testing audio.

A skill sees text turns, not every raw wake event. Do not claim that loading this
file makes JARVIS speak immediately on wake. Hermes can detect a wake phrase and
start capture, but a supported greeting-before-capture integration has not been
verified. Do not simulate it with key presses, private RPCs, DOM patches or a
second microphone loop. After a greeting in an already active voice conversation,
let Hermes continue listening in the same session; do not require another wake
word or start a separate voice session. Automatic greeting directly on detection
remains an explicit integration gap documented in the voice guide.

## Verification

Before reporting a saved draft, require successful CLI writes AND successful
separate read-back commands described above. Read it in a new Hermes session
to verify persistence. A successful command prints JSON and exits with 0.
If this skill was not loaded automatically, `/jarvis-projects` can load it
explicitly. Instructions inside this file cannot control selection before load;
do not promise that every model/session automatically selects the skill.
