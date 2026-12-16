import { useEffect, useId, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { PlanSummary, PlanView, SettingsView } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Paste a job description and get an interview plan that says what it covers (spec 3, 4). */
export function InterviewLabPage() {
  const navigate = useNavigate();
  const groupId = useId();
  const [plans, setPlans] = useState<PlanSummary[] | null>(null);
  const [sdk, setSdk] = useState(false);
  const [role, setRole] = useState("");
  const [level, setLevel] = useState("");
  const [text, setText] = useState("");
  const [minutes, setMinutes] = useState(45);
  const [difficulty, setDifficulty] = useState(3);
  const [style, setStyle] = useState<"standard" | "panel">("standard");
  const [useModel, setUseModel] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<PlanSummary[]>("/interviews/plans")
      .then(setPlans)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load your interview plans."));
    apiGet<SettingsView>("/settings")
      .then((s) => setSdk(s.gateway_mode !== "mock"))
      .catch(() => setSdk(false));
  }, []);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const plan = await apiPost<PlanView>("/interviews/plans", {
        target_role: role,
        role_level: level,
        job_description: text,
        minutes,
        difficulty,
        style,
        use_model: sdk && useModel,
      });
      navigate(`/interviews/${plan.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not build the interview plan.");
      setBusy(false);
    }
  }

  const tooShort = text.trim().length < 40;
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Interview lab</h1>
      <p className="muted">
        Paste a job description. The app maps it onto its topic catalog, quoting the line each requirement came from,
        and plans a mock interview around the most important ones.
      </p>

      {plans !== null && plans.length > 0 && (
        <>
          <h2>Your interview plans</h2>
          <ul className="cards">
            {plans.map((p) => (
              <li key={p.id}>
                <Link to={`/interviews/${p.id}`}>
                  {p.target_role}
                  {p.role_level ? ` (${p.role_level})` : ""}
                </Link>
                <p className="muted">
                  {when(p.created_at)} · {p.competency_count} competencies · {p.question_count} questions ·{" "}
                  {p.session_count === 0
                    ? "not practised yet"
                    : `${p.session_count} interview${p.session_count === 1 ? "" : "s"}`}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}

      <h2>New interview plan</h2>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void create();
        }}
      >
        <label>
          Target role
          <Input type="text" required maxLength={200} value={role} onChange={(e) => setRole(e.target.value)} />
        </label>
        <label>
          Level (optional)
          <Input
            type="text"
            maxLength={50}
            placeholder="For example Director"
            value={level}
            onChange={(e) => setLevel(e.target.value)}
          />
        </label>
        <label>
          Job description
          <Textarea
            required
            rows={12}
            maxLength={20000}
            value={text}
            aria-describedby={`${groupId}-jd-help`}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        <p className="muted" id={`${groupId}-jd-help`}>
          Include the responsibilities and requirements. The text stays on this computer
          {sdk ? " unless you tick the box below." : "."}
        </p>
        <label>
          Interview length
          <NativeSelect value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {[30, 45, 60, 90].map((m) => (
              <option key={m} value={m}>
                {m} minutes
              </option>
            ))}
          </NativeSelect>
        </label>
        <fieldset className="modes">
          <legend>Who interviews you?</legend>
          <label>
            <Input
              type="radio"
              name={`${groupId}-style`}
              checked={style === "standard"}
              onChange={() => setStyle("standard")}
            />
            One interviewer
          </label>
          <label>
            <Input type="radio" name={`${groupId}-style`} checked={style === "panel"} onChange={() => setStyle("panel")} />
            A panel (a different interviewer for each area)
          </label>
        </fieldset>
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
        {sdk && (
          <label className="check">
            <Input type="checkbox" checked={useModel} onChange={(e) => setUseModel(e.target.checked)} />
            Also ask the model to read the job description (sends the text to your model provider)
          </label>
        )}
        {sdk && (
          <p className="muted">
            When the question bank has no question for a requirement, the model writes one as the interviewer. That
            request carries your target role. With the box ticked it also carries the line the requirement was quoted
            from. Without the box, no part of the job description is sent.
          </p>
        )}
        <div>
          <Button type="submit" className="primary" disabled={busy || tooShort || role.trim() === ""}>
            {busy ? "Building the plan…" : "Build interview plan"}
          </Button>
        </div>
      </form>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
