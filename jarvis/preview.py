"""Interactive previews of finished frontend work, isolated from JARVIS.

A preview is made only when the agent's actual result is visual: the commit changed interface
files (markup, styles or components) AND the project builds into static files, either a Vite
project with already committed build output or a plain static site with index.html. Backend, research, debugging
and review results never get a preview. Nothing is invented: if the build fails, there is no
preview and the reason is stored.

Isolation (server):
- Everything runs as the agent user (see agent_user.py): a fresh clone of the exact commit in
  JARVIS_PREVIEW_ROOT. No project build scripts run. The project's own working folder is never touched,
  so local changes are never overwritten.
- jarvis.preview_server serves the files as the agent user on another port (Tailscale Serve,
  private, allowed logins only) with a sandbox Content-Security-Policy: the page gets an opaque
  origin and cannot reach JARVIS, its data or its keys.
"""

import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from uuid import uuid4

from .agent_user import agent_user, as_agent

VISUAL_SUFFIXES = {".html", ".htm", ".css", ".scss", ".sass", ".less", ".tsx", ".jsx", ".vue", ".svelte",
                   ".astro", ".svg"}
VISUAL_FOLDERS = ("components/", "pages/", "views/", "layouts/", "styles/", "public/", "ui/")
BACKEND_HINTS = ("server/", "api/", "backend/", "migrations/", "tests/", "test/", "__tests__/")
OUTPUT_FOLDERS = ("dist", "build", "out")


def preview_root():
    root = os.environ.get("JARVIS_PREVIEW_ROOT", "").strip()
    return Path(root) if root and agent_user() else None


def preview_origin():
    return os.environ.get("JARVIS_PREVIEW_ORIGIN", "").strip().rstrip("/")


def visual_files(changed_files):
    """Changed files that affect what the user sees."""
    visual = []
    for name in changed_files:
        path = name.replace("\\", "/").lower()
        if any(part in path for part in BACKEND_HINTS) or path.endswith((".test.tsx", ".spec.tsx", ".test.jsx")):
            continue
        if PurePosixPath(path).suffix in VISUAL_SUFFIXES or path.startswith(VISUAL_FOLDERS) or \
                any(f"/{folder}" in path for folder in VISUAL_FOLDERS):
            visual.append(name)
    return visual


def project_kind(files):
    """'vite', 'static' or None, from the files at the result's commit."""
    names = {name.replace("\\", "/") for name in files}
    if "package.json" in names and any(re.match(r"vite\.config\.(js|ts|mjs|mts)$", name) for name in names):
        return "vite"
    if "index.html" in names and "package.json" not in names:
        return "static"
    return None


def decide(changed_files, files_at_commit):
    """Whether the result needs a preview, with a short Swedish reason either way."""
    visual = visual_files(changed_files)
    if not visual:
        return {"needed": False, "reason": "Resultatet ändrade inga gränssnittsfiler."}
    kind = project_kind(files_at_commit)
    if kind is None:
        return {"needed": False, "reason": "Projektet bygger inte till statiska webbsidor som kan förhandsvisas."}
    return {"needed": True, "kind": kind, "visual_files": visual[:20]}


def git(target, *arguments, timeout=60):
    result = subprocess.run(as_agent(["git", "-C", str(target), *arguments]), capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise ValueError("Git kunde inte läsa projektet.")
    return result.stdout


def build(target, commit, kind, root=None):
    """Build the exact commit in a fresh clone as the agent user. Returns preview details."""
    root = root or preview_root()
    if root is None:
        return {"status": "saknas", "reason": "Förhandsvisningar byggs bara på servern."}
    preview_id = uuid4().hex
    folder = root / preview_id
    try:
        git(root, "clone", "--quiet", "--no-hardlinks", str(target), str(folder), timeout=120)
        git(folder, "checkout", "--quiet", "--detach", commit)
        if git(folder, "rev-parse", "HEAD").strip() != commit:
            raise ValueError("Fel version i förhandsvisningen.")
        if any(row.startswith(("120000 ", "160000 ")) for row in
               git(folder, "ls-tree", "-r", commit).splitlines()):
            raise ValueError("Länkar stöds inte i förhandsvisningar.")
        # npm run build executes arbitrary project code. The agent account
        # has subscription credentials and is not a disposable build worker.
        page = next((f"{name}/index.html" for name in OUTPUT_FOLDERS if (folder / name / "index.html").is_file()),
                    "index.html" if (folder / "index.html").is_file() else None)
        if page is None or (kind == "vite" and page == "index.html"):
            return {"status": "misslyckad", "reason": "Färdig statisk sida saknas. Projektets byggskript körs inte på agentkontot."}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "misslyckad", "reason": "Förhandsvisningen kunde inte byggas."}
    origin = preview_origin()
    return {"status": "klar", "id": preview_id, "commit": commit,
            "url": f"{origin}/{preview_id}/{page}" if origin else None}


def prepare(target, baseline, head):
    """Decide from the actual commit and, when the result is visual, build its preview."""
    if not head:
        return {"status": "ingen", "reason": "Ingen ny commit att visa."}
    if preview_root() is None:
        return {"status": "ingen", "reason": "Förhandsvisningar byggs bara på servern."}
    try:
        changed = git(target, "diff", "--name-only", baseline or "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
                      head).split()
        files = git(target, "ls-tree", "-r", "--name-only", head).split()
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "ingen", "reason": "Ändringarna kunde inte läsas."}
    decision = decide(changed, files)
    if not decision["needed"]:
        return {"status": "ingen", "reason": decision["reason"]}
    return build(target, head, decision["kind"])
