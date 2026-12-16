import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, apiDelete, apiGet } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { Deleted, Report, ReportTurn, SessionReport } from "../../types/practice";
import { bandLabel, one, percent } from "../practice/format";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function scoreLine(t: ReportTurn): string {
  if (t.status === "SKIPPED") return "Skipped";
  if (t.attempt_id === null) return "Not answered";
  if (t.attempt_status === "FAILED") return "The answer could not be processed";
  if (t.score === null) return t.attempt_status === "EVALUATING" ? "Being assessed…" : "No feedback yet";
  if (!t.score.published || t.score.final === null) return "Overall score withheld";
  const band = bandLabel(t.score.readiness);
  return `${one(t.score.final)} / 100${band ? ` · ${band}` : ""}${t.score.cap_applied ? " · capped" : ""}`;
}

export function SessionReportPage() {
  const { sessionId = "" } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<SessionReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setData(await apiGet<SessionReport>(`/sessions/${sessionId}/report`));
  }, [sessionId]);

  useEffect(() => {
    load().catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load the report."));
  }, [load]);

  // While answers are still being assessed, keep the page current.
  const waiting = data !== null && data.awaiting_feedback > 0 && data.session.status === "COMPLETED";
  useEffect(() => {
    if (!waiting) return;
    const id = window.setInterval(() => void load().catch(() => undefined), 2000);
    return () => window.clearInterval(id);
  }, [waiting, load]);

  async function remove() {
    try {
      await apiDelete<Deleted>(`/sessions/${sessionId}?confirm=true`);
      navigate("/history");
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not delete the session.");
    }
  }

  if (!data) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Session report</h1>
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : (
          <p>Loading…</p>
        )}
      </section>
    );
  }

  const s = data.session;
  const running = s.status !== "COMPLETED";
  const sample = data.turns.some((t) => t.is_fixture);
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Session report</h1>
      <p className="muted">
        {s.mode_label} · {when(s.created_at)} · {Math.max(1, Math.round(s.active_seconds / 60))} min of practice ·{" "}
        {running ? "still in progress" : "finished"}
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {sample && (
        <p className="notice" role="note">
          <strong>Sample data.</strong> Some or all feedback here is placeholder output from mock mode or the test
          speech provider, not an assessment.
        </p>
      )}
      {data.feedback_deferred && (
        <p className="notice" role="note">
          Feedback for this session is held until you finish it.{" "}
          <Link to={`/practice/${s.id}`}>Go back to the session</Link>.
        </p>
      )}
      {waiting && (
        <p className="notice" role="status" aria-live="polite">
          {data.awaiting_feedback} answer(s) are being assessed. This page updates by itself.
        </p>
      )}

      <div className="row">
        {running && <Link to={`/practice/${s.id}`}>Continue this session</Link>}
        {!data.feedback_deferred && (
          <>
            <a href={`/api/v1/sessions/${s.id}/export?format=md`} download>
              Export as Markdown
            </a>
            <a href={`/api/v1/sessions/${s.id}/export?format=json`} download>
              Export as JSON
            </a>
          </>
        )}
        <ConfirmButton
          label="Delete session"
          question="Delete this session with its recordings, transcripts, measurements and feedback? This cannot be undone."
          confirmLabel="Delete session permanently"
          onConfirm={remove}
        />
      </div>

      <h2>Answers</h2>
      <ol className="plain">
        {data.turns.map((t) => {
          const report = t.report as Report | null;
          return (
            <li key={t.turn_id} className="criterion">
              <h3>
                Question {t.ordinal}
                {t.is_follow_up ? " (follow-up)" : ""}
              </h3>
              <p>{t.question_text}</p>
              <p>
                <strong>{scoreLine(t)}</strong>
                {t.score && (
                  <span className="muted">
                    {" "}
                    · coverage {percent(t.score.coverage)} ({t.score.assessed_count} of {t.score.applicable_count}{" "}
                    criteria) · {t.input_mode === "voice" ? "spoken" : "typed"}
                    {t.rubric ? ` · rubric ${t.rubric.id} ${t.rubric.version}` : ""}
                    {t.attempt_count > 1 ? ` · ${t.attempt_count} attempts` : ""}
                  </span>
                )}
              </p>
              {t.invalidated_reason && (
                <p className="muted">
                  This feedback relied on a source you have since deleted, so it is left out of your progress and
                  interview readiness until the answer is scored again.
                </p>
              )}
              {report?.coach && <p>{report.coach.headline}</p>}
              {report?.coach && report.coach.priorities.length > 0 && (
                <p>
                  <span className="label">Work on next: </span>
                  {report.coach.priorities[0].issue} <em>{report.coach.priorities[0].next_step}</em>
                </p>
              )}
              {report && report.critical_errors.length > 0 && (
                <p>
                  {report.critical_errors.filter((e) => e.confirmed).length} confirmed and{" "}
                  {report.critical_errors.filter((e) => !e.confirmed).length} possible technical error(s) were flagged.
                </p>
              )}
              {t.status !== "SKIPPED" && (
                <p>
                  <Link to={`/practice/${s.id}?turn=${t.turn_id}`}>
                    {t.attempt_id
                      ? `Open the full feedback, recording and transcript for question ${t.ordinal}`
                      : `Answer question ${t.ordinal}`}
                  </Link>
                </p>
              )}
            </li>
          );
        })}
      </ol>

      {data.criteria_summary.length > 0 && (
        <>
          <h2>Criteria across this session</h2>
          <p className="muted">
            Averages are taken only over answers judged the same way (same rubric version, both spoken or both typed)
            and always show how many answers they cover. With fewer than three, read them as a snapshot.
          </p>
          {data.criteria_summary.map((g) => (
            <div
              className="table-scroll"
              tabIndex={0}
              role="group"
              aria-label={`Criteria for rubric ${g.rubric_id}, scrolls sideways on a narrow screen`}
              key={`${g.rubric_id}-${g.rubric_version}-${g.input_mode}-${g.is_fixture}`}
            >
              <table className="data">
                <caption>
                  Rubric {g.rubric_id} {g.rubric_version} · {g.input_mode === "voice" ? "spoken" : "typed"} answers
                  {g.is_fixture ? " · sample data" : ""}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Criterion</th>
                    <th scope="col">Average (0 to 10)</th>
                    <th scope="col">Answers</th>
                  </tr>
                </thead>
                <tbody>
                  {g.criteria.map((c) => (
                    <tr key={c.id}>
                      <th scope="row">{c.name}</th>
                      <td>{c.mean.toFixed(1)}</td>
                      <td>{c.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </>
      )}
      <p className="muted">Scores are rehearsal feedback from draft rubrics, not hiring predictions.</p>
    </section>
  );
}
