import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type {
  DailyPlanView,
  HistoryItem,
  HistoryPage,
  PlanItemView,
  ProgressView,
  SessionView,
} from "../../types/practice";
import { GoalsPanel } from "./GoalsPanel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const PURPOSE: Record<string, string> = {
  weakness: "Weak spot",
  spaced_review: "Spaced review",
  new_topic: "New topic",
  goal: "Your goal",
  routine: "Routine practice",
  baseline: "Baseline",
};

const STATUS: Record<string, string> = {
  todo: "To do",
  in_progress: "In progress",
  done: "Done",
  skipped: "Skipped",
};

function evidence(item: PlanItemView): string {
  const e = item.evidence;
  if (item.block === "baseline") return "";
  if (e.answers === 0) return "Evidence: none yet. You have not answered on this topic.";
  const scored =
    e.scored_answers === 0
      ? "none has a score"
      : `${e.scored_answers} with a score, latest ${e.latest_score === null ? "not available" : e.latest_score.toFixed(0)}`;
  const strength =
    item.confidence === "ok" ? "" : item.confidence === "low" ? " This is an early signal, not a trend." : "";
  return `Evidence: ${e.answers} real answer${e.answers === 1 ? "" : "s"} on this topic, ${scored}.${strength}`;
}

/**
 * Today (spec 3 and 8): the daily plan with the reason for each item, sessions to resume,
 * the weakest topics, this week's real practice, and goals. Nothing here is estimated:
 * with no real results the plan is the baseline check.
 */
export function TodayPage() {
  const navigate = useNavigate();
  const [open, setOpen] = useState<HistoryItem[]>([]);
  const [plan, setPlan] = useState<DailyPlanView | null>(null);
  const [week, setWeek] = useState<ProgressView | null>(null);
  const [minutes, setMinutes] = useState(45);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  function adopt(p: DailyPlanView) {
    setPlan(p);
    setMinutes(p.minutes);
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([apiGet<HistoryPage>("/history?status=ACTIVE&limit=5"), apiGet<HistoryPage>("/history?status=PAUSED&limit=5")])
      .then(([active, paused]) => {
        if (!cancelled) {
          setOpen([...active.items, ...paused.items].sort((a, b) => b.created_at.localeCompare(a.created_at)));
        }
      })
      .catch(() => undefined);
    apiGet<DailyPlanView>("/plan/today")
      .then((p) => {
        if (!cancelled) adopt(p);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof ApiError ? e.body.message : "Could not load today's plan.");
      });
    apiGet<ProgressView>("/progress?days=7")
      .then((p) => {
        if (!cancelled) setWeek(p);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  const start = (item: PlanItemView) =>
    run(async () => {
      const session = await apiPost<SessionView>(`/plan/today/items/${item.id}/start`);
      navigate(`/practice/${session.id}`);
    }, "Could not start this item.");

  const skip = (item: PlanItemView) =>
    run(async () => {
      adopt(await apiPost<DailyPlanView>(`/plan/today/items/${item.id}/skip`));
      setStatus(`Skipped: ${item.label}.`);
    }, "Could not skip this item.");

  const rebuild = () =>
    run(async () => {
      adopt(await apiPost<DailyPlanView>("/plan/today", { minutes }));
      setStatus("Today's plan was built again from your results so far.");
    }, "Could not build the plan.");

  const valid = Number.isInteger(minutes) && minutes >= 15 && minutes <= 120;
  const baselineOnly = plan !== null && plan.items.length === 1 && plan.items[0].block === "baseline";
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Today</h1>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {status && (
        <p className="notice" role="status">
          {status}
        </p>
      )}

      {open.length > 0 && (
        <>
          <h2>Pick up where you left off</h2>
          <ul>
            {open.map((s) => (
              <li key={s.id}>
                <Link to={`/practice/${s.id}`}>
                  {s.mode_label}, started {when(s.created_at)}
                </Link>{" "}
                <span className="muted">
                  ({s.status === "PAUSED" ? "paused" : "in progress"}, {s.answered_count} answered)
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      <h2>Today's plan</h2>
      {plan === null ? (
        !error && <p>Loading…</p>
      ) : (
        <>
          <p className="muted">
            {baselineOnly
              ? "There are no real results to plan from yet, so today's plan is the baseline check."
              : `${plan.remaining_minutes} of ${plan.planned_minutes} planned minutes still to do. ` +
                "Each item says why it was chosen and how much evidence stands behind that reason. " +
                "The plan is made by fixed rules from your real results. No model writes it."}
          </p>
          {plan.notes.length > 0 && (
            <ul>
              {plan.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
          {plan.items.length === 0 ? (
            <p className="muted">There is nothing in today's plan.</p>
          ) : (
            <ol className="cards plan">
              {plan.items.map((item) => (
                <li key={item.id}>
                  <h3 className="item-title">
                    {item.label} <span className="muted">· {item.minutes} min</span>{" "}
                    <span className="tag">{STATUS[item.status] ?? item.status}</span>{" "}
                    <span className="tag">{PURPOSE[item.purpose] ?? item.purpose}</span>
                  </h3>
                  {item.block !== "baseline" && (
                    <p className="muted">
                      {item.mode_label}
                      {item.topic_name ? ` · ${item.topic_name}` : ""}
                    </p>
                  )}
                  {item.question_text && <p className="quote">{item.question_text}</p>}
                  <p>
                    <span className="label">Why: </span>
                    {item.reason}
                  </p>
                  {evidence(item) && <p className="muted">{evidence(item)}</p>}
                  <div className="row">
                    {item.status === "done" && item.session_id ? (
                      <Link to={`/reports/${item.session_id}`}>Open the feedback for {item.label}</Link>
                    ) : item.status === "in_progress" && item.session_id ? (
                      <Link to={`/practice/${item.session_id}`}>Continue {item.label}</Link>
                    ) : (
                      <Button
                        type="button"
                        className={item.status === "todo" ? "primary" : undefined}
                        disabled={busy}
                        onClick={() => void start(item)}
                      >
                        {item.status === "skipped" ? `Start ${item.label} after all` : `Start ${item.label}`}
                      </Button>
                    )}
                    {item.status === "todo" && (
                      <Button type="button" disabled={busy} onClick={() => void skip(item)}>
                        Skip {item.label} today
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          )}
          <form
            className="filters plan-controls"
            onSubmit={(e) => {
              e.preventDefault();
              if (valid) void rebuild();
            }}
          >
            <label>
              Minutes you have today
              <Input
                type="number"
                min={15}
                max={120}
                step={5}
                value={Number.isNaN(minutes) ? "" : minutes}
                onChange={(e) => setMinutes(e.target.valueAsNumber)}
              />
            </label>
            <Button type="submit" disabled={busy || !valid}>
              Build the plan again
            </Button>
          </form>
          <p className="muted">
            Between 15 and 120 minutes. Building again uses your results as they are now. Items you have already
            started stay as they are.
          </p>
        </>
      )}

      <h2>Weakest topics</h2>
      {plan === null ? (
        !error && <p>Loading…</p>
      ) : plan.priorities.length === 0 ? (
        <p className="muted">
          {plan.real_answers === 0
            ? "Nothing has a real score yet, so there are no weak spots to show."
            : "No topic's latest real score is below 70."}
        </p>
      ) : (
        <ul>
          {plan.priorities.map((p) => (
            <li key={p.topic_id}>
              <strong>{p.topic_name}</strong>: latest score {p.latest_score.toFixed(0)}, from {p.scored_answers} scored
              answer{p.scored_answers === 1 ? "" : "s"}
              {p.confidence === "low" ? " (an early signal, not a trend)" : ""}
            </li>
          ))}
        </ul>
      )}

      <h2>Last 7 days</h2>
      {week === null ? (
        <p className="muted">{error ? "Not available." : "Loading…"}</p>
      ) : (
        <>
          <dl className="tiles">
            <div className="tile">
              <dt>Answers with real feedback</dt>
              <dd>{week.totals.answers}</dd>
            </div>
            <div className="tile">
              <dt>Practice sessions</dt>
              <dd>{week.totals.practice_sessions}</dd>
            </div>
            <div className="tile">
              <dt>Minutes of practice</dt>
              <dd>{week.totals.practice_minutes}</dd>
            </div>
          </dl>
          <p className="muted">
            {week.hidden_answers > 0
              ? `${week.hidden_answers} answer${week.hidden_answers === 1 ? " has" : "s have"} sample feedback only (mock mode), so ${week.hidden_answers === 1 ? "it is" : "they are"} not counted as real. `
              : ""}
            <Link to="/progress">See trends, criteria and topics on Progress</Link>
          </p>
        </>
      )}

      <GoalsPanel onChanged={() => setStatus("Goals saved. They shape tomorrow's plan. To use them today, build the plan again.")} />

      <p>
        <Link to="/practice/new">Start a practice session of your own choice</Link>, or check that your setup is ready
        on the <Link to="/settings">Settings</Link> page.
      </p>
    </section>
  );
}
