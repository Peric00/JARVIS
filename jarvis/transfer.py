"""Prepare a safe move of JARVIS to a server. Nothing leaves the laptop without --confirm.

export_transfer() writes a folder (inside ignored local/ by default) with:
- every SQLite database under data/, copied with SQLite's backup API while JARVIS may run,
  and checked with PRAGMA integrity_check,
- private settings files that exist (personality, assistant, usage budget, FuelTracker journal),
- one verified Git bundle per repository, with all local branches and commits,
- manifest.json with size and SHA-256 for every file, so the server can verify the copy.

Keys are never written to the export. send_keys() decrypts each Windows DPAPI key in
memory and streams it over SSH (Tailscale SSH) into a root-only folder on the server.
Codex, Claude Code and Hermes logins are not moved: you sign in on the server yourself.
"""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess

REPO = Path(__file__).resolve().parents[1]
PRIVATE_FILES = ("local/personality.json", "local/assistant.json", "local/usage-budget.json",
                 "data/fueltracker/pending.json")
# Server name of each credential -> Windows DPAPI file in %LOCALAPPDATA%\JARVIS.
DPAPI_KEYS = {
    "gemini-key": "gemini-key.xml",
    "nexus-status-key": "nexus-status-token.xml",
    "nexus-control-key": "nexus-control-token.xml",
    "fueltracker-read-key": "fueltracker-read-token.xml",
    "fueltracker-write-key": "fueltracker-write-token.xml",
}
SERVER_CREDENTIALS = "/etc/jarvis/credentials"
HOST_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(@[A-Za-z0-9][A-Za-z0-9._-]*)?")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_destination(destination, repo=REPO):
    """The export holds private data: it must be new and must not end up in Git."""
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("Exportmappen finns redan. Välj en ny mapp.")
    if destination.is_relative_to(repo) and not destination.is_relative_to(repo / "local"):
        raise ValueError("Exporten måste ligga i ignorerade local/ eller utanför JARVIS-repot.")
    return destination


def copy_database(source, target):
    """Consistent copy with SQLite's backup API, then an integrity check of the copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as reader, \
            closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)
        result = writer.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise ValueError(f"Databasen {source.name} klarade inte integritetskontrollen.")


def git(repository, *arguments):
    try:
        result = subprocess.run(["git", "-C", str(repository), *arguments], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=300)
    except (OSError, subprocess.SubprocessError):
        raise ValueError(f"Git kunde inte köras i {Path(repository).name}.") from None
    if result.returncode != 0:
        raise ValueError(f"Git misslyckades i {Path(repository).name}.")
    return result.stdout.strip()


def bundle_repository(repository, target):
    """A Git bundle with every branch and tag, verified before it is listed in the manifest."""
    repository = Path(repository).resolve()
    if Path(git(repository, "rev-parse", "--show-toplevel")).resolve() != repository:
        raise ValueError(f"{repository} är inte roten av ett Git-repo.")
    target.parent.mkdir(parents=True, exist_ok=True)
    git(repository, "bundle", "create", str(target), "--all")
    git(repository, "bundle", "verify", str(target))
    return {"repo": repository.name, "head": git(repository, "rev-parse", "HEAD"),
            "uncommitted_changes": bool(git(repository, "status", "--porcelain"))}


def export_transfer(destination=None, repositories=(), repo=REPO):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = check_destination(destination or repo / "local" / "transfer" / stamp, repo)
    destination.mkdir(parents=True)
    files, bundles = [], []
    for source in sorted((repo / "data").rglob("*.sqlite3")):
        relative = source.relative_to(repo)
        copy_database(source, destination / relative)
        files.append(relative.as_posix())
    for name in PRIVATE_FILES:
        if (repo / name).is_file():
            (destination / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / name, destination / name)
            files.append(name)
    names = set()
    for repository in [repo, *repositories]:
        name = Path(repository).resolve().name
        if name in names:
            raise ValueError(f"Två repon heter {name}. Exportera dem separat.")
        names.add(name)
        relative = f"repos/{name}.bundle"
        bundles.append({**bundle_repository(repository, destination / relative), "bundle": relative})
        files.append(relative)
    manifest = {
        "created_at": stamp, "bundles": bundles,
        "files": {name: {"bytes": (destination / name).stat().st_size, "sha256": sha256(destination / name)}
                  for name in files},
        "not_included": ["nycklar (skickas separat med transfer-send-keys)",
                         "Codex-, Claude Code- och Hermes-inloggningar (görs på servern)",
                         "ändringar som inte är committade"],
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    return {"export": str(destination), **manifest}


def key_directory():
    folder = os.getenv("JARVIS_FUELTRACKER_WINDOWS_KEY_DIR")
    return Path(folder) if folder else Path(os.environ.get("LOCALAPPDATA", "")) / "JARVIS"


def available_keys(folder=None):
    folder = folder or key_directory()
    return {name: folder / file for name, file in DPAPI_KEYS.items() if (folder / file).is_file()}


def ssh_command(host, name):
    if not HOST_PATTERN.fullmatch(host):
        raise ValueError("Ange servern som användare@värd utan andra tecken.")
    if name not in DPAPI_KEYS:
        raise ValueError("Okänd nyckel.")
    target = f"{SERVER_CREDENTIALS}/{name}"
    # Root-only folder; the file is replaced atomically and never echoed back.
    remote = (f"sudo -n sh -c 'umask 077 && mkdir -p {SERVER_CREDENTIALS} && "
              f"cat > {target}.new && mv -f {target}.new {target}'")
    return ["ssh", "-o", "BatchMode=yes", host, remote]


def send_keys(host, confirm=False, folder=None, read_key=None, run=subprocess.run):
    """Without confirm this only lists what would be sent. Key values are never printed."""
    keys = available_keys(folder)
    plan = {"server": host, "mål": SERVER_CREDENTIALS, "nycklar": sorted(keys)}
    for name in keys:
        ssh_command(host, name)  # Validate everything before anything is sent.
    if not confirm:
        return {**plan, "skickat": [], "status": "förhandsvisning: lägg till --confirm för att skicka"}
    if read_key is None:
        from jarvis.gemini_live import read_dpapi_key as read_key
    sent = []
    for name, path in sorted(keys.items()):
        value = read_key(path)
        if not value or any(not 33 <= ord(character) <= 126 for character in value):
            raise ValueError(f"Nyckeln {name} har ett ogiltigt format och skickades inte.")
        try:
            result = run(ssh_command(host, name), input=value + "\n", capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            result = None
        if result is None or result.returncode != 0:
            raise ValueError(f"Servern tog inte emot {name}. Kontrollera SSH och sudo. Tidigare skickade: {sent}")
        sent.append(name)
    return {**plan, "skickat": sent, "status": "klart"}


SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def verified_files(source):
    """Read the manifest and check every file's size and SHA-256 before anything is used."""
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    for name, info in manifest["files"].items():
        path = (source / name).resolve()
        if not path.is_relative_to(source) or not path.is_file():
            raise ValueError(f"Filen {name} saknas i exporten.")
        if path.stat().st_size != info["bytes"] or sha256(path) != info["sha256"]:
            raise ValueError(f"Filen {name} stämmer inte med manifestet. Överför exporten igen.")
    return manifest


def import_transfer(source, repo=REPO, projects_dir=None):
    """Run on the server. Places data and settings, and clones project bundles. Never overwrites."""
    source = Path(source).resolve()
    manifest = verified_files(source)
    data_files = [name for name in manifest["files"] if not name.startswith("repos/")]
    for name in data_files:
        target = (repo / name).resolve()
        if not target.is_relative_to(repo):
            raise ValueError(f"Ogiltig sökväg i manifestet: {name}")
        if target.exists():
            # One shared database: refuse to mix the laptop's data with data already on the server.
            raise ValueError(f"{name} finns redan på servern. Inget har ändrats.")
    for name in data_files:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, repo / name)
    projects_dir = Path(projects_dir or os.environ.get("JARVIS_PROJECTS_DIR") or Path.home() / "JARVIS-projects")
    cloned, skipped = [], []
    for bundle in manifest["bundles"]:
        name = bundle["repo"]
        if not SAFE_NAME.fullmatch(name):
            raise ValueError("Ogiltigt reponamn i manifestet.")
        target = projects_dir / name
        if name == repo.name or target.exists():
            skipped.append(name)  # JARVIS itself is cloned first, by hand, from its bundle.
            continue
        projects_dir.mkdir(parents=True, exist_ok=True)
        git(projects_dir, "clone", "-q", str(source / bundle["bundle"]), str(target))
        cloned.append(str(target))
    return {"data": data_files, "klonade": cloned, "hoppade_över": skipped}
