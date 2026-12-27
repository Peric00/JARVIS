## Overview

**JARVIS** is a Swedish voice assistant for managing software projects from a desktop or phone. You can ask it to run tests, follow a coding task and hear the result when the work finishes.

A single React app handles both screen sizes. A Python backend manages voice sessions, checks permissions and keeps each project's history separate.

## Screenshots

These screenshots show the running web app in Chrome with simulated API responses and fictional projects. No live calls, personal records or real agent jobs are shown.

**Voice controls on desktop and mobile**

<img src="docs/images/desktop.png" width="72%" alt="Desktop voice screen with a start button and three agent indicators"> <img src="docs/images/mobile.png" width="22%" alt="Mobile voice screen with bottom navigation">

**Agent overview**

Hermes, Codex and Claude Code each have a status card. The shared workflow below shows which step is active and which is waiting.

![Agent cards and a two-step coding and review workflow](docs/images/agents.png)

**Work log and task status**

Filter the log by agent, project or status. The project view shows the next step, completed checks and pending reviews.

<img src="docs/images/journal.png" width="49%" alt="Work log with task times and outcomes"> <img src="docs/images/project.png" width="49%" alt="Project timeline with a completed code change and a pending review">

**Personal memory**

Use the memory panel to review saved preferences and decisions, or turn off automatic saving.

<img src="docs/images/memory.png" width="360" alt="Memory settings, search and sample entries grouped by category">

## Features

- **Voice conversations** — Speak in Swedish and hear results without interrupting an ongoing conversation.
- **Agent workflows** — Hermes researches and plans, Codex edits code and Claude Code reviews it with read-only access.
- **Project history** — Track decisions, progress and approved plan versions. Stop a running task or inspect its outcome.
- **Personal memory** — Search, correct or delete entries independently of project records.
- **Integrations** — Check device state through NEXUS and record fuel purchases through FuelTracker.

## System Architecture

The browser connects to FastAPI. The backend streams audio to Gemini Live and checks tool requests before calling agents or external services.

```mermaid
flowchart LR
    UI["React web app · desktop and mobile"] <-->|HTTP and WebSocket| API["Python · FastAPI"]
    API <-->|Audio and tool calls| Live["Gemini Live"]
    API <-->|Read and write| DB[("SQLite · separate personal and project stores")]
    API --> Tasks["Task registry and approval checks"]
    API <-->|Runs API| Hermes["Hermes"]
    Tasks -->|Code changes| Codex["Codex"]
    Tasks -->|Read-only review| Claude["Claude Code"]
    API <-->|Commands and device state| Nexus["NEXUS"]
    API <-->|Fuel entries and receipts| Fuel["FuelTracker"]
```

[Explore the request flow and source files](docs/architecture.md)

## Tech Stack

| Area | Technologies |
| --- | --- |
| Web client | React, TypeScript, Vite, WebGL |
| Backend | Python, FastAPI, Uvicorn, HTTPX |
| Voice | Gemini Live, faster-whisper, Edge TTS |
| Storage and testing | SQLite, Python unittest |

[Third-party software and licenses](THIRD_PARTY.md)

## Getting Started

Try the project CLI without a microphone or external accounts. Run these commands in PowerShell with Python 3.11 or later.

```powershell
git clone https://github.com/Peric00/JARVIS.git
cd JARVIS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m jarvis create demo --name "Demo"
.\.venv\Scripts\python.exe -m jarvis progress demo --text "Local setup complete"
.\.venv\Scripts\python.exe -m jarvis show demo
```

To explore the web client, install Node.js 22.12+ and npm. Run the following commands from the repository root.

```powershell
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite. Live calls and agent jobs require a configured backend and separate provider accounts. [See the setup and testing notes](docs/architecture.md#local-checks).
