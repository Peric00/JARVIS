# Third-party software and assets

This repository distributes JARVIS source and interface images. It does not bundle installed packages, model weights, voice files, browser binaries, agent executables or compiled application builds.

## Python

The following packages are installed separately. See [pyproject.toml](pyproject.toml) for version constraints and optional groups. The license information reflects the versions reviewed locally.

| Package | Use | License |
| --- | --- | --- |
| tzdata | Time zone data on Windows | Apache-2.0 package, IANA time zone data |
| FastAPI | HTTP and WebSocket endpoints | MIT |
| Uvicorn | ASGI server | BSD-3-Clause |
| HTTPX | HTTP client | BSD-3-Clause |
| edge-tts | Speech synthesis client | LGPL v3 |
| faster-whisper | Speech recognition | MIT |
| PyAV | Audio decoding | BSD-3-Clause |
| google-genai | Gemini Live client | Apache-2.0 |
| pywebpush | Browser notifications | MPL-2.0 |

## Browser client

React and React DOM use the MIT license. The [npm lockfile](frontend/package-lock.json) records license identifiers for all 125 dependency entries, including development and optional packages. These include MIT, ISC, Apache-2.0, BSD-3-Clause and CC-BY-4.0 (caniuse-lite). The lockfile references registry packages. It does not contain their distributions.

The WebGL orb and SVG interface icons were developed for JARVIS. The screenshots show the project's browser UI. The UI uses system fonts.

## Distribution scope

Hermes, Codex, Claude Code and external services require separate setup and have their own terms. This repository does not grant access to those services. Before distributing builds, review the exact installed versions, preserve required notices and check any bundled native libraries such as FFmpeg separately.
