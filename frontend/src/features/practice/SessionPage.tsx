import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, apiDelete, apiGet, apiPost, apiPut, apiUpload } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import {
  BUSY,
  type AttemptView,
  type Metric,
  type Report,
  type Segment,
  type SessionView,
  type SettingsView,
  type TurnComparison,
  type TurnView,
} from "../../types/practice";
import { AnswerPanel } from "./AnswerPanel";
import { ComparisonTable } from "./ComparisonTable";
import { MetricsTable } from "./MetricsTable";
import { ScoringHistory } from "./ScoringHistory";
import { ReportView } from "./ReportView";
import { QuickFeedback } from "./QuickFeedback";
import { PauseSlider, secondsText } from "./PauseSlider";
import { TranscriptPanel } from "./TranscriptPanel";
import { one } from "./format";
import { clock } from "./useRecorder";
import { useSessionEvents } from "./useSessionEvents";
import { useSpeech } from "./useSpeech";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const STATUS_TEXT: Record<string, string> = {
  UPLOADED: "Recording received. Waiting to process…",
  PROCESSING: "Transcribing and measuring delivery on this computer…",
  EVALUATING: "Judges are assessing your answer…",
};

const SESSION_STATUS: Record<string, string> = {
  ACTIVE: "session in progress",
  PAUSED: "session paused",
  COMPLETED: "session finished",
};

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

function turnSummary(t: TurnView, deferred: boolean): string {
  if (t.status === "SKIPPED") return "skipped";
  const last = t.attempts[t.attempts.length - 1];
  if (!last) return "not answered yet";
  if (last.status === "FAILED") return "answer could not be processed";
  if (BUSY.has(last.status)) return "being processed";
  if (deferred) return "answered, feedback at the end";
  if (last.final_score !== null) return `answered, score ${one(last.final_score)}`;
  return last.status === "EVALUATED" ? "answered, overall score withheld" : "answered";
}

export function SessionPage() {
  const { sessionId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [session, setSession] = useState<SessionView | null>(null);
  const [attempt, setAttempt] = useState<AttemptView | null>(null);
  const [comparison, setComparison] = useState<TurnComparison | null>(null);
  const [playback, setPlayback] = useState<SettingsView["playback"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [highlight, setHighlight] = useState<string | null>(null);
  const [retaking, setRetaking] = useState(false);
  const [pulse, setPulse] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const loadedAt = useRef(Date.now());
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const spokenFor = useRef<string | null>(null);
  const speech = useSpeech();

  const wanted = params.get("turn");
  const lastTurn = session ? session.turns[session.turns.length - 1] : null;
  const turn = session ? (session.turns.find((t) => t.id === wanted) ?? lastTurn) : null;
  const turnId = turn?.id ?? null;
  const isLast = turn !== null && turn.id === lastTurn?.id;
  const shown = attempt !== null && attempt.turn_id === turnId ? attempt : null;
  const attemptId = retaking ? null : (shown?.id ?? turn?.active_attempt_id ?? null);
  const busy = shown !== null && BUSY.has(shown.status);
  const active = session?.status === "ACTIVE";
  const paused = session?.status === "PAUSED";
  const completed = session?.status === "COMPLETED";
  const deferred = session?.feedback_deferred ?? false;

  const applySession = useCallback((next: SessionView) => {
    loadedAt.current = Date.now();
    setNow(Date.now());
    setSession(next);
  }, []);

  const loadSession = useCallback(async () => {
    applySession(await apiGet<SessionView>(`/sessions/${sessionId}`));
  }, [applySession, sessionId]);

  useEffect(() => {
    loadSession().catch((e: unknown) => setError(message(e, "Could not load the session.")));
  }, [loadSession]);

  useEffect(() => {
    apiGet<SettingsView>("/settings")
      .then((s) => setPlayback(s.playback))
      .catch(() => setPlayback(null));
  }, []);

  // Live updates when the browser supports them; the polling below stays as the fallback.
  const live = useSessionEvents(sessionId, session ? session.last_event_sequence : null, () => {
    setPulse((p) => p + 1);
    void loadSession().catch(() => undefined);
  });

  // A different question on screen starts clean.
  useEffect(() => {
    setRetaking(false);
    setHighlight(null);
    setComparison(null);
  }, [turnId]);

  // Load the answer on screen, then keep checking while it is being processed.
  useEffect(() => {
    if (!attemptId) return;
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const next = await apiGet<AttemptView>(`/attempts/${attemptId}`);
        if (cancelled) return;
        setAttempt(next);
        if (BUSY.has(next.status)) timer = window.setTimeout(() => void tick(), live ? 4000 : 1000);
        else void loadSession().catch(() => undefined);
      } catch (e) {
        if (!cancelled) setError(message(e, "Lost contact with the local server."));
      }
    };
    void tick();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [attemptId, busy, live, pulse, loadSession]);

  // Practice clock: counts only while the session is running.
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active]);

  // Earlier attempts at the same question, once this one has feedback.
  const evaluatedId = shown?.status === "EVALUATED" && !deferred ? shown.id : null;
  useEffect(() => {
    if (!turnId || !evaluatedId) return;
    let cancelled = false;
    apiGet<TurnComparison>(`/turns/${turnId}/comparison`)
      .then((c) => {
        if (!cancelled) setComparison(c);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [turnId, evaluatedId, pulse]);

  const { speak, stop: stopSpeech } = speech;
  const readAloud = useCallback(async () => {
    if (!turn) return;
    await speak(turn.question_text, {
      voice: playback?.voice || undefined,
      rate: playback?.rate,
      audioUrl: playback?.engine === "local" ? `/api/v1/turns/${turn.id}/question-audio` : undefined,
    });
  }, [playback, speak, turn]);

  // Hands-free (Settings > Hands-free conversation): read the question, then listen by
  // itself, end the answer on a pause, and move on when feedback is held for the end.
  const handsFree = playback?.hands_free ?? false;
  const pauseMs = Math.round((playback?.hands_free_pause_s ?? 6) * 1000);
  const autoStop = useMemo(() => (handsFree ? { pauseMs, noSpeechMs: 15_000 } : null), [handsFree, pauseMs]);
  const [listenFor, setListenFor] = useState<string | null>(null);
  const advancedFrom = useRef<string | null>(null);

  // Read each new question aloud once when asked to (Settings), and always in hands-free.
  const unanswered = turn !== null && turn.status === "QUESTION_READY";
  useEffect(() => {
    if (!playback || !(playback.auto_read_questions || handsFree)) return;
    if (!active || !isLast || !unanswered || !turnId) return;
    if (spokenFor.current === turnId) return;
    spokenFor.current = turnId;
    void readAloud().then(() => setListenFor(turnId));
  }, [playback, handsFree, active, isLast, unanswered, turnId, readAloud]);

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

  const submitAudio = (blob: Blob) =>
    guard(async () => {
      if (!turn) return;
      stopSpeech();
      setAttempt(await apiUpload<AttemptView>(`/turns/${turn.id}/attempts/audio`, blob, crypto.randomUUID()));
      setRetaking(false);
    }, "Could not upload the recording.");

  const submitText = (text: string) =>
    guard(async () => {
      if (!turn) return;
      stopSpeech();
      setAttempt(await apiPost<AttemptView>(`/turns/${turn.id}/attempts/text`, { text }));
      setRetaking(false);
    }, "Could not submit the answer.");

  function showLatestTurn(next: SessionView) {
    setAttempt(null);
    setRetaking(false);
    setHighlight(null);
    if (params.has("turn")) setParams({}, { replace: true });
    applySession(next);
  }

  const nextTurn = (kind: "auto" | "follow_up") =>
    guard(async () => {
      stopSpeech();
      showLatestTurn(await apiPost<SessionView>(`/sessions/${sessionId}/turns`, { kind }));
    }, "Could not get the next question.");

  // Hands-free, with feedback held for the end: once the answer is saved, ask the next
  // question (or follow-up) straight away. With feedback after each answer, the speaker
  // reads it first and continues with a button.
  const heldAnswerSaved =
    shown !== null && !BUSY.has(shown.status) && shown.status !== "FAILED" && (deferred || shown.awaiting_end);
  useEffect(() => {
    if (!handsFree || !active || !isLast || !turnId || working || !heldAnswerSaved) return;
    if (advancedFrom.current === turnId) return;
    advancedFrom.current = turnId;
    if (session?.next_kind === null) {
      void speak("That was the last question. Finish the session when you are ready.", {
        voice: playback?.voice || undefined,
        rate: playback?.rate,
        audioUrl: playback?.engine === "local" ? "/api/v1/voice/phrases/last_question" : undefined,
      });
      return;
    }
    void nextTurn("auto");
    // nextTurn is recreated on every render; the turn id guards against repeats.
  }, [handsFree, active, isLast, turnId, working, heldAnswerSaved, session?.next_kind]);

  const setHandsFree = (on: boolean) =>
    guard(async () => {
      const saved = await apiPut<SettingsView>("/settings", { hands_free: on });
      setPlayback(saved.playback);
      if (on && turnId) {
        // Start with the question on screen: read it, then listen.
        spokenFor.current = null;
        setListenFor(null);
      } else {
        setListenFor(null);
      }
    }, "Could not change hands-free mode.");

  // The pause length is the same setting as in Settings; a change applies to the next answer.
  const setPause = async (seconds: number) => {
    try {
      const saved = await apiPut<SettingsView>("/settings", { hands_free_pause_s: seconds });
      setPlayback(saved.playback);
    } catch (e) {
      setError(message(e, "Could not change the pause length."));
    }
  };

  const skipTurn = () =>
    guard(async () => {
      if (!turn) return;
      stopSpeech();
      const skipped = await apiPost<SessionView>(`/turns/${turn.id}/skip`);
      applySession(skipped);
      if (skipped.next_kind) showLatestTurn(await apiPost<SessionView>(`/sessions/${sessionId}/turns`, { kind: "auto" }));
    }, "Could not skip the question.");

  const pause = () =>
    guard(async () => {
      stopSpeech();
      applySession(await apiPost<SessionView>(`/sessions/${sessionId}/pause`));
    }, "Could not pause the session.");

  const resume = () =>
    guard(async () => applySession(await apiPost<SessionView>(`/sessions/${sessionId}/resume`)), "Could not resume the session.");

  const finish = () =>
    guard(async () => {
      stopSpeech();
      await apiPost<SessionView>(`/sessions/${sessionId}/finish`);
      navigate(`/reports/${sessionId}`);
    }, "Could not finish the session.");

  const saveTranscript = (edits: { id: string; text: string }[]) =>
    guard(async () => {
      if (!shown) return;
      setAttempt(await apiPost<AttemptView>(`/attempts/${shown.id}/transcript`, { segments: edits }));
    }, "Could not save the correction.");

  const evaluate = () =>
    guard(async () => {
      if (!shown) return;
      setAttempt(await apiPost<AttemptView>(`/attempts/${shown.id}/evaluate`));
    }, "Could not start the evaluation.");

  const deleteRecording = () =>
    guard(async () => {
      if (!shown) return;
      setAttempt(await apiDelete<AttemptView>(`/attempts/${shown.id}/audio?confirm=true`));
    }, "Could not delete the recording.");

  function seek(ms: number) {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = ms / 1000;
    void el.play()?.catch(() => undefined);
  }

  // A drill from the articulation trainer has its own screen.
  if (session?.mode === "articulation_drill") return <Navigate to={`/trainer/${session.id}`} replace />;

  if (!session || !turn) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Practice session</h1>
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

  const report = (shown?.evaluation?.report as Report | null | undefined) ?? null;
  const loadingAttempt = attemptId !== null && shown === null;
  const settled = shown !== null && !busy;
  const answered = settled && shown.status !== "FAILED";
  const skipped = turn.status === "SKIPPED";
  const needsAnswer = !loadingAttempt && !skipped && (shown === null || shown.status === "FAILED");
  const showAnswerPanel = needsAnswer && (active || (completed && retaking));
  const closed = skipped || answered;
  const usage = session.usage;
  const elapsed = session.active_seconds + (active ? Math.max(0, Math.floor((now - loadedAt.current) / 1000)) : 0);
  const overTime = elapsed > session.duration_target_s;

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">{session.mode_label}</h1>
      <p className="muted">
        Question {turn.ordinal}
        {turn.is_follow_up ? " (follow-up)" : ""} · asked by: {turn.persona_label} ·{" "}
        {SESSION_STATUS[session.status] ?? session.status.toLowerCase()}
        {session.gateway_mode === "mock" ? " · mock mode (sample feedback only)" : ""} · estimated usage $
        {usage.session_used_usd_estimate.toFixed(2)} of ${usage.session_cap_usd_estimate.toFixed(2)} session guard
      </p>

      <div className="session-bar" role="group" aria-label="Session controls">
        <span>
          Practice time <strong>{clock(elapsed)}</strong> of about {Math.round(session.duration_target_s / 60)} min
          {overTime && !completed ? " · past the planned time, finish whenever you are ready" : ""}
        </span>
        {active && (
          <Button type="button" disabled={working} onClick={() => void pause()}>
            Pause
          </Button>
        )}
        {paused && (
          <Button type="button" className="primary" disabled={working} onClick={() => void resume()}>
            Resume
          </Button>
        )}
        {(active || paused) && (
          <Button type="button" disabled={working} onClick={() => void finish()}>
            Finish session
          </Button>
        )}
        {(active || paused) && playback && (
          <label className="check">
            <Input
              type="checkbox"
              checked={handsFree}
              disabled={working}
              onChange={(e) => void setHandsFree(e.target.checked)}
            />
            Hands-free
          </label>
        )}
        {(active || paused) && playback && handsFree && (
          <PauseSlider compact label="Pause" value={playback.hands_free_pause_s} onSave={setPause} />
        )}
        {completed && <Link to={`/reports/${session.id}`}>Session report</Link>}
      </div>
      {handsFree && active && (
        <p className="notice" role="status">
          {speech.speaking
            ? "Hands-free: reading the question."
            : working && heldAnswerSaved
              ? "Hands-free: getting the next question."
              : busy
                ? "Hands-free: saving your answer."
                : heldAnswerSaved && session.next_kind === null
                  ? "Hands-free: that was the last question. Finish the session when you are ready."
                  : `Hands-free: answer when the question has been read; a pause of ${secondsText(pauseMs / 1000)} ends your answer.`}
        </p>
      )}

      {paused && (
        <p className="notice" role="status">
          Paused. Everything so far is saved. Resume when you are ready.
        </p>
      )}
      {deferred && (
        <p className="notice" role="note">
          Feedback is held until you finish this session: no scores, measurements or hints appear while it runs.
        </p>
      )}

      <div className="card question">
        <h2>{turn.question_text}</h2>
        {turn.answer_seconds !== null && (
          <p className="muted">Aim to answer in about {turn.answer_seconds} seconds.</p>
        )}
        {session.presentation && (
          <dl className="facts">
            <dt>Purpose</dt>
            <dd>{session.presentation.purpose}</dd>
            {session.presentation.outline && (
              <>
                <dt>Your outline</dt>
                <dd className="pre">{session.presentation.outline}</dd>
              </>
            )}
          </dl>
        )}
        {speech.supported && (
          <div className="row">
            <Button type="button" onClick={() => void readAloud()} disabled={speech.speaking}>
              Read question aloud
            </Button>
            {speech.speaking && (
              <Button type="button" onClick={stopSpeech}>
                Stop reading
              </Button>
            )}
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      <p aria-live="polite" className={busy ? "notice" : "sr-only"}>
        {busy && shown
          ? shown.status === "EVALUATING" && shown.quick?.pending
            ? "Quick feedback is ready. The coach is writing the full report…"
            : STATUS_TEXT[shown.status]
          : settled
            ? "Processing finished."
            : ""}
      </p>

      {shown?.quick && !deferred && (
        <QuickFeedback quick={shown.quick} fullFeedbackShown={Boolean(report)} />
      )}

      {skipped && <p className="notice">You skipped this question.</p>}

      {shown?.error_message && (
        <div className="notice" role="alert">
          <p>{shown.error_message}</p>
          {shown.status === "TRANSCRIBED" && !deferred && (
            <Button type="button" disabled={working} onClick={() => void evaluate()}>
              Evaluate again
            </Button>
          )}
        </div>
      )}

      {shown?.awaiting_end && (
        <p className="notice" role="status">
          Answer saved. You will get feedback on it when you finish the session.
        </p>
      )}

      {showAnswerPanel && (
        <AnswerPanel
          key={`${turn.id}-${retaking ? "again" : "first"}`}
          disabled={working}
          speaking={speech.speaking}
          handsFree={autoStop}
          listen={handsFree && listenFor === turn.id && !speech.speaking}
          targetSeconds={session.presentation?.target_seconds ?? turn.answer_seconds}
          onAudio={submitAudio}
          onText={submitText}
        />
      )}
      {active && isLast && needsAnswer && !retaking && (
        <p>
          <Button type="button" disabled={working} onClick={() => void skipTurn()}>
            Skip this question
          </Button>
        </p>
      )}

      {shown?.sample_transcript && (
        <p className="notice" role="note">
          <strong>Test speech provider.</strong> This transcript is sample text, not what was said in the recording.
        </p>
      )}

      {shown?.audio?.url && (
        <div className="row">
          <audio ref={audioRef} controls preload="metadata" src={shown.audio.url} aria-label="Your answer recording" />
          <ConfirmButton
            label="Delete recording"
            question="Delete this recording? The transcript, measurements and feedback are kept. This cannot be undone."
            confirmLabel="Delete recording permanently"
            disabled={working || busy}
            onConfirm={deleteRecording}
          />
        </div>
      )}
      {shown?.audio?.deleted && (
        <p className="muted">
          The recording for this answer was deleted. Its transcript, measurements and feedback are kept.
        </p>
      )}

      {report && shown && !deferred && (
        <>
          <h2 id="full-feedback">Full feedback</h2>
          {shown.evaluation_is_stale && (
            <div className="notice" role="note">
              <p>You corrected the transcript after this feedback was produced.</p>
              <Button type="button" className="primary" disabled={working || busy} onClick={() => void evaluate()}>
                Evaluate corrected transcript
              </Button>
            </div>
          )}
          {shown.evaluation?.invalidated_reason && (
            <div className="notice" role="note">
              <p>
                This feedback relied on a source you have since deleted. It is still shown here, but it is left out of
                your progress and interview readiness until this answer is scored again.
              </p>
              <Button type="button" disabled={working || busy} onClick={() => void evaluate()}>
                Score this answer again
              </Button>
            </div>
          )}
          <ReportView
            report={report}
            metrics={(shown.metrics?.metrics as Record<string, Metric> | undefined) ?? null}
            canPlay={Boolean(shown.audio?.url)}
            onSeek={seek}
            onShowSegment={setHighlight}
          />
          <ScoringHistory
            attemptId={shown.id}
            criteria={report.criteria.map((c) => ({ id: c.id, name: c.name }))}
            busy={BUSY.has(shown.status) || working || busy}
            onStarted={() => setPulse((p) => p + 1)}
          />
        </>
      )}

      {shown?.transcript && (
        <TranscriptPanel
          segments={shown.transcript.segments as unknown as Segment[]}
          origin={shown.transcript.origin}
          revision={shown.transcript.revision}
          canPlay={Boolean(shown.audio?.url)}
          canEdit={!paused && settled && shown.input_mode === "voice" && shown.status !== "FAILED"}
          highlight={highlight}
          onSeek={seek}
          onSave={saveTranscript}
        />
      )}

      {shown?.metrics && <MetricsTable data={shown.metrics} />}

      {comparison && evaluatedId && <ComparisonTable data={comparison} currentAttemptId={evaluatedId} />}

      {(active || completed) && (closed || (completed && needsAnswer && !retaking)) && (
        <div className="row actions">
          {!skipped && (
            <Button
              type="button"
              disabled={working}
              onClick={() => {
                setAttempt(null);
                setRetaking(true);
              }}
            >
              {answered ? "Answer this question again" : "Answer this question"}
            </Button>
          )}
          {active && isLast && !deferred && shown?.status === "EVALUATED" && session.follow_up_available && (
            <Button type="button" disabled={working} onClick={() => void nextTurn("follow_up")}>
              Ask me a follow-up
            </Button>
          )}
          {active && isLast && closed && session.next_kind !== null && !(handsFree && heldAnswerSaved) && (
            <Button type="button" className="primary" disabled={working} onClick={() => void nextTurn("auto")}>
              {handsFree ? "Continue the conversation" : "Next question"}
            </Button>
          )}
          {active && isLast && closed && session.next_kind === null && (
            <>
              <span>That was the last question in this session.</span>
              <Button type="button" className="primary" disabled={working} onClick={() => void finish()}>
                Finish and see the report
              </Button>
            </>
          )}
        </div>
      )}
      {retaking && (
        <p>
          <Button type="button" onClick={() => setRetaking(false)}>
            Keep my earlier answer
          </Button>
        </p>
      )}

      {session.turns.length > 1 && (
        <nav aria-label="Questions in this session">
          <h2>Questions in this session</h2>
          <ol className="turn-list">
            {session.turns.map((t) => (
              <li key={t.id}>
                {t.id === turn.id ? (
                  <strong aria-current="true">{t.question_text}</strong>
                ) : (
                  <Link to={`/practice/${session.id}?turn=${t.id}`}>{t.question_text}</Link>
                )}{" "}
                <span className="muted">({turnSummary(t, deferred)})</span>
              </li>
            ))}
          </ol>
        </nav>
      )}

      {completed && (
        <p>
          This session has finished. <Link to={`/reports/${session.id}`}>See the session report</Link> or{" "}
          <Link to="/practice/new">start another</Link>.
          {session.plan_id && (
            <>
              {" "}
              <Link to={`/interviews/${session.plan_id}`}>See coverage for this interview plan</Link>.
            </>
          )}
        </p>
      )}
    </section>
  );
}
