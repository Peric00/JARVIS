# How JARVIS handles a request

## Voice and tool calls

The [React client](../frontend/src/geminiLive.ts) requests a session ticket from FastAPI before opening the live WebSocket. The [Gemini Live handler](../jarvis/gemini_live.py) connects to Google from the backend. Audio travels in both directions. The backend checks the user's request before running a tool that can change state.

The [voice service](../jarvis/voice_server.py) also supports Hermes through its Runs API. It submits a run, streams events and handles approvals and stop requests. The local speech path uses faster-whisper for transcription.

## Tasks and storage

[Workflow coordination](../jarvis/agent_workflow.py) tracks ordered steps. The [task registry](../jarvis/codex_tasks.py) checks for overlapping jobs. An explicit development request can authorize routine work on an approved project. Approving a plan alone does not start execution.

[Project storage](../jarvis/project_manager.py) uses a separate SQLite database for each project. [Personal memory](../jarvis/personal_memory.py) has its own store. The assistant retrieves relevant entries for a conversation.

## External services

- [NEXUS](../jarvis/nexus.py) reads device state and sends commands. This snapshot uses a reserved example address.
- [FuelTracker](../jarvis/fueltracker.py) reuses the operation ID on retries and validates the server receipt before reporting success.

## Local checks

With the virtual environment from the README, run these commands from the repository root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[voice,live,push]"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
cd frontend
npm run build
```

The Vite development server forwards API traffic to the loopback backend on port 8787. See the [Hermes settings example](../.env.example). Keep credentials outside the checkout. The tests use fixtures and mocks. Private deployment files, the Windows installer and live provider accounts are outside this snapshot.
