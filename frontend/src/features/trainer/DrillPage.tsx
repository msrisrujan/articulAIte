import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, apiGet, apiPost, apiUpload } from "../../api/client";
import type { AttemptView, DrillRound, DrillView, Metric, Report, SettingsView } from "../../types/practice";
import { AnswerPanel } from "../practice/AnswerPanel";
import { MetricsTable } from "../practice/MetricsTable";
import { ReportView } from "../practice/ReportView";
import { one } from "../practice/format";
import { clock } from "../practice/useRecorder";
import { useSpeech } from "../practice/useSpeech";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const BUSY = new Set(["UPLOADED", "PROCESSING", "EVALUATING"]);
const STATUS_TEXT: Record<string, string> = {
  UPLOADED: "Recording received. Waiting to process…",
  PROCESSING: "Transcribing and measuring delivery on this computer…",
  EVALUATING: "Judges are assessing this round…",
};
const RESULT: Record<string, { word: string; variant: "success" | "warning" | "outline" | "brand" }> = {
  met: { word: "Done", variant: "success" },
  improved: { word: "Better", variant: "brand" },
  not_met: { word: "Not yet", variant: "warning" },
  unknown: { word: "Can't tell", variant: "outline" },
};
const NONE = "none";
const MAX_CARDS = 4;

/** "i think" reads as "I think". */
function spoken(word: string): string {
  return word.replace(/\bi\b/g, "I");
}

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

function count(n: number | null | undefined, unit = ""): string {
  return n === null || n === undefined ? "not measured" : `${Math.round(n)}${unit}`;
}

function weakWords(r: DrillRound): string {
  const w = r.wording;
  if (!w) return "";
  const all = { ...w.hedges, ...w.empty_words };
  return Object.entries(all)
    .sort((a, b) => b[1] - a[1])
    .map(([word, n]) => (n > 1 ? `“${spoken(word)}” ×${n}` : `“${spoken(word)}”`))
    .join(", ");
}

function FocusBadge({ status }: { status: string }) {
  const r = RESULT[status] ?? RESULT.unknown;
  return <Badge variant={r.variant}>{r.word}</Badge>;
}

/** Full feedback for one round, loaded when opened. */
function RoundFeedback({ attemptId }: { attemptId: string }) {
  const [attempt, setAttempt] = useState<AttemptView | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    apiGet<AttemptView>(`/attempts/${attemptId}`)
      .then(setAttempt)
      .catch(() => setAttempt(null));
  }, [attemptId]);
  if (!attempt) return <p>Loading…</p>;
  const report = (attempt.evaluation?.report as Report | null | undefined) ?? null;
  const seek = (ms: number) => {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = ms / 1000;
    void el.play()?.catch(() => undefined);
  };
  return (
    <div className="stack">
      {attempt.audio?.url && (
        <audio ref={audioRef} controls preload="metadata" src={attempt.audio.url} aria-label="Recording of this round" />
      )}
      {attempt.transcript && (
        <div>
          <h4>What you said</h4>
          <p className="pre">{attempt.transcript.text}</p>
        </div>
      )}
      {report && (
        <ReportView
          report={report}
          metrics={(attempt.metrics?.metrics as Record<string, Metric> | undefined) ?? null}
          canPlay={Boolean(attempt.audio?.url)}
          onSeek={seek}
          onShowSegment={() => undefined}
        />
      )}
      {attempt.metrics && <MetricsTable data={attempt.metrics} />}
    </div>
  );
}

export function DrillPage() {
  const { sessionId = "" } = useParams();
  const ids = useId();
  const [drill, setDrill] = useState<DrillView | null>(null);
  const [playback, setPlayback] = useState<SettingsView["playback"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  const speech = useSpeech();

  const load = useCallback(async () => {
    setDrill(await apiGet<DrillView>(`/drills/${sessionId}`));
  }, [sessionId]);

  useEffect(() => {
    load().catch((e: unknown) => setError(message(e, "Could not load the drill.")));
    apiGet<SettingsView>("/settings")
      .then((s) => setPlayback(s.playback))
      .catch(() => setPlayback(null));
  }, [load]);

  const last = drill?.rounds[drill.rounds.length - 1] ?? null;
  const busy = last !== null && BUSY.has(last.status);

  // Keep checking while a round is being processed.
  useEffect(() => {
    if (!busy) return;
    const id = window.setInterval(() => void load().catch(() => undefined), 1000);
    return () => window.clearInterval(id);
  }, [busy, load]);

  const next = drill?.next_round ?? null;
  const recommended = next?.suggestions.find((s) => s.recommended)?.id ?? null;
  const nextNumber = next?.number ?? null;
  // A new round starts on the saved choice, else the recommendation.
  useEffect(() => {
    setPick(null);
  }, [nextNumber]);
  const selected = pick ?? next?.chosen_focus ?? recommended ?? NONE;
  const focus = next?.suggestions.find((s) => s.id === selected) ?? null;
  // The suggestions that have a reason, most important first, as cards (at most four);
  // every other focus stays one choice away in a list.
  const flagged = (next?.suggestions.filter((s) => s.reason || s.recommended) ?? []).slice(0, MAX_CARDS);
  const others = next?.suggestions.filter((s) => !flagged.includes(s)) ?? [];

  async function guard(action: () => Promise<void>, fallback: string) {
    setError(null);
    setWorking(true);
    try {
      await action();
    } catch (e) {
      setError(message(e, fallback));
    } finally {
      setWorking(false);
    }
  }

  /** Save the focus for the next round before it is recorded. */
  async function saveFocus() {
    if (!drill || !next || next.number < 2) return;
    const wanted = selected === NONE ? null : selected;
    if (wanted !== next.chosen_focus) {
      setDrill(await apiPost<DrillView>(`/drills/${drill.session_id}/focus`, { round: next.number, focus: wanted }));
    }
  }

  const submitAudio = (blob: Blob) =>
    guard(async () => {
      if (!drill) return;
      speech.stop();
      await saveFocus();
      await apiUpload<AttemptView>(`/turns/${drill.turn_id}/attempts/audio`, blob, crypto.randomUUID());
      await load();
    }, "Could not upload the recording.");

  const submitText = (text: string) =>
    guard(async () => {
      if (!drill) return;
      speech.stop();
      await saveFocus();
      await apiPost<AttemptView>(`/turns/${drill.turn_id}/attempts/text`, { text });
      await load();
    }, "Could not submit the answer.");

  const addRound = () =>
    guard(async () => {
      if (drill) setDrill(await apiPost<DrillView>(`/drills/${drill.session_id}/rounds`));
    }, "Could not add a round.");

  const finish = () =>
    guard(async () => {
      if (!drill) return;
      speech.stop();
      await apiPost(`/sessions/${drill.session_id}/finish`);
      await load();
    }, "Could not finish the drill.");

  const readAloud = () =>
    void speech.speak(drill?.prompt ?? "", {
      voice: playback?.voice || undefined,
      rate: playback?.rate,
      audioUrl: playback?.engine === "local" && drill ? `/api/v1/turns/${drill.turn_id}/question-audio` : undefined,
    });

  if (!drill) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Articulation trainer</h1>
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

  const active = drill.status === "ACTIVE";
  const done = drill.rounds.filter((r) => !BUSY.has(r.status)).length;
  const judged = drill.rounds.filter((r) => r.status === "EVALUATED");
  const latest = judged[judged.length - 1] ?? null;
  const fixture = drill.rounds.some((r) => r.is_fixture);

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Articulation trainer</h1>
      <p className="muted">
        {drill.rounds.length} of {drill.planned_rounds} rounds
        {drill.ladder === "compress" ? " · less time each round" : ""}
        {active ? "" : " · drill finished"}
        {fixture ? " · mock mode (sample feedback only)" : ""}
      </p>

      <div className="session-bar" role="group" aria-label="Drill controls">
        <span>
          Rounds done <strong>{done}</strong> of {drill.planned_rounds}
        </span>
        {active && (
          <Button type="button" disabled={working || busy} onClick={() => void finish()}>
            Finish drill
          </Button>
        )}
        {!active && <Link to="/trainer">Start another drill</Link>}
      </div>

      <div className="card question">
        <h2>{drill.prompt}</h2>
        {drill.prompt_source === "deck" && speech.supported && (
          <div className="row">
            <Button type="button" onClick={readAloud} disabled={speech.speaking}>
              Read prompt aloud
            </Button>
          </div>
        )}
      </div>

      {drill.framework.steps.length > 0 && (
        <section aria-labelledby={`${ids}-structure`} className="card">
          <h3 id={`${ids}-structure`}>Structure: {drill.framework.name}</h3>
          <ol className="drill-steps">
            {drill.framework.steps.map((s, i) => (
              <li key={i}>
                <strong>{s.label}.</strong> {s.hint}
              </li>
            ))}
          </ol>
        </section>
      )}

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      {busy && last && (
        <p aria-live="polite" className="notice">
          Round {last.number}: {STATUS_TEXT[last.status]}
        </p>
      )}

      {latest && (
        <section aria-labelledby={`${ids}-latest`}>
          <h2 id={`${ids}-latest`}>Round {latest.number} result</h2>
          {latest.focus && latest.focus_result && (
            <p className="notice" role="status">
              <FocusBadge status={latest.focus_result.status} /> Focus: {latest.focus.label}.{" "}
              {latest.focus_result.detail}
            </p>
          )}
          {latest.headline && <p>{latest.headline}</p>}
          <dl className="tiles">
            <div className="tile">
              <dt>Score</dt>
              <dd>{latest.final_score === null ? <span className="tile-none">withheld</span> : one(latest.final_score)}</dd>
            </div>
            <div className="tile">
              <dt>Time used</dt>
              <dd>
                {latest.metrics.response_duration == null ? (
                  <span className="tile-none">typed</span>
                ) : (
                  `${clock(Math.round(latest.metrics.response_duration))} / ${clock(latest.window_s)}`
                )}
              </dd>
            </div>
            <div className="tile">
              <dt>Fillers</dt>
              <dd>
                {latest.metrics.filler_count == null ? (
                  <span className="tile-none">not measured</span>
                ) : (
                  count(latest.metrics.filler_count)
                )}
              </dd>
            </div>
            <div className="tile">
              <dt>Weak words</dt>
              <dd>{count(latest.wording?.weak_word_count)}</dd>
            </div>
          </dl>
          {weakWords(latest) && (
            <p>
              <span className="muted">Weak words in round {latest.number}:</span> {weakWords(latest)}
            </p>
          )}
          {latest.wording && Object.keys(latest.wording.repeated_openers).length > 0 && (
            <p>
              <span className="muted">Sentences that start the same way:</span>{" "}
              {Object.entries(latest.wording.repeated_openers)
                .map(([w, n]) => `“${spoken(w)}…” ×${n}`)
                .join(", ")}
            </p>
          )}
          {latest.outline.length > 0 && (
            <div className="card">
              <h3>Try this shape next</h3>
              <ol>
                {latest.outline.map((o, i) => (
                  <li key={i}>{o}</li>
                ))}
              </ol>
            </div>
          )}
          <details className="card">
            <summary>Full feedback for round {latest.number}</summary>
            <RoundFeedback key={latest.attempt_id} attemptId={latest.attempt_id} />
          </details>
        </section>
      )}

      {active && next && (
        <section aria-labelledby={`${ids}-next`}>
          <h2 id={`${ids}-next`}>
            Round {next.number} · {clock(next.window_s)}
          </h2>
          {next.number === 1 && (
            <p className="muted">
              First take: just answer. After this round you get one thing to change for the next one.
            </p>
          )}
          {next.suggestions.length > 0 && (
            <fieldset className="mode-list">
              <legend>One thing to change this round</legend>
              {flagged.map((s) => (
                <label key={s.id} className={`mode-card${selected === s.id ? " selected" : ""}`}>
                  <Input
                    type="radio"
                    name={`${ids}-focus`}
                    checked={selected === s.id}
                    disabled={working}
                    onChange={() => setPick(s.id)}
                  />
                  <span>
                    <strong>{s.label}</strong> {s.recommended && <Badge variant="brand">Suggested</Badge>}
                    {s.reason && (
                      <>
                        <br />
                        <span className="muted">{s.reason}</span>
                      </>
                    )}
                  </span>
                </label>
              ))}
              <label className={`mode-card${selected === NONE ? " selected" : ""}`}>
                <Input
                  type="radio"
                  name={`${ids}-focus`}
                  checked={selected === NONE}
                  disabled={working}
                  onChange={() => setPick(NONE)}
                />
                <span>
                  <strong>No focus</strong>
                  <br />
                  <span className="muted">Just answer again.</span>
                </span>
              </label>
            </fieldset>
          )}
          {others.length > 0 && (
            <label>
              Or choose another focus
              <NativeSelect
                value={others.some((s) => s.id === selected) ? selected : ""}
                disabled={working}
                onChange={(e) => setPick(e.target.value || NONE)}
              >
                <option value="">(none of these)</option>
                {others.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </NativeSelect>
            </label>
          )}
          {focus && (
            <p className="notice" role="note">
              <strong>This round:</strong> {focus.instruction}
            </p>
          )}
          <AnswerPanel
            key={`round-${next.number}`}
            disabled={working}
            speaking={speech.speaking}
            targetSeconds={next.window_s}
            onAudio={submitAudio}
            onText={submitText}
          />
        </section>
      )}

      {active && !next && !busy && done >= drill.planned_rounds && (
        <div className="row actions">
          <span>All {drill.planned_rounds} rounds done.</span>
          {drill.can_add_round && (
            <Button type="button" disabled={working} onClick={() => void addRound()}>
              One more round
            </Button>
          )}
          <Button type="button" className="primary" disabled={working} onClick={() => void finish()}>
            Finish drill
          </Button>
        </div>
      )}

      {drill.rounds.length > 0 && (
        <section aria-labelledby={`${ids}-rounds`}>
          <h2 id={`${ids}-rounds`}>Round by round</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Round</th>
                  <th scope="col">Focus</th>
                  <th scope="col">Result</th>
                  <th scope="col">Score</th>
                  <th scope="col">Time used</th>
                  <th scope="col">Fillers</th>
                  <th scope="col">Weak words</th>
                  <th scope="col">Pace (words/min)</th>
                </tr>
              </thead>
              <tbody>
                {drill.rounds.map((r) => (
                  <tr key={r.attempt_id}>
                    <th scope="row">
                      {r.number} <span className="muted">({clock(r.window_s)})</span>
                    </th>
                    <td>{r.focus?.label ?? (r.number === 1 ? "First take" : "None")}</td>
                    <td>
                      {BUSY.has(r.status) ? (
                        "Processing…"
                      ) : r.focus_result ? (
                        <>
                          <FocusBadge status={r.focus_result.status} />{" "}
                          <span className="muted">{r.focus_result.detail}</span>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{r.final_score === null ? "—" : one(r.final_score)}</td>
                    <td>
                      {r.metrics.response_duration == null ? "typed" : clock(Math.round(r.metrics.response_duration))}
                    </td>
                    <td>{count(r.metrics.filler_count)}</td>
                    <td>{r.wording ? count(r.wording.weak_word_count) : "—"}</td>
                    <td>{count(r.metrics.gross_wpm)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {fixture && (
            <p className="muted">
              Sample feedback from mock mode. Scores and focus checks become real when the app is signed in and out of
              mock mode.
            </p>
          )}
        </section>
      )}
    </section>
  );
}
