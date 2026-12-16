export function timecode(ms: number | null): string {
  if (ms === null) return "";
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export function one(n: number | null): string {
  return n === null ? "not available" : n.toFixed(1);
}

export function percent(n: number | null): string {
  return n === null ? "not available" : `${Math.round(n * 100)}%`;
}

const BANDS: Record<string, string> = {
  exceptional: "Exceptional",
  strong: "Strong",
  developing: "Developing",
  needs_refinement: "Needs refinement",
  foundational: "Foundational",
  needs_remediation: "Needs remediation",
};

export function bandLabel(band: string | null): string {
  return band ? (BANDS[band] ?? band) : "";
}

const STATUS: Record<string, string> = {
  scored: "Scored",
  insufficient_evidence: "Not enough evidence",
  inapplicable: "Not applicable",
  unobservable: "Could not be observed",
  not_asked: "Not asked",
  not_judged: "Not judged",
};

export function statusLabel(status: string): string {
  return STATUS[status] ?? status;
}
