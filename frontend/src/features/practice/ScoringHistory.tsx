import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { DisputeView, RunSummary, ScoringHistory as History } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";

const TRIGGER: Record<string, string> = {
  first: "First scoring",
  again: "Scored again",
  rubric: "Scored with another rubric version",
  dispute: "Scored again after a dispute",
};

const RUN_STATUS: Record<string, string> = {
  running: "Being scored…",
  completed: "Scored",
  failed: "Failed",
};

const DISPUTE_STATUS: Record<string, string> = {
  open: "Being scored again…",
  rescored: "Scored again",
  failed: "Could not be scored again",
};

function score(n: number | null | undefined): string {
  return n == null ? "no overall score" : String(Math.round(n));
}

function when(iso: string | null): string {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "";
}

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

function outcomeText(d: DisputeView): string {
  type Side = { final: number | null; criterion_score: number | null };
  const o = d.outcome as { before: Side; after: Side; changed: boolean } | null;
  if (!o) return "";
  const part = d.criterion_id
    ? `that criterion ${o.before.criterion_score ?? "not scored"} to ${o.after.criterion_score ?? "not scored"}, `
    : "";
  return o.changed
    ? `Changed: ${part}overall ${score(o.before.final)} to ${score(o.after.final)}.`
    : `No change: ${part}overall stayed ${score(o.after.final)}.`;
}

interface Props {
  attemptId: string;
  criteria: { id: string; name: string }[];
  busy: boolean; // the answer is being processed, so nothing can be started
  onStarted: () => void; // a scoring was queued or has finished; the page reloads the answer
}

/** Every scoring of one answer, newest first, with scoring again and disputes. Nothing is ever replaced. */
export function ScoringHistory({ attemptId, criteria, busy, onStarted }: Props) {
  const ids = useId();
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [version, setVersion] = useState("");
  const [criterion, setCriterion] = useState("");
  const [reason, setReason] = useState("");
  const [disputing, setDisputing] = useState(false);

  const load = useCallback(() => {
    apiGet<History>(`/attempts/${attemptId}/runs`)
      .then(setHistory)
      .catch((e: unknown) => setError(message(e, "Could not load the scoring history.")));
  }, [attemptId]);

  useEffect(() => {
    load();
  }, [load, busy]);

  // While a scoring or a dispute is under way, check back until it has finished.
  const pending =
    history !== null &&
    (history.runs.some((r) => r.status === "running") || history.disputes.some((d) => d.status === "open"));
  useEffect(() => {
    if (!pending) return;
    const timer = window.setTimeout(load, 1500);
    return () => window.clearTimeout(timer);
  }, [pending, history, load]);
  // When it has finished, the page shows the new result.
  const wasPending = useRef(false);
  useEffect(() => {
    if (wasPending.current && !pending) onStarted();
    wasPending.current = pending;
  }, [pending, onStarted]);

  async function act(path: string, body: unknown, done: string) {
    setWorking(true);
    setError(null);
    setStatus(null);
    try {
      setHistory(await apiPost<History>(path, body));
      setStatus(done);
      onStarted();
    } catch (e) {
      setError(message(e, "Could not start scoring again."));
    } finally {
      setWorking(false);
    }
  }

  if (!history) {
    return error ? (
      <p role="alert" className="error">
        {error}
      </p>
    ) : null;
  }

  const current = history.runs.find((r) => r.current) ?? history.runs[0];
  const disabled = busy || working || history.runs.some((r) => r.status === "running");
  const reasonOk = reason.trim().length >= history.dispute_min_chars && reason.length <= history.dispute_max_chars;
  const mock = history.gateway_mode === "mock";

  return (
    <section aria-labelledby={`${ids}-title`} className="card stack">
      <h2 id={`${ids}-title`}>Scoring history</h2>
      <p className="muted">
        Scoring again adds a new result and keeps every earlier one exactly as it was. The newest finished result is the
        one shown above and counted in your progress.
        {mock && " Mock mode: new results are sample data."}
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p className="notice" role="status">
        {status ?? ""}
      </p>
      <div className="table-scroll">
        <table>
          <caption className="sr-only">Every scoring of this answer, newest first</caption>
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Why</th>
              <th scope="col">Rubric</th>
              <th scope="col">Overall</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {history.runs.map((r: RunSummary) => (
              <tr key={r.run_id}>
                <th scope="row">
                  {when(r.created_at)}
                  {r.current && <span className="tag"> Shown</span>}
                </th>
                <td>{TRIGGER[r.trigger] ?? r.trigger}</td>
                <td>
                  {r.rubric_id} {r.rubric_version}
                  {r.role_level && ` (${r.role_level} weights)`}
                </td>
                <td>
                  {r.published ? score(r.final) : "not published"}
                  {r.cap_applied && " (capped)"}
                  {r.is_fixture && " (sample)"}
                </td>
                <td>
                  {RUN_STATUS[r.status] ?? r.status}
                  {r.error_message && `: ${r.error_message}`}
                  {r.invalidated_reason && " (left out of progress)"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <form
        className="row"
        aria-label="Score this answer again"
        onSubmit={(e) => {
          e.preventDefault();
          void act(
            `/attempts/${attemptId}/rescore`,
            { rubric_version: version || null },
            "Scoring again. The new result appears here when it is ready.",
          );
        }}
      >
        <label>
          Rubric version
          <NativeSelect value={version} onChange={(e) => setVersion(e.target.value)}>
            <option value="">The version in use</option>
            {history.versions
              .filter((v) => !v.active)
              .map((v) => (
                <option key={v.version} value={v.version}>
                  {v.version}
                  {v.status === "draft" ? " (draft)" : ""}
                </option>
              ))}
          </NativeSelect>
        </label>
        <Button type="submit" disabled={disabled}>
          Score again
        </Button>
      </form>

      <h3>Disputes</h3>
      {history.disputes.length > 0 && (
        <ul>
          {history.disputes.map((d) => (
            <li key={d.id}>
              {when(d.created_at)}:{" "}
              {d.criterion_id
                ? (criteria.find((c) => c.id === d.criterion_id)?.name ?? d.criterion_id)
                : "the overall result"}
              . {DISPUTE_STATUS[d.status] ?? d.status}. {outcomeText(d)}
              {d.error_message && ` ${d.error_message}`}
              {d.status === "failed" && (
                <>
                  {" "}
                  <Button
                    type="button"
                    disabled={disabled}
                    onClick={() => void act(`/disputes/${d.id}/retry`, {}, "Trying the dispute again.")}
                  >
                    Try again
                  </Button>
                </>
              )}
              <blockquote className="quote">{d.reason}</blockquote>
            </li>
          ))}
        </ul>
      )}
      {history.disputes_left === 0 ? (
        <p className="muted">This answer has had as many disputes as it can.</p>
      ) : !disputing ? (
        <Button type="button" disabled={disabled || !current} onClick={() => setDisputing(true)}>
          Dispute this result
        </Button>
      ) : (
        <form
          className="stack"
          aria-label="Dispute this result"
          onSubmit={(e) => {
            e.preventDefault();
            if (!current) return;
            void act(
              `/attempts/${attemptId}/disputes`,
              {
                run_id: current.run_id,
                criterion_id: criterion || null,
                reason: reason.trim(),
              },
              "Scoring again with your note. The result you questioned is kept as it was.",
            ).then(() => {
              setDisputing(false);
              setReason("");
              setCriterion("");
            });
          }}
        >
          <p className="muted">
            Say what you think the judge missed, for example where in your answer you covered it. The answer is scored
            again with the same rubric version, and your note goes to the judge of the criterion you pick, or to every
            judge for the overall result. {history.disputes_left} dispute(s) left for this answer.
          </p>
          <label>
            What you are disputing
            <NativeSelect value={criterion} onChange={(e) => setCriterion(e.target.value)}>
              <option value="">The overall result</option>
              {criteria.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </NativeSelect>
          </label>
          <label>
            Your note ({history.dispute_min_chars} to {history.dispute_max_chars} characters)
            <Textarea
              rows={4}
              maxLength={history.dispute_max_chars}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="row">
            <Button type="submit" className="primary" disabled={disabled || !reasonOk}>
              Send the dispute
            </Button>
            <Button type="button" onClick={() => setDisputing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
