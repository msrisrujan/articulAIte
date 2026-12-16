import { useEffect, useId, useState } from "react";
import { ApiError, apiDelete, apiGet, apiPost, apiPut } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { DomainView, GoalView } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const PRIORITIES = [
  { value: 1, label: "1 (lowest)" },
  { value: 2, label: "2" },
  { value: 3, label: "3" },
  { value: 4, label: "4" },
  { value: 5, label: "5 (highest)" },
];

const GOAL_STATUS: Record<string, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  reached: "Reached",
};

/** Where a goal stands, in words. Measured by the app on real results only. */
export function goalProgressText(g: GoalView): string {
  const p = g.progress;
  const target = p.target_score.toFixed(0);
  if (g.kind === "domain") {
    if (p.topics === 0) return "No topic in this area has questions yet, so there is nothing to measure it on.";
    if (p.status === "reached") {
      return `All ${p.topics} topic${p.topics === 1 ? "" : "s"} scored ${target} or more on the latest answer.`;
    }
    if (p.status === "not_started") {
      return `None of its ${p.topics} topic${p.topics === 1 ? " has" : "s have"} a real answer yet.`;
    }
    return `${p.practiced_topics} of ${p.topics} topics practised, ${p.reached_topics} at ${target} or more on the latest answer.`;
  }
  if (p.status === "reached") return `Your latest scored answer on this topic is ${(p.latest_score ?? 0).toFixed(0)}.`;
  if (p.status === "not_started") return "No real answer on this topic yet.";
  if (p.latest_score === null) return "Practised, but no answer on this topic has an overall score yet.";
  return `Your latest scored answer on this topic is ${p.latest_score.toFixed(0)}. It counts as reached at ${target} or more.`;
}

/**
 * Goals on a topic or a whole area. A goal raises that topic in the daily plan; it changes
 * nothing about how answers are scored.
 */
export function GoalsPanel({ onChanged }: { onChanged: () => void }) {
  const ids = useId();
  const [goals, setGoals] = useState<GoalView[] | null>(null);
  const [domains, setDomains] = useState<DomainView[]>([]);
  const [target, setTarget] = useState("");
  const [priority, setPriority] = useState(3);
  const [note, setNote] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<GoalView[]>("/goals")
      .then(setGoals)
      .catch(() => setGoals(null));
    apiGet<DomainView[]>("/taxonomy")
      .then(setDomains)
      .catch(() => setDomains([]));
  }, []);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
      setGoals(await apiGet<GoalView[]>("/goals"));
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  const add = () =>
    run(async () => {
      const [kind, ref] = target.split(":", 2);
      await apiPost<GoalView>("/goals", { kind, ref, priority, target: note.trim(), due_date: due || null });
      setTarget("");
      setNote("");
      setDue("");
      setPriority(3);
    }, "Could not save the goal.");

  const reprioritise = (g: GoalView, value: number) =>
    run(async () => {
      await apiPut<GoalView>(`/goals/${g.id}`, {
        kind: g.kind,
        ref: g.ref,
        priority: value,
        target: g.target,
        due_date: g.due_date,
      });
    }, "Could not change the goal.");

  const remove = (g: GoalView) =>
    run(async () => {
      await apiDelete<{ deleted: boolean }>(`/goals/${g.id}?confirm=true`);
    }, "Could not delete the goal.");

  return (
    <>
      <h2>Goals</h2>
      <p className="muted">
        A goal tells the daily plan what matters to you. It raises that topic or area in the plan and changes nothing
        about how your answers are scored. A goal counts as reached when your latest scored answer on each of its
        topics is 70 or more, measured on real results only.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {goals !== null && goals.length === 0 && <p className="muted">You have not set any goals.</p>}
      {goals !== null && goals.length > 0 && (
        <ul className="cards">
          {goals.map((g) => (
            <li key={g.id}>
              <p>
                <strong>{g.name}</strong> <span className="muted">({g.kind === "domain" ? "whole area" : "topic"})</span>
                {g.target ? `: ${g.target}` : ""}
                {g.due_date ? <span className="muted"> · by {g.due_date}</span> : null}
              </p>
              <p>
                <span className="tag">{GOAL_STATUS[g.progress.status] ?? g.progress.status}</span>{" "}
                <span className="muted">{goalProgressText(g)}</span>
              </p>
              <div className="row">
                <label className="inline-label">
                  Priority of {g.name}
                  <NativeSelect value={g.priority} disabled={busy} onChange={(e) => void reprioritise(g, Number(e.target.value))}>
                    {PRIORITIES.map((p) => (
                      <option key={p.value} value={p.value}>
                        {p.label}
                      </option>
                    ))}
                  </NativeSelect>
                </label>
                <ConfirmButton
                  label={`Delete the goal on ${g.name}`}
                  question={`Delete your goal on ${g.name}? Your answers and feedback are not affected.`}
                  confirmLabel="Delete goal"
                  disabled={busy}
                  onConfirm={() => remove(g)}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
      <details>
        <summary>Add a goal</summary>
        <form
          className="stack wide"
          onSubmit={(e) => {
            e.preventDefault();
            if (target) void add();
          }}
        >
          <label>
            Topic or area
            <NativeSelect value={target} required onChange={(e) => setTarget(e.target.value)}>
              <option value="">Choose…</option>
              {domains.map((d) => (
                <optgroup key={d.id} label={d.name}>
                  <option value={`domain:${d.id}`}>All of {d.name}</option>
                  {d.topics.map((t) => (
                    <option key={t.id} value={`topic:${t.id}`}>
                      {t.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </NativeSelect>
          </label>
          <label>
            Priority
            <NativeSelect value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
              {PRIORITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </NativeSelect>
          </label>
          <label>
            What you want to be able to do (optional)
            <Input
              type="text"
              maxLength={200}
              value={note}
              aria-describedby={`${ids}-note-help`}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <p className="muted" id={`${ids}-note-help`}>
            A note for yourself, for example “Explain it to a CFO in two minutes”. It is not sent to a model.
          </p>
          <label>
            By when (optional)
            <Input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
          </label>
          <div className="row">
            <Button type="submit" disabled={busy || !target}>
              Save goal
            </Button>
          </div>
        </form>
      </details>
    </>
  );
}
