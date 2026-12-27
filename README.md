# JARVIS

JARVIS is a Swedish-language voice assistant that connects conversations to software projects. It keeps track of decisions, manages versioned plans and lets the user follow coding tasks from a shared desktop and mobile interface.

The project explores a practical question: how can a voice assistant act on a request while keeping the user in control of what runs on their machine?

<img src="docs/images/jarvis-studio.png" width="65%" alt="Desktop client"> <img src="docs/images/jarvis-mobile.png" width="25%" alt="Mobile client">

*Browser prototypes in disconnected test mode. No live conversation is shown.*

## From conversation to code

1. The React client captures speech and displays project context, approvals and results.
2. The Python backend routes local commands and connects to Hermes and Gemini Live for conversational workflows.
3. Project plans retain earlier revisions. Approving a plan and starting work are separate operations. An explicit development request can authorize routine work on an approved project.
4. The task registry tracks execution and prevents overlapping work. Codex handles code changes. Claude Code is limited to read-only review and troubleshooting.
5. Results appear on the relevant agent card. The voice client can announce an outcome and acknowledge it when playback starts.

## Architecture

| Component | Responsibility |
| --- | --- |
| [React, TypeScript and Vite](frontend/src/) | Shared interface, microphone controls, audio playback and agent cards |
| [Python voice service](jarvis/voice_server.py) | FastAPI routes, session state and access to server-side integrations |
| [Project manager](jarvis/project_manager.py) | Project-specific context, progress, decisions and plans |
| [Personal memory](jarvis/personal_memory.py) | Separate SQLite storage with search, editing and deletion |
| [Agent workflows](jarvis/agent_workflow.py) | Coordination of bounded sequences of agent tasks |
| [Verification](jarvis/verification.py) | Checks on proposed changes before a local commit |

Two optional adapters demonstrate different integration patterns. [NEXUS](jarvis/nexus.py) sends device commands and checks state. [FuelTracker](jarvis/fueltracker.py) reuses operation identifiers for retries and validates write receipts. Both require separate services. The portfolio copy uses a reserved example address for NEXUS.

## Run locally

Start with the project CLI. It works without a microphone or external accounts. Use Python 3.11 or later for Gemini Live (the core CLI supports 3.10+) in a fresh checkout. The commands below use PowerShell on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[voice,live,push]"
.\.venv\Scripts\python.exe -m jarvis create demo --name "Demo"
.\.venv\Scripts\python.exe -m jarvis progress demo --text "Local setup complete"
.\.venv\Scripts\python.exe -m jarvis show demo
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For the browser client, install Node.js 22.12+ and npm, then run the following from the repository root.

```powershell
cd frontend
npm ci
npm run build
npm run dev
```

Open the local address printed by Vite. The development server serves the interface only. Live conversations require the Python voice service and separately configured providers. See [.env.example](.env.example) for the Hermes connection settings. Keep credentials outside the checkout.

## Scope and testing

This source snapshot includes the Python application, web client and selected automated tests. The tests exercise local behavior with fixtures and mocks. They do not establish that a live provider, physical device or production server is available. The private deployment, Windows installer, user data and development history are excluded.

See [Third-party software and assets](THIRD_PARTY.md) for dependency licenses and distribution scope.
