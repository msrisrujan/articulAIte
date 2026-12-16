import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { QuestionCreate, SessionView, TopicCreate, UserQuestionView, UserTopicView } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";

type Kind = TopicCreate["kind"];
type QuestionMode = QuestionCreate["mode"];

const KINDS: { id: Kind; label: string }[] = [
  { id: "technical", label: "Technical" },
  { id: "leadership", label: "Leadership and communication" },
  { id: "behavioral", label: "Behavioral (past experience)" },
];

// The kinds of question that fit each kind of topic, most likely first.
const MODES: Record<Kind, { id: QuestionMode; label: string }[]> = {
  technical: [
    { id: "technical_deep_dive", label: "Technical deep dive" },
    { id: "technical_teach_back", label: "Technical teach-back" },
    { id: "system_design_defense", label: "System design defense" },
    { id: "impromptu", label: "Impromptu articulation" },
  ],
  leadership: [
    { id: "leadership_scenario", label: "Leadership scenario" },
    { id: "executive_briefing", label: "Executive briefing" },
    { id: "impromptu", label: "Impromptu articulation" },
  ],
  behavioral: [
    { id: "behavioral_interview", label: "Behavioral interview" },
    { id: "impromptu", label: "Impromptu articulation" },
  ],
};

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

/**
 * Your topics (ADR 0013): topics and questions you add yourself. They join the labs,
 * the practice setup, interview plans and Progress. Everything here is typed by you.
 */
export function TopicsPage() {
  const navigate = useNavigate();
  const [topics, setTopics] = useState<UserTopicView[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState<Kind>("technical");
  const [description, setDescription] = useState("");
  const [keywords, setKeywords] = useState("");
  const [starting, setStarting] = useState<string | null>(null);

  useEffect(() => {
    apiGet<UserTopicView[]>("/topics")
      .then(setTopics)
      .catch((e: unknown) => setError(message(e, "Could not load your topics.")));
  }, []);

  function replace(topic: UserTopicView) {
    setTopics((all) => (all ?? []).map((t) => (t.id === topic.id ? topic : t)));
  }

  async function addTopic() {
    setError(null);
    try {
      const body: TopicCreate = {
        name: name.trim(),
        kind,
        description: description.trim(),
        keywords: keywords
          .split(",")
          .map((k) => k.trim())
          .filter((k) => k.length >= 2),
      };
      const topic = await apiPost<UserTopicView>("/topics", body);
      setTopics((all) => [...(all ?? []), topic]);
      setName("");
      setDescription("");
      setKeywords("");
      setNotice(`Added “${topic.name}”. Now add a question to practise on it.`);
    } catch (e) {
      setError(message(e, "Could not add the topic."));
    }
  }

  async function removeTopic(topic: UserTopicView) {
    setError(null);
    try {
      setTopics(await apiPost<UserTopicView[]>(`/topics/${topic.id}/archive`));
      setNotice(`Removed “${topic.name}”. Earlier answers on it keep their feedback.`);
    } catch (e) {
      setError(message(e, "Could not remove the topic."));
    }
  }

  async function removeQuestion(q: UserQuestionView) {
    setError(null);
    try {
      replace(await apiPost<UserTopicView>(`/topics/questions/${q.id}/archive`));
      setNotice("Removed the question. Earlier answers to it keep their feedback.");
    } catch (e) {
      setError(message(e, "Could not remove the question."));
    }
  }

  async function practise(q: UserQuestionView) {
    setStarting(q.id);
    setError(null);
    try {
      const session = await apiPost<SessionView>("/sessions", { mode: q.mode, question_id: q.id, difficulty: q.difficulty });
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(message(e, "Could not start the session."));
      setStarting(null);
    }
  }

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Your topics</h1>
      <p className="muted">
        Add the topics you want to practise and write your own questions for them. They appear in the Technical lab,
        the Executive gym, the practice setup, interview plans and Progress, next to the built-in ones.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p aria-live="polite" className={notice ? "notice" : "sr-only"}>
        {notice ?? ""}
      </p>

      <h2>Add a topic</h2>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void addTopic();
        }}
      >
        <label>
          Topic name
          <Input type="text" required minLength={2} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          Kind of topic
          <NativeSelect value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            {KINDS.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label>
          Notes for yourself (optional, never sent to a model)
          <Textarea rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
        <label>
          Other words a job description might use for it, separated by commas (optional)
          <Input type="text" value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        </label>
        <div>
          <Button type="submit" disabled={name.trim().length < 2}>
            Add topic
          </Button>
        </div>
      </form>

      {topics === null && !error && <p>Loading…</p>}
      {topics !== null && topics.length === 0 && (
        <p className="muted">No topics yet. The built-in questions are in the Technical lab and the Executive gym.</p>
      )}
      {(topics ?? []).map((t) => (
        <TopicCard
          key={t.id}
          topic={t}
          starting={starting}
          onChanged={replace}
          onError={setError}
          onPractise={(q) => void practise(q)}
          onRemoveQuestion={(q) => removeQuestion(q)}
          onRemove={() => removeTopic(t)}
        />
      ))}
    </section>
  );
}

interface CardProps {
  topic: UserTopicView;
  starting: string | null;
  onChanged: (t: UserTopicView) => void;
  onError: (message: string | null) => void;
  onPractise: (q: UserQuestionView) => void;
  onRemoveQuestion: (q: UserQuestionView) => Promise<void>;
  onRemove: () => Promise<void>;
}

function TopicCard({ topic, starting, onChanged, onError, onPractise, onRemoveQuestion, onRemove }: CardProps) {
  const modes = MODES[topic.kind];
  const [mode, setMode] = useState<QuestionMode>(modes[0].id);
  const [body, setBody] = useState("");
  const [points, setPoints] = useState("");
  const [mistakes, setMistakes] = useState("");
  const [difficulty, setDifficulty] = useState(3);
  const [seconds, setSeconds] = useState("");
  const [saving, setSaving] = useState(false);
  const id = topic.id;

  async function addQuestion() {
    setSaving(true);
    onError(null);
    try {
      const request: QuestionCreate = {
        mode,
        body: body.trim(),
        points: lines(points),
        mistakes: lines(mistakes),
        difficulty,
        answer_seconds: seconds.trim() ? Number(seconds) : null,
      };
      onChanged(await apiPost<UserTopicView>(`/topics/${id}/questions`, request));
      setBody("");
      setPoints("");
      setMistakes("");
      setSeconds("");
    } catch (e) {
      onError(message(e, "Could not add the question."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="topic" aria-labelledby={`${id}-name`}>
      <h2 id={`${id}-name`}>{topic.name}</h2>
      <p className="muted">
        {topic.area}
        {topic.keywords.length > 0 ? ` · also matches: ${topic.keywords.join(", ")}` : ""}
      </p>
      {topic.description && <p>{topic.description}</p>}
      {topic.questions.length === 0 ? (
        <p className="muted">No questions on this topic yet.</p>
      ) : (
        <ul className="cards">
          {topic.questions.map((q) => (
            <li key={q.id}>
              <p>{q.body}</p>
              <p className="muted">
                {q.mode_label} · difficulty {q.difficulty}
                {q.answer_seconds ? ` · about ${q.answer_seconds} seconds` : ""}
              </p>
              <p className="muted">A strong answer covers: {q.points.join("; ")}</p>
              <div className="row">
                <Button
                  type="button"
                  disabled={starting !== null}
                  aria-label={`Practise this question: ${q.body.slice(0, 80)}`}
                  onClick={() => onPractise(q)}
                >
                  {starting === q.id ? "Starting…" : "Practise this question"}
                </Button>
                <ConfirmButton
                  label="Remove question"
                  question="Remove this question from your lists? Earlier answers to it keep their feedback."
                  confirmLabel="Remove question"
                  onConfirm={() => onRemoveQuestion(q)}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
      <h3>Add a question to {topic.name}</h3>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void addQuestion();
        }}
      >
        <label>
          Kind of question
          <NativeSelect value={mode} onChange={(e) => setMode(e.target.value as QuestionMode)}>
            {modes.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label>
          Question
          <Textarea rows={3} minLength={20} maxLength={1000} value={body} onChange={(e) => setBody(e.target.value)} />
        </label>
        <label>
          What a strong answer covers, one point per line
          <Textarea rows={4} value={points} onChange={(e) => setPoints(e.target.value)} />
        </label>
        <label>
          Common mistakes, one per line (optional)
          <Textarea rows={2} value={mistakes} onChange={(e) => setMistakes(e.target.value)} />
        </label>
        <div className="row">
          <label>
            Difficulty (1 to 5)
            <Input
              type="number"
              min={1}
              max={5}
              value={difficulty}
              onChange={(e) => setDifficulty(Math.min(5, Math.max(1, Number(e.target.value) || 3)))}
            />
          </label>
          <label>
            Answer time in seconds (optional)
            <Input type="number" min={10} max={1200} value={seconds} onChange={(e) => setSeconds(e.target.value)} />
          </label>
        </div>
        <div>
          <Button type="submit" disabled={saving || body.trim().length < 20 || lines(points).length === 0}>
            {saving ? "Adding…" : "Add question"}
          </Button>
        </div>
      </form>
      <ConfirmButton
        label={`Remove topic ${topic.name}`}
        question={`Remove “${topic.name}” and its questions from your lists? Earlier answers keep their feedback.`}
        confirmLabel="Remove topic"
        onConfirm={onRemove}
      />
    </div>
  );
}
