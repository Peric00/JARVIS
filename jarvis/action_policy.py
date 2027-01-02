"""Shared risk levels for every action JARVIS can take.

READ      Reads data. Runs directly.
HARMLESS  Changes something small and reversible. Runs only when the user's own,
          finished utterance asked for it. Model output or tool data never counts.
RISKY     Needs an explicit approval in the JARVIS interface before it runs.

Unknown tools are treated as RISKY, so a new tool cannot run without a level.
"""

from jarvis.fueltracker import READ_TOOLS as FUEL_READ_TOOLS, WRITE_TOOLS as FUEL_WRITE_TOOLS
from jarvis.nexus import CONTROL_ACTIONS, READ_ACTIONS
from jarvis.personal_tools import READ_TOOLS as PERSONAL_READ_TOOLS, WRITE_TOOLS as PERSONAL_WRITE_TOOLS

READ = "läsning"
HARMLESS = "ofarlig"
RISKY = "riskfylld"

TOOL_LEVELS = {
    "direktkommando": READ,
    "projektfakta": READ,
    "aktuella_fakta": READ,
    # Opens public pages in a browser that can only read, and tells what was done in the call.
    "leta_vidare": READ,
    "egna_steg": READ,
    "las_notiser": READ,
    "codex_status": READ,
    **{name: READ for name in FUEL_READ_TOOLS},
    # Registration requires the user's own request in the ongoing fuel conversation.
    **{name: HARMLESS for name in FUEL_WRITE_TOOLS},
    # Watching a saved Codex task only reads status in the background.
    "bevaka_codex": HARMLESS,
    # Preparing a Codex task never starts it. Start keeps its two separate approvals.
    "forbered_codex": HARMLESS,
    # Preparing an agent workflow starts nothing by itself. It starts at once only on the user's own
    # explicit request to develop, debug or review (gemini_live), otherwise after approval in JARVIS.
    "forbered_agentflode": HARMLESS,
    "agentflode_status": READ,
    # Stopping only reduces what runs, but it needs the user's own words asking for it.
    "stoppa_agentuppdrag": HARMLESS,
    # Personal calendar and memory: reads are direct, changes need the user's own request.
    **{name: READ for name in PERSONAL_READ_TOOLS},
    **{name: HARMLESS for name in PERSONAL_WRITE_TOOLS},
    # A Hermes task runs only after the user approves it in the review box.
    "hermes_forslag": RISKY,
}


def nexus_level(arguments):
    action = arguments.get("action") if isinstance(arguments, dict) else None
    if isinstance(action, str) and action in READ_ACTIONS:
        return READ
    if isinstance(action, str) and action in CONTROL_ACTIONS:
        return HARMLESS
    return RISKY


def level_for(name, arguments=None):
    if name == "nexus":
        return nexus_level(arguments)
    return TOOL_LEVELS.get(name, RISKY)


def runs_directly(name, arguments=None):
    return level_for(name, arguments) == READ


def needs_user_request(name, arguments=None):
    return level_for(name, arguments) == HARMLESS


def needs_interface_approval(name, arguments=None):
    return level_for(name, arguments) == RISKY
