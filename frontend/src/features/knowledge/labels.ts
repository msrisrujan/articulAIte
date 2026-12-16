import type { SourceView } from "../../types/practice";

const TYPES: Record<string, string> = {
  pdf: "PDF",
  docx: "Word document",
  txt: "Text file",
  md: "Markdown file",
  pasted: "Pasted text",
};

export function typeLabel(sourceType: string): string {
  return TYPES[sourceType] ?? sourceType;
}

export const CATEGORIES: { id: "user_notes" | "authoritative"; label: string }[] = [
  { id: "user_notes", label: "My own notes" },
  { id: "authoritative", label: "Reference material I trust" },
];

export function categoryLabel(category: string | null): string {
  if (category === "authoritative") return "Reference material";
  if (category === "user_notes") return "Your notes";
  return category ?? "";
}

export const CATEGORY_HELP =
  "Reference material can confirm a technical error, and a confirmed error lowers the score. " +
  "Your own notes can support or question what you said, but they never lower a score.";

/** One word for where a source stands, never shown by colour alone. */
export function statusLabel(s: Pick<SourceView, "parse_status" | "approved">): string {
  if (s.parse_status !== "parsed") return "No text found";
  return s.approved ? "Approved" : "Waiting for your review";
}

export function when(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });
}

/** Where an excerpt sits in its source: "Part 3, page 2, under “Retries”". */
export function partLabel(ordinal: number | null | undefined, where: string): string {
  const part = ordinal === null || ordinal === undefined ? "" : `Part ${ordinal + 1}`;
  return [part, where].filter(Boolean).join(", ");
}

/** The same wording the server uses for an excerpt's place: "page 3, under “Retries”". */
export function locatorWhere(locator: { page?: number | null; heading?: string | null }): string {
  const bits: string[] = [];
  if (locator.page) bits.push(`page ${locator.page}`);
  if (locator.heading) bits.push(`under “${locator.heading}”`);
  return bits.join(", ");
}
