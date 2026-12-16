import type { ComparisonAttempt, TurnComparison } from "../../types/practice";
import { one, percent } from "./format";

const METRIC_LABELS: Record<string, [string, string]> = {
  response_duration: ["Answer length", "s"],
  gross_wpm: ["Pace", "words/min"],
  pause_ratio: ["Pause ratio", ""],
  filler_rate: ["Filler rate", "% of words"],
  pitch_range: ["Pitch variation", "semitones"],
};

/** A change in words and sign, never by colour alone. */
export function change(delta: number | null | undefined, digits = 1): string {
  if (delta === null || delta === undefined) return "not available";
  if (Math.abs(delta) < 0.05) return "no change";
  return `${delta > 0 ? "up" : "down"} ${Math.abs(delta).toFixed(digits)}`;
}

function why(prev: ComparisonAttempt, cur: ComparisonAttempt): string {
  if (prev.is_fixture !== cur.is_fixture) return "sample data and real feedback are not compared";
  if (prev.input_mode !== cur.input_mode) return "typed and spoken answers are not compared";
  return "the rubric changed between these attempts";
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function ComparisonTable({ data, currentAttemptId }: { data: TurnComparison; currentAttemptId?: string }) {
  const rows = data.attempts;
  if (rows.length < 2) return null;
  const last = rows[rows.length - 1];
  const prev = rows[rows.length - 2];
  return (
    <section aria-label="Attempts at this question">
      <h2>Your attempts at this question</h2>
      <p className="muted">
        A change is shown only between attempts judged the same way: same rubric version and both spoken or both
        typed. Two or three attempts are a snapshot, not a trend.
      </p>
      <div className="table-scroll" tabIndex={0} role="group" aria-label="Attempts table, scrolls sideways on a narrow screen">
        <table className="data">
          <thead>
            <tr>
              <th scope="col">Attempt</th>
              <th scope="col">Answered</th>
              <th scope="col">Score</th>
              <th scope="col">Coverage</th>
              <th scope="col">Change from the attempt before</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.attempt_id}>
                <th scope="row">
                  {i + 1}
                  {r.attempt_id === currentAttemptId ? " (shown above)" : ""}
                  <br />
                  <span className="muted">{when(r.created_at)}</span>
                </th>
                <td>
                  {r.input_mode === "voice" ? "Spoken" : "Typed"}
                  {r.is_fixture ? " · sample data" : ""}
                </td>
                <td>{r.score?.published && r.score.final !== null ? one(r.score.final) : "Withheld"}</td>
                <td>{percent(r.score?.coverage ?? null)}</td>
                <td>
                  {i === 0
                    ? "First attempt"
                    : r.comparable_with_previous
                      ? change(r.delta?.final)
                      : `Not comparable: ${why(rows[i - 1], r)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {last.comparable_with_previous && last.delta && (
        <>
          <h3>Latest attempt against the one before</h3>
          <div
            className="table-scroll"
            tabIndex={0}
            role="group"
            aria-label="Latest attempt against the one before, scrolls sideways on a narrow screen"
          >
            <table className="data">
              <thead>
                <tr>
                  <th scope="col">Criterion or measurement</th>
                  <th scope="col">Before</th>
                  <th scope="col">Latest</th>
                  <th scope="col">Change</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(last.criteria).map(([id, score]) => (
                  <tr key={id}>
                    <th scope="row">{data.criterion_names[id] ?? id}</th>
                    <td>{prev.criteria[id] ?? "not enough evidence"}</td>
                    <td>{score ?? "not enough evidence"}</td>
                    <td>{change(last.delta?.criteria[id], 0)}</td>
                  </tr>
                ))}
                {Object.entries(last.metrics).map(([id, value]) => {
                  const [label, unit] = METRIC_LABELS[id] ?? [id, ""];
                  const digits = id === "pause_ratio" ? 2 : 1;
                  return (
                    <tr key={id}>
                      <th scope="row">
                        {label}
                        {unit ? ` (${unit})` : ""}
                      </th>
                      <td>{prev.metrics[id] ?? "not available"}</td>
                      <td>{value ?? "not available"}</td>
                      <td>{change(last.delta?.metrics[id], digits)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="muted">
            For measurements, a change is only a change: faster or slower is not better or worse by itself.
          </p>
        </>
      )}
    </section>
  );
}
