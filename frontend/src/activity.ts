// Activity labels for real tool calls reported by the local proxy. Nothing here is simulated:
// a label is only shown between the proxy's "start" and "end" events for that tool.
const toolLabels: Record<string, string> = {
  aktuella_fakta: "Söker på webben",
  leta_vidare: "Söker på webben",
  hermes_forslag: "Förbereder Hermes",
  fuel_biluppslag: "Läser FuelTracker",
  fuel_statistik: "Läser FuelTracker",
  fuel_registrera: "Sparar tankningen",
  fuel_aterstall: "Kontrollerar tankningen",
  kalender_las: "Kollar kalendern",
  kalender_lagg_till: "Uppdaterar kalendern",
  kalender_andra: "Uppdaterar kalendern",
  kalender_ta_bort: "Uppdaterar kalendern",
  minne_sok: "Söker i minnet",
  minne_spara: "Sparar i minnet",
  minne_lar: "Lägger på minnet",
  minne_ratta: "Rättar minnet",
  minne_glom: "Glömmer det du bad om",
  projektfakta: "Läser projektminnet",
  las_notiser: "Läser notiser",
  forbered_codex: "Förbereder ett Codex-uppdrag",
  forbered_agentflode: "Förbereder ett agentflöde",
  codex_status: "Läser uppdragsstatus",
  agentflode_status: "Läser uppdragsstatus",
  bevaka_codex: "Bevakar uppdraget",
  stoppa_agentuppdrag: "Stoppar agentens arbete",
};

export function toolLabel(tool: string, control?: boolean): string | null {
  if (tool === "nexus") return control ? "Styr NEXUS" : "Kontrollerar NEXUS";
  return toolLabels[tool] ?? null;
}

// The searches on the web. Both are shown as Letar; the long one also has steps of its own (see status.ts).
export const isWebSearch = (tool: string) => tool === "aktuella_fakta" || tool === "leta_vidare";

export function failedTool(status?: string): boolean {
  return status === "fel" || status === "tidsgräns";
}
