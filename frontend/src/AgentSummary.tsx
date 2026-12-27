import AgentOrb from "./AgentOrb";
import Icon from "./Icon";
import { isTask, type AgentCard, type AgentId, type AgentOverview } from "./agents";

const ORDER: AgentId[] = ["codex", "claude", "hermes"];
const CARDS: AgentId[] = ["hermes", "codex", "claude"];  // The order of the cards on the agent page.
const NAMES: Record<AgentId, string> = { codex: "Codex", claude: "Claude Code", hermes: "Hermes" };
// Three agents share the width of a phone: the longest statuses get a shorter wording here. The full
// status is read out by VoiceOver and shown on the agent page.
const SHORT: Partial<Record<AgentCard["status"], string>> = { väntar: "Väntar på dig", kontroll: "Kontrollera" };

// The compact strip at the bottom of the home view: the three agents side by side with their real status.
// It is always shown; while the status cannot be read it says so instead of showing anyone as idle.
export default function AgentSummary({ overview, stale, onOpen }: {
  overview: AgentOverview | null;
  stale: boolean;
  onOpen: (agent?: AgentId) => void;  // The agent whose card needs an answer, if any.
}) {
  const cards = new Map<AgentId, AgentCard>(overview?.agenter.map((card) => [card.id, card]) ?? []);
  const label = overview
    ? ORDER.map((id) => `${NAMES[id]}: ${stale ? "status inte aktuell" : cards.get(id)?.statustext ?? "okänd"}`).join(", ")
    : stale ? "Agentstatus kan inte läsas" : "Agentstatus hämtas";
  // Approvals and checks are handled on the agent page; here they only draw attention.
  const approvals = stale ? 0 : (overview?.agenter ?? []).reduce((sum, card) => sum + card.godkännanden, 0);
  const checks = !stale && (overview?.agenter ?? []).some((card) => card.status === "kontroll");
  const attention = approvals ? (approvals === 1 ? "1 godkännande väntar" : `${approvals} godkännanden väntar`)
    : checks ? "Något behöver kontrolleras" : "";
  const asking = !attention ? undefined
    : CARDS.find((id) => approvals ? cards.get(id)?.godkännanden : cards.get(id)?.status === "kontroll");
  return (
    <button type="button" className="agent-summary" data-stale={stale} data-attention={!!attention} onClick={() => onOpen(asking)}
      aria-label={`AI-agenter. ${label}.${attention ? ` ${attention}.` : ""} Öppna agentöversikten`}>
      {attention && <span className="agent-summary-attention" aria-hidden="true">{attention}<Icon name="chevron" size={12} /></span>}
      <span className="agent-summary-row" aria-hidden="true">
        {ORDER.map((id) => {
          const card = cards.get(id);
          const status = !overview || stale ? "okänd" : card?.status ?? "okänd";
          const text = !overview ? (stale ? "Okänt läge" : "Hämtar …") : stale ? "Inte aktuell" : (card && SHORT[card.status]) ?? card?.statustext ?? "Status okänd";
          const project = overview && !stale && isTask(card?.uppdrag ?? null) ? (card!.uppdrag as { projektnamn: string }).projektnamn : "";
          return (
            <span key={id} className="agent-chip" data-agent={id} data-status={status}>
              <AgentOrb id={id} />
              <span className="agent-chip-text">
                <strong>{NAMES[id]}</strong>
                <span className="agent-chip-status">{text}</span>
                {project && <span className="agent-chip-project clamp one">{project}</span>}
              </span>
            </span>
          );
        })}
      </span>
    </button>
  );
}
