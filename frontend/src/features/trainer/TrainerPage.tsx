import { useCallback, useEffect, useId, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { DrillOptions, DrillSummary, DrillView, PromptView } from "../../types/practice";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";

type Source = "deck" | "own";

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

export function TrainerPage() {
  const navigate = useNavigate();
  const ids = useId();
  const [options, setOptions] = useState<DrillOptions | null>(null);
  const [recent, setRecent] = useState<DrillSummary[]>([]);
  const [source, setSource] = useState<Source>("deck");
  const [category, setCategory] = useState("");
  const [prompt, setPrompt] = useState<PromptView | null>(null);
  const [ownPrompt, setOwnPrompt] = useState("");
  const [framework, setFramework] = useState("prep");
  const [rounds, setRounds] = useState(3);
  const [firstSeconds, setFirstSeconds] = useState(60);
  const [ladder, setLadder] = useState("steady");
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const draw = useCallback(async (cat: string, exclude?: string) => {
    const q = new URLSearchParams();
    if (cat) q.set("category", cat);
    if (exclude) q.set("exclude", exclude);
    const qs = q.toString();
    setPrompt(await apiGet<PromptView>(`/drills/prompt${qs ? `?${qs}` : ""}`));
  }, []);

  useEffect(() => {
    apiGet<DrillOptions>("/drills/options")
      .then(setOptions)
      .catch((e: unknown) => setError(message(e, "Could not load the trainer.")));
    apiGet<DrillSummary[]>("/drills")
      .then(setRecent)
      .catch(() => setRecent([]));
    draw("").catch(() => undefined);
  }, [draw]);

  const chosen = options?.frameworks.find((f) => f.id === framework) ?? null;

  async function start(body: Record<string, unknown>) {
    setStarting(true);
    setError(null);
    try {
      const d = await apiPost<DrillView>("/drills", body);
      navigate(`/trainer/${d.session_id}`);
    } catch (e) {
      setError(message(e, "Could not start the drill."));
      setStarting(false);
    }
  }

  async function quickDrill() {
    try {
      const p = await apiGet<PromptView>("/drills/prompt");
      await start({ prompt_id: p.id, framework: "prep", rounds: 3, first_seconds: 60, ladder: "steady" });
    } catch (e) {
      setError(message(e, "Could not start the drill."));
    }
  }

  const ready = source === "deck" ? prompt !== null : ownPrompt.trim().length >= 5;

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Articulation trainer</h1>
      <p className="muted">
        Say the same thing several times, better each time. After every round the app picks one thing to change, you
        try again, and it checks whether the change happened.
      </p>

      <Card>
        <CardHeader>
          <CardTitle>
            <h2 className="m-0 text-base">Quick drill</h2>
          </CardTitle>
          <CardDescription>
            A surprise prompt, point, reason, example, point, and three rounds of one minute. About five minutes.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Button type="button" className="primary" disabled={starting} onClick={() => void quickDrill()}>
            Start a quick drill
          </Button>
        </CardContent>
      </Card>

      <h2>Set up your own drill</h2>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void start(
            source === "deck"
              ? { prompt_id: prompt?.id, framework, rounds, first_seconds: firstSeconds, ladder }
              : { prompt: ownPrompt, framework, rounds, first_seconds: firstSeconds, ladder },
          );
        }}
      >
        <fieldset className="modes">
          <legend>Prompt</legend>
          <label>
            <Input type="radio" name={`${ids}-source`} checked={source === "deck"} onChange={() => setSource("deck")} />
            Surprise me
          </label>
          <label>
            <Input type="radio" name={`${ids}-source`} checked={source === "own"} onChange={() => setSource("own")} />
            My own prompt
          </label>
        </fieldset>

        {source === "deck" && (
          <div className="stack">
            <label>
              Kind of prompt
              <NativeSelect
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value);
                  void draw(e.target.value).catch(() => undefined);
                }}
              >
                <option value="">Any kind</option>
                {(options?.categories ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </NativeSelect>
            </label>
            <div className="card question" aria-live="polite">
              {prompt ? (
                <>
                  <Badge variant="brand">{prompt.category_label}</Badge>
                  <p className="drill-prompt">{prompt.text}</p>
                </>
              ) : (
                <p>Loading a prompt…</p>
              )}
              <div className="row">
                <Button type="button" onClick={() => void draw(category, prompt?.id).catch(() => undefined)}>
                  Another prompt
                </Button>
              </div>
            </div>
          </div>
        )}

        {source === "own" && (
          <label>
            Your prompt
            <Textarea
              rows={3}
              maxLength={500}
              value={ownPrompt}
              placeholder="For example: Why should we move the release by two weeks?"
              onChange={(e) => setOwnPrompt(e.target.value)}
            />
            <span className="muted">
              Anything you want to say better: a question you expect, an update you have to give, a point you keep
              fumbling.
            </span>
          </label>
        )}

        <label>
          Answer structure
          <NativeSelect value={framework} onChange={(e) => setFramework(e.target.value)}>
            {(options?.frameworks ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </NativeSelect>
        </label>
        {chosen && chosen.steps.length > 0 && (
          <div className="card">
            <p className="muted">Good for: {chosen.best_for}</p>
            <ol className="drill-steps">
              {chosen.steps.map((s, i) => (
                <li key={i}>
                  <strong>{s.label}.</strong> {s.hint}
                </li>
              ))}
            </ol>
          </div>
        )}

        <label>
          Rounds
          <NativeSelect value={String(rounds)} onChange={(e) => setRounds(Number(e.target.value))}>
            {Array.from(
              { length: (options?.max_rounds ?? 6) - (options?.min_rounds ?? 2) + 1 },
              (_, i) => i + (options?.min_rounds ?? 2),
            ).map((n) => (
              <option key={n} value={n}>
                {n} rounds
              </option>
            ))}
          </NativeSelect>
        </label>

        <fieldset className="modes">
          <legend>Time for the first round</legend>
          {(options?.windows ?? [30, 45, 60, 90, 120]).map((s) => (
            <label key={s}>
              <Input
                type="radio"
                name={`${ids}-seconds`}
                checked={firstSeconds === s}
                onChange={() => setFirstSeconds(s)}
              />
              {s} seconds
            </label>
          ))}
        </fieldset>

        <fieldset className="modes">
          <legend>Each round after that</legend>
          {(options?.ladders ?? []).map((l) => (
            <label key={l.id}>
              <Input type="radio" name={`${ids}-ladder`} checked={ladder === l.id} onChange={() => setLadder(l.id)} />
              {l.label}
            </label>
          ))}
        </fieldset>
        {ladder === "compress" && (
          <p className="muted">
            About a quarter less time each round. Saying the same thing in less time is the quickest way to find out
            what really matters in it.
          </p>
        )}

        <div>
          <Button type="submit" className="primary" disabled={starting || !ready}>
            {starting ? "Starting…" : "Start drill"}
          </Button>
        </div>
      </form>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}

      <p className="muted">
        Your prompt and the structure you choose are sent to the model with each round&apos;s transcript, the same way a
        question is. The focus for each round, the word counts and whether a round met its focus are worked out on this
        computer. The prompts and the rubric are drafts until you review them in <code>config/drill_prompts.json</code>{" "}
        and <code>config/rubrics.json</code>.
      </p>

      {recent.length > 0 && (
        <>
          <h2>Recent drills</h2>
          <ul className="cards">
            {recent.map((d) => (
              <li key={d.session_id}>
                <Link to={`/trainer/${d.session_id}`}>{d.prompt}</Link>
                <p className="muted">
                  {d.rounds} of {d.planned_rounds} rounds · {d.status === "COMPLETED" ? "finished" : "in progress"}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
