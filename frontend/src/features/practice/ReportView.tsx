import { Link } from "react-router-dom";
import type { Basis, EvidenceItem, Metric, Report, ReportCriterion } from "../../types/practice";
import { categoryLabel, locatorWhere, partLabel } from "../knowledge/labels";
import { bandLabel, one, percent, statusLabel, timecode } from "./format";
import { Button } from "@/components/ui/button";

const VERDICTS: Record<string, string> = {
  supported: "Supported",
  contradicted: "Contradicted",
  unverified: "Not verified",
};

interface Props {
  report: Report;
  metrics: Record<string, Metric> | null;
  canPlay: boolean;
  onSeek: (ms: number) => void;
  onShowSegment: (segmentId: string) => void;
}

export function ReportView({ report, metrics, canPlay, onSeek, onShowSegment }: Props) {
  const s = report.score;
  const names = new Map(report.criteria.map((c) => [c.id, c.name]));
  const claims = report.claim_checks ?? [];
  const sources = report.sources ?? [];

  function evidenceItem(e: EvidenceItem, key: string | number) {
    if (e.kind === "metric") {
      const m = e.metric_id ? metrics?.[e.metric_id] : undefined;
      return (
        <li key={key}>
          Measured: {m?.label ?? e.metric_id} = {e.metric_value} {m?.unit ?? ""}
        </li>
      );
    }
    const seekable = canPlay && e.start_ms !== null;
    return (
      <li key={key}>
        <q>{e.quote}</q>{" "}
        {seekable ? (
          <Button type="button" className="link" onClick={() => onSeek(e.start_ms as number)}>
            Play from {timecode(e.start_ms)}
          </Button>
        ) : (
          e.segment_id && (
            <Button type="button" className="link" onClick={() => onShowSegment(e.segment_id as string)}>
              Show in transcript
            </Button>
          )
        )}
        {e.edited && <span className="muted"> (from your corrected transcript)</span>}
      </li>
    );
  }

  /** What a verdict was checked against. A source links to the exact excerpt in the knowledge base. */
  function basisLine(b: Basis | null | undefined) {
    if (!b) return null;
    if (b.kind === "answer_key") {
      return <p className="muted">Checked against the answer key for this question.</p>;
    }
    const place = partLabel(b.ordinal, b.where);
    return (
      <p>
        <span className="label">Checked against </span>
        {b.source_id ? (
          <Link to={`/knowledge/${b.source_id}${b.ordinal === null ? "" : `?part=${b.ordinal}`}`}>
            {b.title ?? "your source"}
            {place ? `, ${place}` : ""}
          </Link>
        ) : (
          (b.title ?? "your source")
        )}{" "}
        <span className="muted">({categoryLabel(b.category).toLowerCase()})</span>
        {b.quote && (
          <>
            : <q>{b.quote}</q>
          </>
        )}
      </p>
    );
  }

  function criterionItem(c: ReportCriterion) {
    const scoreText = !c.applicable
      ? "Not assessed"
      : c.score !== null
        ? `${c.score} / 10`
        : statusLabel(c.status === "scored" ? "insufficient_evidence" : c.status);
    return (
      <li key={c.id} className="criterion">
        <h4>
          {c.name} <span className="score-chip">{scoreText}</span>{" "}
          <span className="muted">
            weight {c.weight}
            {c.required ? ", required" : ""}
          </span>
        </h4>
        {c.note && <p className="muted">{c.note}</p>}
        {c.rationale && <p>{c.rationale}</p>}
        {c.evidence.length > 0 && (
          <>
            <p className="label">Evidence</p>
            <ul className="evidence">
              {c.evidence.map((e, i) => evidenceItem(e, e.id ?? i))}
            </ul>
          </>
        )}
        {c.rejected_evidence > 0 && (
          <p className="muted">
            {c.rejected_evidence} quoted item(s) from the judge were not found in your answer and were discarded.
          </p>
        )}
        {c.missing.length > 0 && (
          <>
            <p className="label">What was missing</p>
            <ul>
              {c.missing.map((m, i) => (
                <li key={i}>{m}</li>
              ))}
            </ul>
          </>
        )}
        {c.action && (
          <p>
            <span className="label">Next time: </span>
            {c.action}
          </p>
        )}
      </li>
    );
  }

  return (
    <div className="report">
      {report.is_fixture && (
        <p className="notice" role="note">
          <strong>Sample data.</strong> The app is in mock mode, so no model judged this answer. The scores and
          coaching below are placeholders, not an assessment.
        </p>
      )}
      <div className="score-block">
        {s.published && s.final !== null ? (
          <p className="score-line">
            <span className="score-big">{one(s.final)}</span> / 100
            <span className="score-chip">{bandLabel(s.readiness ?? s.band)}</span>
          </p>
        ) : (
          <p className="score-line">
            <strong>Overall score withheld.</strong>
          </p>
        )}
        {s.cap_applied && (
          <p>
            <strong>Capped at {one(s.final)}</strong> because of a confirmed technical error (uncapped score{" "}
            {one(s.raw)}). {s.cap_reason}
          </p>
        )}
        {!s.published && s.withheld_reasons.length > 0 && (
          <ul>
            {s.withheld_reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        )}
        <p className="muted">
          Coverage {percent(s.coverage)} of rubric weight ({s.assessed_count} of {s.applicable_count} criteria
          assessed){!s.published && s.raw !== null ? `; average on assessed criteria ${one(s.raw)}` : ""}. Rubric{" "}
          {report.rubric.id} {report.rubric.version}
          {report.rubric.status === "draft" ? " (draft, not calibrated)" : ""}. Scores are rehearsal feedback, not
          hiring predictions.
        </p>
        {report.input_mode === "text" && <p className="muted">Typed answer: delivery was not assessed.</p>}
      </div>

      {report.critical_errors.length > 0 && (
        <section aria-label="Technical errors">
          <h3>Technical errors</h3>
          <ul className="plain">
            {report.critical_errors.map((e, i) => (
              <li key={i} className="criterion">
                <p>
                  <strong>{e.confirmed ? "Confirmed error" : "Possible error (not confirmed)"}:</strong> {e.claim}
                </p>
                <p>{e.explanation}</p>
                {!e.confirmed && e.provisional_reason && (
                  <p className="muted">Not used to cap the score: {e.provisional_reason}.</p>
                )}
                <ul className="evidence">{evidenceItem(e.evidence, "claim")}</ul>
                {basisLine(e.source)}
              </li>
            ))}
          </ul>
        </section>
      )}

      {claims.length > 0 && (
        <section aria-label="Claims checked">
          <h3>Claims checked</h3>
          <p className="muted">
            Factual claims in your answer, set against your approved sources and the answer key. The app accepts
            “supported” or “contradicted” only when it can find the passage the judge pointed to. “Not verified” means
            nothing it found settles the claim either way. It is not a mark against you.
          </p>
          <ul className="plain">
            {claims.map((c, i) => (
              <li key={i} className="criterion">
                <p>
                  <strong>{VERDICTS[c.verdict] ?? c.verdict}:</strong> {c.claim}
                </p>
                {c.explanation && <p>{c.explanation}</p>}
                <p className="label">What you said</p>
                <ul className="evidence">{evidenceItem(c.evidence, "said")}</ul>
                {basisLine(c.basis)}
                {c.downgraded_reason && (
                  <p className="muted">
                    The judge called this {VERDICTS[c.judge_verdict]?.toLowerCase() ?? c.judge_verdict}, but{" "}
                    {c.downgraded_reason}.
                  </p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {sources.length > 0 && (
        <details>
          <summary>
            {sources.length} excerpt{sources.length === 1 ? "" : "s"} from your sources {sources.length === 1 ? "was" : "were"}{" "}
            sent to the judge
          </summary>
          <ul>
            {sources.map((x) => (
              <li key={x.chunk_id}>
                <Link to={`/knowledge/${x.source_id}${x.locator.ordinal == null ? "" : `?part=${x.locator.ordinal}`}`}>
                  {x.title}
                  {partLabel(x.locator.ordinal, locatorWhere(x.locator))
                    ? `, ${partLabel(x.locator.ordinal, locatorWhere(x.locator))}`
                    : ""}
                </Link>{" "}
                <span className="muted">({categoryLabel(x.category).toLowerCase()})</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {report.coach && (
        <section aria-label="Coaching">
          <h3>Coaching</h3>
          <p>{report.coach.headline}</p>
          {report.coach.priorities.length > 0 && (
            <>
              <p className="label">Work on next</p>
              <ol>
                {report.coach.priorities.map((p, i) => (
                  <li key={i}>
                    <strong>{names.get(p.criterion_id) ?? p.criterion_id}:</strong> {p.issue} {p.why_it_matters}{" "}
                    <em>{p.next_step}</em>
                  </li>
                ))}
              </ol>
            </>
          )}
          {report.coach.strengths.length > 0 && (
            <>
              <p className="label">What worked</p>
              <ul>
                {report.coach.strengths.map((p, i) => (
                  <li key={i}>
                    <strong>{names.get(p.criterion_id) ?? p.criterion_id}:</strong> {p.text}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p>
            <span className="label">
              Drill ({report.coach.drill.minutes} min): {report.coach.drill.title}.{" "}
            </span>
            {report.coach.drill.instructions}
          </p>
          {report.coach.stronger_answer_outline.length > 0 && (
            <>
              <p className="label">A stronger structure</p>
              <ol>
                {report.coach.stronger_answer_outline.map((p, i) => (
                  <li key={i}>{p}</li>
                ))}
              </ol>
            </>
          )}
        </section>
      )}

      <section aria-label="Criteria">
        <h3>Criteria</h3>
        <ul className="plain">
          {report.criteria.map(criterionItem)}
        </ul>
      </section>

      {report.notes.length > 0 && (
        <section aria-label="Notes">
          <h3>Notes</h3>
          <ul>
            {report.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
