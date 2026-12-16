import type { Metric, MetricsView } from "../../types/practice";

const ORDER = [
  "response_duration",
  "speech_active",
  "gross_wpm",
  "articulation_rate",
  "pause_count",
  "pause_longest",
  "pause_ratio",
  "filler_count",
  "filler_rate",
  "filler_candidates",
  "repetitions",
  "pitch_range",
  "energy_range",
];

export function MetricsTable({ data }: { data: MetricsView }) {
  const metrics = data.metrics as Record<string, Metric>;
  const rows = ORDER.map((id) => metrics[id]).filter((m): m is Metric => m !== undefined);
  const usual = data.usual;
  const hasUsual = Object.keys(usual).length > 0;
  const sampleSpeech = (data.quality as { stt?: { provider?: string } }).stt?.provider === "fixture";
  return (
    <section aria-label="Delivery measurements">
      <h3>
        Delivery measurements <span className="muted">(measured on this computer, v{data.version})</span>
      </h3>
      {data.low_evidence.length > 0 && (
        <p className="notice" role="note">
          Treat these with caution: {data.low_evidence.join("; ")}.
        </p>
      )}
      <table className="checks">
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col">Value</th>
            <th scope="col">How it is calculated</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <tr key={m.id}>
              <th scope="row">{m.label}</th>
              <td>
                {m.value === null ? `Not available (${m.reason ?? "no data"})` : `${m.value} ${m.unit}`}
                {usual[m.id] && (
                  // Under the value, not in a column of its own: the two are read together,
                  // and the table still fits a phone-width screen.
                  <span className="usual">
                    Your usual: {usual[m.id].median} {m.unit}{" "}
                    <span className="muted">(from {usual[m.id].count} earlier answers)</span>
                  </span>
                )}
              </td>
              <td className="muted">
                {m.formula}
                {m.value !== null && m.reason ? `. ${m.reason}` : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        {hasUsual
          ? `“Your usual” is the middle value of your own earlier spoken answers (the 20 most recent at most)${
              sampleSpeech ? ", here from sample speech only" : ""
            }. It is a personal reference, not a target, and nothing here is compared with other people.`
          : `Your usual values appear here once ${data.usual_min_answers} earlier spoken answers have been measured. Nothing is compared with other people.`}
      </p>
    </section>
  );
}
