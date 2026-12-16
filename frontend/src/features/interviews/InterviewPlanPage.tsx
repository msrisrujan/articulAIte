import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, apiDelete, apiGet, apiPost } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { CompetencyView, PlanView, SessionView } from "../../types/practice";
import { Button } from "@/components/ui/button";

const IMPORTANCE: Record<number, string> = { 3: "Central", 2: "Required", 1: "Mentioned" };
const STATUS: Record<string, string> = {
  not_planned: "Not in this plan",
  not_asked: "Not asked yet",
  skipped: "Skipped",
  answered: "Answered, feedback held",
  unscored: "Answered, no score",
  assessed: "Assessed",
};
const SESSION_STATUS: Record<string, string> = { ACTIVE: "in progress", PAUSED: "paused", COMPLETED: "finished" };

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function coverageText(c: CompetencyView): string {
  const cov = c.coverage;
  const label = STATUS[cov.status] ?? cov.status;
  if (cov.status !== "assessed" || cov.score === null) return label;
  const sample = cov.is_fixture ? ", sample data" : "";
  return `${label}: ${cov.score.toFixed(0)} of 100 over ${cov.scored_answers} answer${cov.scored_answers === 1 ? "" : "s"}${sample}`;
}

export function InterviewPlanPage() {
  const { planId } = useParams();
  const navigate = useNavigate();
  const [plan, setPlan] = useState<PlanView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const load = useCallback(() => {
    apiGet<PlanView>(`/interviews/plans/${planId}`)
      .then(setPlan)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load the interview plan."));
  }, [planId]);
  useEffect(load, [load]);

  async function start() {
    setStarting(true);
    setError(null);
    try {
      const session = await apiPost<SessionView>(`/interviews/plans/${planId}/sessions`);
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not start the interview.");
      setStarting(false);
    }
  }

  async function remove() {
    try {
      await apiDelete(`/interviews/plans/${planId}?confirm=true`);
      navigate("/interviews");
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not delete the interview plan.");
    }
  }

  if (!plan) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Interview plan</h1>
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

  const open = plan.sessions.find((s) => s.status !== "COMPLETED");
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">
        Interview plan: {plan.target_role}
        {plan.role_level ? ` (${plan.role_level})` : ""}
      </h1>
      <p className="muted">
        {plan.minutes} minutes · {plan.style === "panel" ? "panel interview" : "one interviewer"} · difficulty{" "}
        {plan.difficulty} ·{" "}
        {plan.mapper === "model"
          ? "mapped by the model, with every quote checked against your text"
          : "mapped with the built-in keyword list"}
        {plan.is_fixture ? " · sample data (mock mode)" : ""}
      </p>
      {plan.notes.map((n) => (
        <p key={n} className="notice" role="note">
          {n}
        </p>
      ))}

      <div className="row">
        {open ? (
          <Link to={`/practice/${open.id}`}>Continue the interview in progress</Link>
        ) : (
          <Button type="button" className="primary" disabled={starting || plan.slots.length === 0} onClick={() => void start()}>
            {starting ? "Starting…" : "Start this interview"}
          </Button>
        )}
      </div>
      <p className="muted">
        Like a real interview, there are no scores or hints while it runs. Coverage below fills in as you go, and
        scores appear when you finish.
      </p>

      <h2>What the role asks for</h2>
      <div className="table-scroll" tabIndex={0} role="group" aria-label="Competencies table, scrollable">
        <table className="data">
          <caption className="sr-only">Competencies found in the job description, with coverage</caption>
          <thead>
            <tr>
              <th scope="col">Competency</th>
              <th scope="col">Weight</th>
              <th scope="col">From the job description</th>
              <th scope="col">Coverage</th>
            </tr>
          </thead>
          <tbody>
            {plan.competencies.map((c) => (
              <tr key={c.topic_id}>
                <th scope="row">
                  {c.name}
                  <br />
                  <span className="muted">{c.domain_name}</span>
                </th>
                <td>{IMPORTANCE[c.importance] ?? c.importance}</td>
                <td>
                  <blockquote className="quote">{c.requirement}</blockquote>
                  {c.stories.length > 0 && (
                    <span className="muted">
                      Your stories:{" "}
                      {c.stories.map((s, i) => (
                        <span key={s.id}>
                          {i > 0 ? ", " : ""}
                          <Link to="/profile">{s.title}</Link>
                        </span>
                      ))}
                    </span>
                  )}
                  {c.kind === "behavioral" && c.stories.length === 0 && (
                    <span className="muted">
                      No story prepared for this yet. <Link to="/profile">Add one</Link>.
                    </span>
                  )}
                </td>
                <td>
                  {coverageText(c)}
                  {c.coverage.note && (
                    <>
                      <br />
                      <span className="muted">{c.coverage.note}</span>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Question plan</h2>
      <ol className="turn-list">
        {plan.slots.map((s) => (
          <li key={s.id}>
            {s.competency_name} <span className="muted">· asked by {s.persona_label} ·{" "}
            {s.kind === "generated"
              ? "no seed question for this yet, so the interviewer writes one when you get there"
              : "seed question"}</span>
          </li>
        ))}
      </ol>
      <p className="muted">The questions themselves stay hidden until the interview, and each can have a follow-up.</p>

      {plan.readiness.finished_sessions > 0 && (
        <>
          <h2>Readiness gaps</h2>
          {plan.readiness.gaps.length === 0 ? (
            <p>Every competency in this job description has a real score of 70 or more.</p>
          ) : (
            <ul>
              {plan.readiness.gaps.map((g) => (
                <li key={g.topic_id}>
                  <strong>{g.name}</strong> ({IMPORTANCE[g.importance] ?? g.importance}): {g.reason}
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {plan.sessions.length > 0 && (
        <>
          <h2>Interviews from this plan</h2>
          <ul>
            {plan.sessions.map((s) => (
              <li key={s.id}>
                <Link to={s.status === "COMPLETED" ? `/reports/${s.id}` : `/practice/${s.id}`}>
                  {when(s.created_at)}
                </Link>{" "}
                <span className="muted">
                  ({SESSION_STATUS[s.status] ?? s.status.toLowerCase()}, {s.answered_count} answered)
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      <details>
        <summary>The job description you pasted</summary>
        <p className="pre">{plan.job_description}</p>
      </details>

      <div className="actions">
        <ConfirmButton
          label="Delete this plan"
          question="Delete this interview plan and the job description pasted into it? Interviews you already did stay in your history."
          confirmLabel="Delete plan permanently"
          onConfirm={remove}
        />
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
