import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { DomainView, ModeView, QuestionView, SessionView } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";

interface Props {
  title: string;
  intro: string;
  kinds: string[]; // taxonomy domain kinds shown on this page
}

/**
 * A topic catalog: every seed question under its main topic, ready to practise.
 * Technical lab and Executive gym are this page with different domains (spec 3).
 */
export function CatalogPage({ title, intro, kinds }: Props) {
  const navigate = useNavigate();
  const [domains, setDomains] = useState<DomainView[] | null>(null);
  const [questions, setQuestions] = useState<QuestionView[]>([]);
  const [modes, setModes] = useState<Record<string, string>>({});
  const [domainId, setDomainId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      apiGet<DomainView[]>("/taxonomy"),
      apiGet<QuestionView[]>("/questions"),
      apiGet<ModeView[]>("/modes"),
    ])
      .then(([d, q, m]) => {
        setDomains(d);
        setQuestions(q);
        setModes(Object.fromEntries(m.map((x) => [x.id, x.label])));
      })
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load the catalog."));
  }, []);

  const shown = useMemo(
    () => (domains ?? []).filter((d) => kinds.includes(d.kind) && (domainId === "" || d.id === domainId)),
    [domains, kinds, domainId],
  );
  const byTopic = useMemo(() => {
    const map = new Map<string, QuestionView[]>();
    for (const q of questions) {
      const key = q.tags[0];
      map.set(key, [...(map.get(key) ?? []), q]);
    }
    return map;
  }, [questions]);

  async function practise(q: QuestionView) {
    setStarting(q.id);
    setError(null);
    try {
      const session = await apiPost<SessionView>("/sessions", { mode: q.mode, question_id: q.id, difficulty: q.difficulty });
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not start the session.");
      setStarting(null);
    }
  }

  const options = (domains ?? []).filter((d) => kinds.includes(d.kind));
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">{title}</h1>
      <p className="muted">{intro}</p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {domains === null && !error && <p>Loading…</p>}
      {options.length > 1 && (
        <div className="filters">
          <label>
            Area
            <NativeSelect value={domainId} onChange={(e) => setDomainId(e.target.value)}>
              <option value="">All areas</option>
              {options.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </NativeSelect>
          </label>
        </div>
      )}
      {shown.map((d) => (
        <div key={d.id}>
          <h2>{d.name}</h2>
          {d.topics.map((t) => {
            const list = byTopic.get(t.id) ?? [];
            return (
              <div key={t.id}>
                <h3>{t.name}</h3>
                {list.length === 0 ? (
                  <p className="muted">No seed question on this topic yet.</p>
                ) : (
                  <ul className="cards">
                    {list.map((q) => (
                      <li key={q.id}>
                        <p>{q.body}</p>
                        <p className="muted">
                          {modes[q.mode] ?? q.mode} · difficulty {q.difficulty}
                          {q.answer_seconds ? ` · about ${q.answer_seconds} seconds` : ""} ·{" "}
                          {q.status === "verified" ? "answer key reviewed" : "draft answer key"}
                          {q.basis === "conceptual" ? ", conceptual (no verified source)" : ", sourced"}
                        </p>
                        <Button
                          type="button"
                          disabled={starting !== null}
                          aria-label={`Practise this question: ${q.body.slice(0, 80)}`}
                          onClick={() => void practise(q)}
                        >
                          {starting === q.id ? "Starting…" : "Practise this question"}
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
      ))}
    </section>
  );
}

export function TechnicalLabPage() {
  return (
    <CatalogPage
      title="Technical lab"
      intro="Every technical question by topic: deep dives, teach-backs and system design defenses. Pick one to practise it now."
      kinds={["technical"]}
    />
  );
}

export function ExecutiveGymPage() {
  return (
    <CatalogPage
      title="Executive gym"
      intro="Leadership scenarios, executive briefings and behavioral questions by topic. Pick one to practise it now."
      kinds={["leadership", "behavioral"]}
    />
  );
}
