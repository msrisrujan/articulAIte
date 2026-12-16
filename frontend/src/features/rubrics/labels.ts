import type { RubricVersionSummary } from "../../types/practice";

export const ANCHOR_LEVELS = ["0", "2", "4", "6", "8", "10"] as const;
export const EVIDENCE_KINDS = [
  { id: "transcript", label: "What was said (transcript)" },
  { id: "metric", label: "Measurements such as pace and pauses" },
  { id: "source", label: "Approved knowledge base sources" },
  { id: "question_objective", label: "The question's objectives" },
] as const;
export const JUDGES = [
  { id: "domain", label: "Domain judge (is it right?)" },
  {
    id: "articulation",
    label: "Articulation judge (is it clear and well built?)",
  },
  {
    id: "presentation",
    label: "Presentation judge (does it serve the purpose and audience?)",
  },
  { id: "acoustic", label: "Delivery judge (from the measurements)" },
] as const;

const MODES: Record<string, string> = {
  technical_deep_dive: "Technical deep dive",
  technical_teach_back: "Technical teach-back",
  system_design_defense: "System design defense",
  impromptu: "Impromptu articulation",
  leadership_scenario: "Leadership scenario",
  behavioral_interview: "Behavioral interview",
  executive_briefing: "Executive briefing",
  presentation_rehearsal: "Presentation rehearsal",
  baseline: "Baseline check",
  mock_interview: "Full mock interview",
};

export function modeLabel(mode: string): string {
  return MODES[mode] ?? mode.replaceAll("_", " ");
}

export function modeList(modes: string[]): string {
  return modes.length ? modes.map(modeLabel).join(", ") : "no practice mode yet";
}

export function originLabel(origin: string): string {
  return origin === "seed" ? "Built in" : origin === "studio" ? "Made here" : origin;
}

export function versionStatus(v: Pick<RubricVersionSummary, "status" | "active">): string {
  if (v.status === "draft") return "Draft (editable)";
  return v.active ? "Published, in use" : "Published";
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/** Weights are shown to at most two decimals so floating sums read cleanly. */
export function weightText(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

export function sums100(n: number): boolean {
  return Math.abs(n - 100) < 1e-9;
}
