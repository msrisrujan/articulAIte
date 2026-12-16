import { useEffect, useId, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { ModeView, PresentationSetup, RoleLevelView, SessionView } from "../../types/practice";
import { EMPTY_PRESENTATION, PresentationFields, presentationReady } from "../presentations/PresentationFields";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

export function NewPracticePage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [modes, setModes] = useState<ModeView[] | null>(null);
  const [modeId, setModeId] = useState(params.get("mode") ?? "technical_deep_dive");
  const [topic, setTopic] = useState("");
  const [difficulty, setDifficulty] = useState(3);
  const [answerSeconds, setAnswerSeconds] = useState<number | null>(null);
  const [feedbackAtEnd, setFeedbackAtEnd] = useState(false);
  const [persona, setPersona] = useState("");
  const [roleLevel, setRoleLevel] = useState("");
  const [roleLevels, setRoleLevels] = useState<RoleLevelView[]>([]);
  const [presentation, setPresentation] = useState<PresentationSetup>(EMPTY_PRESENTATION);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const groupId = useId();

  useEffect(() => {
    apiGet<ModeView[]>("/modes")
      .then(setModes)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load the practice modes."));
    apiGet<RoleLevelView[]>("/role-levels")
      .then(setRoleLevels)
      .catch(() => setRoleLevels([]));
  }, []);

  const mode = modes?.find((m) => m.id === modeId) ?? modes?.[0] ?? null;

  function choose(next: ModeView) {
    setModeId(next.id);
    setTopic("");
    setPersona("");
    setFeedbackAtEnd(false);
    setAnswerSeconds(next.answer_seconds.length ? next.answer_seconds[Math.floor(next.answer_seconds.length / 2)] : null);
  }

  async function start() {
    if (!mode) return;
    setStarting(true);
    setError(null);
    try {
      const session = await apiPost<SessionView>("/sessions", {
        mode: mode.id,
        topic: mode.topics.length && topic ? topic : null,
        difficulty,
        feedback_at_end: mode.feedback_choice && feedbackAtEnd,
        answer_seconds: mode.answer_seconds.length ? (answerSeconds ?? mode.answer_seconds[1] ?? mode.answer_seconds[0]) : null,
        persona: persona || null,
        role_level: roleLevel || null,
        presentation: mode.presentation ? presentation : null,
      });
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not start the session.");
      setStarting(false);
    }
  }

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Practice</h1>
      <p className="muted">
        One question at a time. Answer by voice or text, then get feedback tied to what you actually said.
      </p>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <fieldset className="mode-list">
          <legend>Mode</legend>
          {modes === null && !error && <p>Loading…</p>}
          {(modes ?? []).map((m) => (
            <label key={m.id} className={`mode-card${mode?.id === m.id ? " selected" : ""}`}>
              <Input type="radio" name={`${groupId}-mode`} checked={mode?.id === m.id} onChange={() => choose(m)} />
              <span>
                <strong>{m.label}</strong>
                <span className="muted">
                  {" "}
                  · about {m.default_minutes} min · {m.persona_label}
                </span>
                <br />
                {m.summary}
              </span>
            </label>
          ))}
        </fieldset>

        {mode && mode.topics.length > 0 && (
          <label>
            Topic
            <NativeSelect value={topic} onChange={(e) => setTopic(e.target.value)}>
              <option value="">Any topic</option>
              {mode.topics.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </NativeSelect>
          </label>
        )}

        {mode && mode.personas.length > 1 && (
          <label>
            Interviewer
            <NativeSelect value={persona} onChange={(e) => setPersona(e.target.value)}>
              {mode.personas.map((p, i) => (
                <option key={p.id} value={i === 0 ? "" : p.id}>
                  {p.label}
                  {i === 0 ? " (usual for this mode)" : ""}
                </option>
              ))}
            </NativeSelect>
          </label>
        )}

        {mode?.presentation && <PresentationFields value={presentation} onChange={setPresentation} />}

        {mode && mode.answer_seconds.length > 0 && (
          <fieldset className="modes">
            <legend>Answer length</legend>
            {mode.answer_seconds.map((s) => (
              <label key={s}>
                <Input
                  type="radio"
                  name={`${groupId}-seconds`}
                  checked={(answerSeconds ?? mode.answer_seconds[Math.floor(mode.answer_seconds.length / 2)]) === s}
                  onChange={() => setAnswerSeconds(s)}
                />
                {s} seconds
              </label>
            ))}
          </fieldset>
        )}

        {mode && mode.feedback_choice && (
          <fieldset className="modes">
            <legend>When do you want feedback?</legend>
            <label>
              <Input type="radio" name={`${groupId}-feedback`} checked={!feedbackAtEnd} onChange={() => setFeedbackAtEnd(false)} />
              After each answer
            </label>
            <label>
              <Input type="radio" name={`${groupId}-feedback`} checked={feedbackAtEnd} onChange={() => setFeedbackAtEnd(true)} />
              At the end of the session
            </label>
          </fieldset>
        )}
        {mode?.delayed_feedback && (
          <p className="notice" role="note">
            Like a real interview, there are no scores or hints while it runs. You get feedback on every answer when
            you finish.
          </p>
        )}

        {mode && !mode.presentation && (
          <label>
            Difficulty (1 easiest, 5 hardest)
            <Input
              type="number"
              min={1}
              max={5}
              value={difficulty}
              onChange={(e) => setDifficulty(Math.min(5, Math.max(1, Number(e.target.value) || 3)))}
            />
          </label>
        )}
        {mode && !mode.presentation && roleLevels.length > 0 && (
          <label>
            Role level
            <NativeSelect value={roleLevel} onChange={(e) => setRoleLevel(e.target.value)}>
              <option value="">Senior (the standard wording and weights)</option>
              {roleLevels.map((r) => (
                <option key={r.level} value={r.level}>
                  {r.level.charAt(0).toUpperCase() + r.level.slice(1)} ({r.questions} question(s) worded for it
                  {r.rubrics.length ? `; its own weights in ${r.rubrics.join(", ")}` : ""})
                </option>
              ))}
            </NativeSelect>
          </label>
        )}
        <div>
          <Button
            type="submit"
            className="primary"
            disabled={starting || mode === null || (mode.presentation && !presentationReady(presentation))}
          >
            {starting ? "Starting…" : "Start session"}
          </Button>
        </div>
      </form>
      {mode && !mode.presentation && (
        <p className="muted">
          {mode.question_count} seed questions in this mode. Rubrics and answer keys are drafts until you review them
          in <code>config/rubrics.json</code> and <code>config/questions.json</code>.
        </p>
      )}
      {mode?.presentation && (
        <p className="muted">
          You are judged on what you actually say, against the purpose and audience you give here. The rubric is a
          draft until you review it in <code>config/rubrics.json</code>.
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
