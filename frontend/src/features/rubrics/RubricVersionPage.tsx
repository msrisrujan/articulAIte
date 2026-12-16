import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, apiDelete, apiGet, apiPost, apiPut } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { CalibrationOverview, RubricCriterion, RubricDefinition, RubricVersionView } from "../../types/practice";
import {
  ANCHOR_LEVELS,
  EVIDENCE_KINDS,
  JUDGES,
  dateTime,
  modeList,
  originLabel,
  sums100,
  versionStatus,
  weightText,
} from "./labels";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";

type Judge = RubricCriterion["judge"];
type Evidence = RubricCriterion["evidence"][number];

interface Draft {
  name: string;
  notes: string;
  critical_error_cap: number | null;
  criteria: RubricCriterion[];
  role_weights: Record<string, Record<string, number>>;
}

function toDraft(d: RubricDefinition): Draft {
  return {
    name: d.name,
    notes: d.notes,
    critical_error_cap: d.critical_error_cap ?? null,
    criteria: d.criteria.map((c) => ({
      ...c,
      anchors: { ...c.anchors },
      evidence: [...c.evidence],
    })),
    role_weights: Object.fromEntries(Object.entries(d.role_weights ?? {}).map(([k, v]) => [k, { ...v }])),
  };
}

function total(criteria: RubricCriterion[]): number {
  return criteria.reduce((sum, c) => sum + (Number.isFinite(c.weight) ? c.weight : 0), 0);
}

function errorText(e: unknown, fallback: string): string {
  if (!(e instanceof ApiError)) return fallback;
  const fields = (e.body.details as { fields?: string[] } | undefined)?.fields;
  return fields?.length ? `${e.body.message} Check: ${fields.join(", ")}.` : e.body.message;
}

/** One rubric version. A draft is edited here; a published version can only be copied. */
export function RubricVersionPage() {
  const { rubricId = "", version = "" } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<RubricVersionView | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [calibration, setCalibration] = useState<CalibrationOverview | null>(null);

  const adopt = useCallback((v: RubricVersionView) => {
    setView(v);
    setDraft(v.editable ? toDraft(v.definition) : null);
    setDirty(false);
  }, []);

  useEffect(() => {
    setError(null);
    setStatus(null);
    apiGet<RubricVersionView>(`/rubrics/${rubricId}/versions/${version}`)
      .then(adopt)
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 404) setMissing(true);
        else setError(errorText(e, "Could not load this rubric version."));
      });
    apiGet<CalibrationOverview>("/calibration")
      .then(setCalibration)
      .catch(() => setCalibration(null));
  }, [rubricId, version, adopt]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const lastCalibration = useMemo(
    () =>
      calibration?.runs.find((r) => r.rubrics[rubricId]?.version === version && r.summary && r.status !== "queued") ??
      null,
    [calibration, rubricId, version],
  );

  function change(update: (d: Draft) => Draft) {
    setDraft((d) => (d ? update(d) : d));
    setDirty(true);
    setStatus(null);
  }

  function changeCriterion(index: number, patch: Partial<RubricCriterion>) {
    change((d) => ({
      ...d,
      criteria: d.criteria.map((c, i) => (i === index ? { ...c, ...patch } : c)),
    }));
  }

  async function act(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await action();
    } catch (e) {
      setError(errorText(e, fallback));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!view || !draft) return;
    await act(async () => {
      const saved = await apiPut<RubricVersionView>(`/rubrics/${rubricId}/drafts/${version}`, {
        base_hash: view.hash,
        ...draft,
      });
      adopt(saved);
      setStatus(
        saved.problems.length
          ? `Draft saved. ${saved.problems.length} thing(s) still stop it from being published.`
          : "Draft saved. It passes every check and can be published.",
      );
    }, "Could not save the draft.");
  }

  async function copy() {
    if (!view) return;
    await act(async () => {
      try {
        const made = await apiPost<RubricVersionView>(`/rubrics/${rubricId}/drafts`, { from_version: version });
        navigate(`/rubrics/${rubricId}/${made.version}`);
      } catch (e) {
        const open =
          e instanceof ApiError && e.body.code === "draft_exists"
            ? (e.body.details as { version?: string } | undefined)?.version
            : undefined;
        if (open) {
          setError(null);
          setStatus(`Version ${open} is already an open draft of this rubric. Opening it.`);
          navigate(`/rubrics/${rubricId}/${open}`);
          return;
        }
        throw e;
      }
    }, "Could not make an editable copy.");
  }

  async function publish() {
    if (!view) return;
    await act(async () => {
      const published = await apiPost<RubricVersionView>(`/rubrics/${rubricId}/publish`, {
        version,
        base_hash: view.hash,
        confirm: true,
      });
      adopt(published);
      setStatus(`Version ${version} is published. New answers are scored with it; older results are unchanged.`);
    }, "Could not publish this version.");
  }

  async function remove() {
    await act(async () => {
      await apiDelete(`/rubrics/${rubricId}/drafts/${version}?confirm=true`);
      navigate("/rubrics");
    }, "Could not delete the draft.");
  }

  if (missing) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Rubric version not found</h1>
        <p>
          There is no version {version} of this rubric. <Link to="/rubrics">Back to the rubric studio</Link>
        </p>
      </section>
    );
  }

  const name = view?.definition.name ?? "Rubric";
  return (
    <section aria-labelledby="page-title" className="stack">
      <p>
        <Link to="/rubrics">Rubric studio</Link>
      </p>
      <h1 id="page-title">
        {name}, version {version}
      </h1>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p className="notice" role="status">
        {status ?? ""}
      </p>
      {!view && !error && <p>Loading…</p>}
      {view && (
        <>
          <p className="muted">
            {versionStatus(view)}. {originLabel(view.origin)}
            {view.parent_version && `, copied from version ${view.parent_version}`}.
            {view.published_at && ` Published ${dateTime(view.published_at)}.`} Used for:{" "}
            {modeList(view.definition.modes)}. Results scored with it: {view.runs}.
          </p>

          {!view.editable && (
            <div className="row">
              <Button type="button" disabled={busy} onClick={() => void copy()}>
                Make an editable copy
              </Button>
              <Link to={`/rubrics/calibration?rubric=${rubricId}&version=${version}`}>Calibrate this version</Link>
            </div>
          )}

          <Checks view={view} dirty={dirty} />

          {draft ? (
            <DraftEditor draft={draft} busy={busy} change={change} changeCriterion={changeCriterion} />
          ) : (
            <ReadOnly definition={view.definition} />
          )}

          {draft && (
            <div className="actions stack">
              <div className="row">
                <Button type="button" className="primary" disabled={busy || !dirty} onClick={() => void save()}>
                  {busy ? "Saving…" : "Save draft"}
                </Button>
                {dirty && <span className="muted">You have changes that are not saved.</span>}
              </div>
              {dirty || view.problems.length > 0 ? (
                <p className="muted">
                  {dirty
                    ? "Save the draft before publishing it."
                    : "Fix what the checks list, then save, before publishing."}
                </p>
              ) : (
                <ConfirmButton
                  label={`Publish version ${version}`}
                  confirmLabel={`Publish version ${version}`}
                  question={
                    <p>
                      From now on new answers that use this rubric are scored with version {version}. Every result
                      already stored keeps the version it was scored with. A published version cannot be edited or
                      withdrawn; to change it later you make a new copy.
                    </p>
                  }
                  disabled={busy}
                  onConfirm={publish}
                />
              )}
              <Link to={`/rubrics/calibration?rubric=${rubricId}&version=${version}`}>
                Calibrate this draft before publishing it
              </Link>
              <ConfirmButton
                label="Delete this draft"
                confirmLabel="Delete draft"
                question={<p>Delete draft version {version}? Published versions are not affected.</p>}
                disabled={busy}
                onConfirm={remove}
              />
            </div>
          )}

          <section aria-labelledby="calibration-title" className="stack">
            <h2 id="calibration-title">Calibration</h2>
            {lastCalibration?.summary ? (
              <>
                <p className="muted">
                  Latest run with this version: {lastCalibration.created_at && dateTime(lastCalibration.created_at)},{" "}
                  {lastCalibration.is_fixture
                    ? "sample judges (mock mode), so these numbers are not real"
                    : "real judges"}
                  . <Link to={`/rubrics/calibration/${lastCalibration.id}`}>See the run</Link>
                </p>
                <TargetTable summary={lastCalibration.summary} />
              </>
            ) : (
              <p className="muted">No calibration run has used this version yet.</p>
            )}
          </section>
        </>
      )}
    </section>
  );
}

function Checks({ view, dirty }: { view: RubricVersionView; dirty: boolean }) {
  if (!view.editable && view.problems.length === 0 && view.changes.length === 0) return null;
  return (
    <section aria-labelledby="checks-title" className="card stack">
      <h2 id="checks-title">Checks{dirty && " (as last saved)"}</h2>
      {view.problems.length === 0 ? (
        <p>
          <span className="badge badge-ok">Passes</span> Nothing stops this version from being published.
        </p>
      ) : (
        <>
          <p>
            <span className="badge badge-fail">To fix</span> {view.problems.length} thing(s) stop this version from
            being published:
          </p>
          <ul>
            {view.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </>
      )}
      {view.changes.length > 0 && (
        <>
          <h3>Changes from version {view.parent_version}</h3>
          <ul>
            {view.changes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

export function TargetTable({ summary }: { summary: Record<string, unknown> }) {
  const targets = (summary.targets ?? []) as {
    id: string;
    label: string;
    target: string;
    value: number | null;
    met: boolean | null;
  }[];
  const pct = new Set(["schema_validity", "evidence_validity"]);
  return (
    <div className="table-scroll">
      <table>
        <caption className="sr-only">Calibration targets</caption>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col">Target</th>
            <th scope="col">Measured</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {targets.map((t) => (
            <tr key={t.id}>
              <th scope="row">{t.label}</th>
              <td>{t.target}</td>
              <td>
                {t.value === null
                  ? "Not measured"
                  : pct.has(t.id)
                    ? `${Math.round(t.value * 100)}%`
                    : weightText(Math.round(t.value * 100) / 100)}
              </td>
              <td>
                {t.met === null ? (
                  <span className="badge badge-not">Not measured</span>
                ) : t.met ? (
                  <span className="badge badge-ok">Met</span>
                ) : (
                  <span className="badge badge-fail">Missed</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ReadOnly({ definition }: { definition: RubricDefinition }) {
  const levels = Object.keys(definition.role_weights ?? {});
  return (
    <section aria-labelledby="criteria-title" className="stack">
      <h2 id="criteria-title">Criteria</h2>
      {definition.critical_error_cap != null && (
        <p className="muted">A verified technical error caps the overall score at {definition.critical_error_cap}.</p>
      )}
      {definition.criteria.map((c) => (
        <article key={c.id} className="criterion card stack">
          <h3>
            {c.name} <span className="muted">({weightText(c.weight)}% of the score)</span>
          </h3>
          <p>{c.description}</p>
          <p className="muted">
            Judged by: {JUDGES.find((j) => j.id === c.judge)?.label ?? c.judge}. Evidence:{" "}
            {c.evidence.map((e) => EVIDENCE_KINDS.find((k) => k.id === e)?.label ?? e).join("; ")}.
            {c.required && " Required for an overall score."}
            {c.voice_only && " Spoken answers only."}
            {c.critical_error_capable && " Can raise a critical error."}
            {c.may_be_inapplicable && " May not apply to every question."}
          </p>
          <details>
            <summary>What each score means</summary>
            <dl>
              {ANCHOR_LEVELS.map((lvl) => (
                <div key={lvl}>
                  <dt>{lvl}</dt>
                  <dd>{c.anchors[lvl] ?? "Not written"}</dd>
                </div>
              ))}
            </dl>
          </details>
        </article>
      ))}
      {levels.length > 0 && (
        <>
          <h2>Weights for other role levels</h2>
          <RoleWeightTable definition={definition} />
        </>
      )}
      {definition.notes && (
        <>
          <h2>Notes</h2>
          <p className="pre">{definition.notes}</p>
        </>
      )}
    </section>
  );
}

function RoleWeightTable({ definition }: { definition: RubricDefinition }) {
  const levels = Object.keys(definition.role_weights ?? {});
  return (
    <div className="table-scroll">
      <table>
        <caption className="sr-only">Weights by role level</caption>
        <thead>
          <tr>
            <th scope="col">Criterion</th>
            <th scope="col">Default</th>
            {levels.map((l) => (
              <th scope="col" key={l}>
                {l}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {definition.criteria.map((c) => (
            <tr key={c.id}>
              <th scope="row">{c.name}</th>
              <td>{weightText(c.weight)}</td>
              {levels.map((l) => (
                <td key={l}>{weightText(definition.role_weights?.[l]?.[c.id] ?? c.weight)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface EditorProps {
  draft: Draft;
  busy: boolean;
  change: (update: (d: Draft) => Draft) => void;
  changeCriterion: (index: number, patch: Partial<RubricCriterion>) => void;
}

function DraftEditor({ draft, busy, change, changeCriterion }: EditorProps) {
  const ids = useId();
  const sum = total(draft.criteria);
  const ok = sums100(sum);
  const [newLevel, setNewLevel] = useState("");
  const levels = Object.keys(draft.role_weights);

  return (
    <form
      className="stack"
      aria-labelledby={`${ids}-edit`}
      onSubmit={(e) => {
        e.preventDefault();
      }}
    >
      <h2 id={`${ids}-edit`}>Edit the draft</h2>
      <fieldset disabled={busy} className="stack">
        <label>
          Name
          <Input
            type="text"
            maxLength={200}
            required
            value={draft.name}
            onChange={(e) => change((d) => ({ ...d, name: e.target.value }))}
          />
        </label>
        <label>
          Cap on the overall score when a verified technical error is found (leave empty for no cap)
          <Input
            type="number"
            min={0}
            max={100}
            step={1}
            value={draft.critical_error_cap ?? ""}
            onChange={(e) =>
              change((d) => ({
                ...d,
                critical_error_cap: e.target.value === "" ? null : Number(e.target.value),
              }))
            }
          />
        </label>

        <p role="status" aria-live="polite" className={ok ? "" : "error"}>
          <span className={`badge ${ok ? "badge-ok" : "badge-fail"}`}>{ok ? "Weights OK" : "Weights off"}</span> The
          weights add up to {weightText(Math.round(sum * 10000) / 10000)}
          {ok
            ? "."
            : `; they must add up to 100 (${sum > 100 ? "remove" : "add"} ${weightText(Math.abs(Math.round((100 - sum) * 10000) / 10000))}).`}
        </p>

        {draft.criteria.map((c, i) => (
          <fieldset key={c.id} className="criterion card stack">
            <legend>
              Criterion {i + 1}: {c.name || c.id}
            </legend>
            <label>
              Name
              <Input
                type="text"
                maxLength={120}
                required
                value={c.name}
                onChange={(e) => changeCriterion(i, { name: e.target.value })}
              />
            </label>
            <label>
              What it looks for
              <Textarea
                rows={3}
                maxLength={1000}
                required
                value={c.description}
                onChange={(e) => changeCriterion(i, { description: e.target.value })}
              />
            </label>
            <div className="row">
              <label>
                Weight (share of 100)
                <Input
                  type="number"
                  min={0.01}
                  max={100}
                  step="any"
                  required
                  value={Number.isFinite(c.weight) ? c.weight : ""}
                  onChange={(e) =>
                    changeCriterion(i, {
                      weight: e.target.value === "" ? NaN : Number(e.target.value),
                    })
                  }
                />
              </label>
              <label>
                Judge
                <NativeSelect value={c.judge} onChange={(e) => changeCriterion(i, { judge: e.target.value as Judge })}>
                  {JUDGES.map((j) => (
                    <option key={j.id} value={j.id}>
                      {j.label}
                    </option>
                  ))}
                </NativeSelect>
              </label>
            </div>
            <fieldset>
              <legend>Rules</legend>
              {(
                [
                  ["required", "Required for an overall score"],
                  ["voice_only", "Spoken answers only"],
                  ["critical_error_capable", "Can raise a critical error (domain judge only)"],
                  ["may_be_inapplicable", "May not apply to every question"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="row">
                  <Input
                    type="checkbox"
                    checked={c[key]}
                    onChange={(e) => changeCriterion(i, { [key]: e.target.checked })}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
            <fieldset>
              <legend>Evidence the judge must point to</legend>
              {EVIDENCE_KINDS.map((k) => (
                <label key={k.id} className="row">
                  <Input
                    type="checkbox"
                    checked={c.evidence.includes(k.id)}
                    onChange={(e) =>
                      changeCriterion(i, {
                        evidence: e.target.checked
                          ? [...c.evidence, k.id as Evidence]
                          : c.evidence.filter((x) => x !== k.id),
                      })
                    }
                  />
                  {k.label}
                </label>
              ))}
            </fieldset>
            <details>
              <summary>What each score means (anchors for 0 to 10)</summary>
              <div className="stack">
                {ANCHOR_LEVELS.map((lvl) => (
                  <label key={lvl}>
                    Score {lvl}
                    <Textarea
                      rows={2}
                      value={c.anchors[lvl] ?? ""}
                      onChange={(e) =>
                        changeCriterion(i, {
                          anchors: { ...c.anchors, [lvl]: e.target.value },
                        })
                      }
                    />
                  </label>
                ))}
              </div>
            </details>
          </fieldset>
        ))}

        <fieldset className="card stack">
          <legend>Weights for other role levels</legend>
          <p className="muted">
            A role level can weigh the same criteria differently, for example more on judgment for a director. Each
            level&rsquo;s weights must also add up to 100. A criterion left at the default keeps its default weight.
          </p>
          {levels.map((level) => {
            const weights = draft.role_weights[level] ?? {};
            const levelSum = draft.criteria.reduce((s, c) => s + (weights[c.id] ?? c.weight), 0);
            return (
              <fieldset key={level} className="stack">
                <legend>{level}</legend>
                {draft.criteria.map((c) => (
                  <label key={c.id}>
                    {c.name}
                    <Input
                      type="number"
                      min={0.01}
                      max={100}
                      step="any"
                      value={weights[c.id] ?? c.weight}
                      onChange={(e) =>
                        change((d) => {
                          const next = { ...(d.role_weights[level] ?? {}) };
                          const n = Number(e.target.value);
                          if (e.target.value === "" || n === c.weight) delete next[c.id];
                          else next[c.id] = n;
                          return {
                            ...d,
                            role_weights: { ...d.role_weights, [level]: next },
                          };
                        })
                      }
                    />
                  </label>
                ))}
                <p role="status" className={sums100(levelSum) ? "muted" : "error"}>
                  {level}: the weights add up to {weightText(Math.round(levelSum * 10000) / 10000)}
                  {sums100(levelSum) ? "." : "; they must add up to 100."}
                </p>
                <Button
                  type="button"
                  onClick={() =>
                    change((d) => {
                      const rest = { ...d.role_weights };
                      delete rest[level];
                      return { ...d, role_weights: rest };
                    })
                  }
                >
                  Remove the {level} weights
                </Button>
              </fieldset>
            );
          })}
          <div className="row">
            <label>
              New role level
              <Input
                type="text"
                maxLength={50}
                placeholder="for example director"
                value={newLevel}
                onChange={(e) => setNewLevel(e.target.value)}
              />
            </label>
            <Button
              type="button"
              disabled={!newLevel.trim() || newLevel.trim().toLowerCase() in draft.role_weights}
              onClick={() => {
                const level = newLevel.trim().toLowerCase().replace(/\s+/g, " ");
                change((d) => ({
                  ...d,
                  role_weights: { ...d.role_weights, [level]: {} },
                }));
                setNewLevel("");
              }}
            >
              Add role level
            </Button>
          </div>
        </fieldset>

        <label>
          Notes
          <Textarea
            rows={3}
            maxLength={2000}
            value={draft.notes}
            onChange={(e) => change((d) => ({ ...d, notes: e.target.value }))}
          />
        </label>
      </fieldset>
    </form>
  );
}
