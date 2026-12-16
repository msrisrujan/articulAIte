import { useId } from "react";
import type { QuickFeedback as Quick } from "../../types/practice";
import { bandLabel, one } from "./format";
import { Badge } from "@/components/ui/badge";

interface Props {
  quick: Quick;
  fullFeedbackShown?: boolean; // the full feedback (#full-feedback) is on the page
}

/**
 * The few things to change on the next try, shown as soon as the judges finish. The app picks
 * them from the judges' own judgments (backend app/domain/quick.py); the full report follows.
 */
export function QuickFeedback({ quick, fullFeedbackShown }: Props) {
  const titleId = useId();
  const s = quick.score;
  return (
    <section className="card quick-feedback" aria-labelledby={titleId}>
      <div className="quick-head">
        <h2 id={titleId}>Quick feedback</h2>
        {quick.pending ? (
          <Badge variant="secondary" role="status">
            Full report on its way
          </Badge>
        ) : (
          fullFeedbackShown && <a href="#full-feedback">Full feedback</a>
        )}
      </div>
      {quick.is_fixture && (
        <p className="notice" role="note">
          <strong>Sample data.</strong> These points are placeholders from mock mode, not an assessment.
        </p>
      )}
      <p className="quick-score">
        {s.published && s.final !== null ? (
          <>
            <span className="quick-score-number">{one(s.final)}</span> / 100
            <span className="score-chip">{bandLabel(s.readiness ?? s.band)}</span>
            {s.cap_applied && <span className="muted">capped by a confirmed technical error</span>}
          </>
        ) : (
          <>
            <strong>Overall score withheld</strong>
            <span className="muted">
              {s.assessed_count} of {s.applicable_count} criteria assessed
            </span>
          </>
        )}
      </p>

      <h3>Fix first</h3>
      {quick.fixes.length > 0 ? (
        <ol className="quick-list">
          {quick.fixes.map((f) => (
            <li key={f.criterion_id}>
              <p className="quick-item-title">
                <strong>{f.name}</strong>{" "}
                <span className="score-chip">{f.score !== null ? `${f.score} / 10` : "No evidence yet"}</span>
              </p>
              <p>{f.next_step}</p>
              {f.gap && (
                <p className="muted">
                  <span className="label">Missing: </span>
                  {f.gap}
                </p>
              )}
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">Nothing scored below 8 out of 10. Keep the same shape and try a harder question.</p>
      )}

      {quick.keep && (
        <>
          <h3>Keep doing</h3>
          <p>
            <strong>{quick.keep.name}</strong> <span className="score-chip">{quick.keep.score} / 10</span>
            {quick.keep.quote && (
              <>
                {" "}
                <q>{quick.keep.quote}</q>
              </>
            )}
          </p>
        </>
      )}
    </section>
  );
}
