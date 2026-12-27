"""Agent results for the interface and the voice: what was done, verified facts and previews.

Everything comes from the existing task and workflow registers. Summaries and test results are
the agent's own report and are labelled as such; commits and changed files are read from Git by
the worker. A preview is only shown when one was actually built (see preview.py).
"""

import re

from .agent_outcome import SAY_THE_RESULT
from .agent_routing import limits_in, plan_work
from .agent_workflow import AgentWorkflows, STEP_NAMES
from .codex_tasks import safe_text
from .plain_text import without_code
from .verification import is_basic

HEX_ID = re.compile(r"[a-f0-9]{32}")
APPROVAL_NOTE = "Godkänt i JARVIS-gränssnittet"


def _task_result(task):
    result = task.get("result") or {}
    preview = result.get("preview") or {}
    return {
        "uppdrag": task["id"],
        "agent": task.get("agent", "codex"),
        "typ": task.get("kind", "implement"),
        "sammanfattning": without_code(safe_text(result.get("summary") or ""))[:600],
        "tester": result.get("tests_status"),
        "testkörningar": [safe_text(test)[:160] for test in (result.get("tests") or [])[:8]],
        "testkälla": ("JARVIS körde projektets kontroller själv." if result.get("tests_source", "").startswith("JARVIS") else
                      "Agentens egen rapport. Separata acceptanskontroller redovisas för sig."
                      if result.get("verification") else "Agentens egen rapport; JARVIS har inte kört om testerna."),
        "kontroll": result.get("verification"),
        "commit": result.get("git_commit"),
        "commits": result.get("commits") or [],
        "ändrade_filer": result.get("changed_files") or [],
        "antal_ändrade_filer": result.get("changed_files_total", len(result.get("changed_files") or [])),
        "mapp": task.get("target"),
        "planversion": task.get("plan_version"),
        "förhandsvisning": preview.get("url") if preview.get("status") == "klar" else None,
        "förhandsvisning_saknas": None if preview.get("status") == "klar" else preview.get("reason"),
    }


def correction_view(task):
    """The one correction round after JARVIS' own checks failed, or None when there was none."""
    saved = task.get("correction")
    receipt = (task.get("result") or {}).get("verification") or {}
    if not saved and not receipt.get("corrected"):
        return None
    saved = saved or {"status": receipt.get("status")}  # Older tasks: only that a round took place is known.
    if saved.get("status"):
        outcome = {"passed": "godkänd", "failed": "underkänd"}.get(saved["status"], "ej bedömd")
    else:
        outcome = "pågår" if task["status"] in {"starting", "running"} else "avbruten"
    return {"utfall": outcome, "start": saved.get("started"), "slut": saved.get("finished"),
            "fel": [{"namn": safe_text(str(failure.get("name")))[:100],
                     "utdrag": safe_text(str(failure.get("excerpt") or ""))[:2000]}
                    for failure in saved.get("failures", [])[:8]]}


def result_for_notice(tasks, notice):
    """The verified result behind a Codex or agent-workflow notice, or None."""
    if not notice or notice.get("source") not in {"codex", "agent"}:
        return None
    project_id = notice["project"]
    try:
        project = tasks.manager.get_project(project_id)
        if notice["source"] == "codex":
            task_ids = [notice["task"]]
            workflow = None
        else:
            workflow = AgentWorkflows(tasks).get(project_id, notice["task"])
            task_ids = list(reversed(workflow["tasks"]))
        task = next((tasks.get(project_id, task_id) for task_id in task_ids
                     if tasks.get(project_id, task_id).get("result")), None)
    except (ValueError, KeyError):
        return None
    if task is None:
        return None
    result = _task_result(task)
    result.update(projekt=project_id, projektnamn=project.get("name", project_id),
                  flöde=without_code(safe_text(workflow.get("summary") or ""))[:600] if workflow else None,
                  status=notice.get("state"))
    return result


def latest_preview(tasks, project_id):
    """The newest built preview in a project, so an open preview can be refreshed."""
    for task in tasks.list_tasks(project_id):
        preview = (task.get("result") or {}).get("preview") or {}
        if preview.get("status") == "klar" and preview.get("url"):
            return {"projekt": project_id, "uppdrag": task["id"], "url": preview["url"],
                    "commit": preview.get("commit")}
    return None


def special_limits(tasks, project_id, workflow):
    """Words in the request or its plan that need a separate approval: deletion, push, publishing, production,
    firmware, payments or secrets. Empty for ordinary code work and for read-only steps."""
    if not any(step.startswith("codex:") for step in workflow["steps"]):
        return []
    plan = tasks.manager.get_plan(project_id, workflow["plan_version"])
    return limits_in((workflow.get("description") or "") + "\n" + plan_work(plan["content"]))


def pending_workflows(tasks):
    """Prepared agent workflows that wait for the user's explicit approval in the interface."""
    workflows = AgentWorkflows(tasks)
    pending = []
    for project in tasks.manager.list_projects():
        for workflow in workflows.list(project["id"]):
            if workflow["status"] != "prepared":
                continue
            first = tasks.get(project["id"], workflow["tasks"][0])
            pending.append({
                "projekt": project["id"], "projektnamn": project["name"], "flöde": workflow["id"],
                "planversion": workflow["plan_version"], "mapp": workflow["target"],
                "befintligt_projekt": workflow["existing"] or workflow["steps"][0] != "codex:implementera",
                "steg": [STEP_NAMES.get(step, step) for step in workflow["steps"]],
                "agent": workflow["steps"][0].split(":")[0], "skapad": workflow["created_at"],
                "beskrivning": safe_text(workflow.get("description") or "")[:600],
                "instruktion": safe_text(first["prompt"]),
                "testprofil": (not is_basic(workflow.get("mandate", {}).get("checks"))
                               if any(s.startswith("codex:") for s in workflow["steps"]) else None),
                "research": workflow.get("research"),
                "särskilt": special_limits(tasks, project["id"], workflow),
                "rundor": workflow["rounds"], "skäl": workflow["reason"],
            })
    return sorted(pending, key=lambda item: item["skapad"])  # The oldest question first.


def start_workflow(tasks, project_id, workflow_id, note=APPROVAL_NOTE, special=False):
    """Start after the user's explicit approval: the Godkänn button, or the user's own explicit voice request.

    special=True only when the user has also approved the limits shown by special_limits, separately."""
    workflow = AgentWorkflows(tasks).get(project_id, workflow_id)
    limits = [] if special or workflow["status"] != "prepared" else special_limits(tasks, project_id, workflow)
    if limits:
        raise ValueError("Uppdraget kräver ett separat godkännande: " + ", ".join(limits) + ".")
    # The shown folder is part of what the user approved, also for an existing project.
    return AgentWorkflows(tasks).start(project_id, workflow_id, note, confirm=True,
                                       allow_existing=True if workflow["target"] else False)


def reject_workflow(tasks, project_id, workflow_id):
    """Close a prepared workflow without starting anything. Its record stays as history."""
    workflows = AgentWorkflows(tasks)
    workflow = workflows.get(project_id, workflow_id)
    if workflow["status"] != "prepared":
        raise ValueError("Flödet har redan startats eller stängts.")
    for task_id in workflow["tasks"]:
        if tasks.get(project_id, task_id)["status"] == "prepared":
            tasks._update(project_id, task_id, status="cancelled", error="Avvisat av användaren.")
    workflow.update(status="rejected", summary="Avvisat av användaren innan start.")
    workflows._save(project_id, workflow)
    return workflow


def presentation_prompt(result):
    """Instruction for Gemini when the user opened a finished agent result."""
    facts = [f"Projekt: {result['projektnamn']} (projekt-ID {result['projekt']}, godkänd planversion "
             f"{result['planversion']})."]
    if result["sammanfattning"]:
        facts.append(f"Agentens sammanfattning: {result['sammanfattning']}")
    if result.get("flöde"):
        facts.append(f"Flödets utfall: {result['flöde']}")
    tests = {"passed": "godkända", "failed": "misslyckade", "not_run": "inte körda"}.get(result["tester"])
    if tests:
        facts.append(f"Tester enligt agentens rapport: {tests}.")
    proof = result.get("kontroll") or {}
    if proof.get("scope") == "grundkontroll":
        facts.append("JARVIS kontrollerade filer och syntax före commit, men körde inte testerna.")
    elif proof.get("unchanged") and proof.get("status") == "passed":
        facts.append("Inga filer ändrades. JARVIS körde själv projektets kontroller på den oförändrade koden och de "
                     "godkändes.")
    elif proof.get("scope") == "projekttest" and proof.get("status") == "passed":
        facts.append("JARVIS körde själv projektets tester på denna commit och de godkändes.")
    elif proof.get("status") == "passed" and proof.get("commit") == result.get("commit") and result.get("commit"):
        facts.append(f"JARVIS verifierade separat {proof['total']} acceptanskontroller på denna commit.")
    if result["commit"]:
        facts.append(f"Ny commit bekräftad i Git, {result['antal_ändrade_filer']} ändrade filer.")
    own_tests = proof.get("scope") == "projekttest" and proof.get("status") == "passed"
    source = "" if own_tests else "Säg att testresultatet är agentens egen rapport. "
    facts.append("En förhandsvisning visas bredvid orben." if result["förhandsvisning"]
                 else "Ingen förhandsvisning finns för det här resultatet.")
    return ("Användaren vill höra om ett färdigt agentuppdrag. Berätta först, kort och muntligt på "
            "svenska, vad agenten har gjort och hur det gick, utifrån fakta nedan. " + SAY_THE_RESULT +
            "Läs inte upp filnamn, "
            "id-nummer eller listor. " + source + "Fråga sedan om "
            "användaren vill ändra något. Önskemål om ändringar i det här resultatet förbereds med "
            "forbered_agentflode typ ändra för just det här projektet, direkt när användaren ber om det. "
            + " ".join(facts))
