import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost } from "../../api/client";
import type { HistoryPage, PresentationSetup, SessionView } from "../../types/practice";
import { EMPTY_PRESENTATION, PresentationFields, presentationReady } from "./PresentationFields";
import { Button } from "@/components/ui/button";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Rehearse your own presentation against its purpose, audience and time (spec 3, 4). */
export function PresentationStudioPage() {
  const navigate = useNavigate();
  const [setup, setSetup] = useState<PresentationSetup>(EMPTY_PRESENTATION);
  const [past, setPast] = useState<HistoryPage | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<HistoryPage>("/history?mode=presentation_rehearsal&limit=10")
      .then(setPast)
      .catch(() => setPast(null));
  }, []);

  async function start() {
    setStarting(true);
    setError(null);
    try {
      const session = await apiPost<SessionView>("/sessions", { mode: "presentation_rehearsal", presentation: setup });
      navigate(`/practice/${session.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not start the rehearsal.");
      setStarting(false);
    }
  }

  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Presentation studio</h1>
      <p className="muted">
        Say what you are presenting, to whom and why, then rehearse it out loud. Feedback is about what you actually
        said: your outline and slide text are only the plan it is compared with. One recording can be up to 20
        minutes.
      </p>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <PresentationFields value={setup} onChange={setSetup} />
        <div>
          <Button type="submit" className="primary" disabled={starting || !presentationReady(setup)}>
            {starting ? "Starting…" : "Start rehearsal"}
          </Button>
        </div>
      </form>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {past !== null && past.items.length > 0 && (
        <>
          <h2>Earlier rehearsals</h2>
          <ul>
            {past.items.map((s) => (
              <li key={s.id}>
                <Link to={s.status === "COMPLETED" ? `/reports/${s.id}` : `/practice/${s.id}`}>{s.first_question}</Link>{" "}
                <span className="muted">({when(s.created_at)})</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
