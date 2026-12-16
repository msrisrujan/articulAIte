import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiDelete, apiGet } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { Deleted, HistoryItem, HistoryPage as Page, ModeView } from "../../types/practice";
import { one, percent } from "../practice/format";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const STATUS: Record<string, string> = { ACTIVE: "In progress", PAUSED: "Paused", COMPLETED: "Finished" };
const PAGE_SIZE = 20;

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function feedback(item: HistoryItem): string {
  if (item.answered_count === 0) return "No answers";
  const parts = item.scores.map((s) =>
    s.final !== null ? `${one(s.final)} (coverage ${percent(s.coverage)})` : `withheld (coverage ${percent(s.coverage)})`,
  );
  if (item.awaiting_feedback > 0) {
    parts.push(
      item.feedback_policy === "end" && item.status !== "COMPLETED"
        ? `${item.awaiting_feedback} held until the session is finished`
        : `${item.awaiting_feedback} without feedback yet`,
    );
  }
  return parts.join(", ");
}

/** Local calendar day -> ISO instant, so "from" and "to" mean the user's own days. */
function dayStart(day: string, addDays = 0): string | null {
  if (!day) return null;
  const d = new Date(`${day}T00:00:00`);
  if (Number.isNaN(d.getTime())) return null;
  d.setDate(d.getDate() + addDays);
  return d.toISOString();
}

export function HistoryPage() {
  const [modes, setModes] = useState<ModeView[]>([]);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [mode, setMode] = useState("");
  const [status, setStatus] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    apiGet<ModeView[]>("/modes")
      .then(setModes)
      .catch(() => undefined);
  }, []);

  const load = useCallback(async () => {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (applied.trim()) p.set("q", applied.trim());
    if (mode) p.set("mode", mode);
    if (status) p.set("status", status);
    const since = dayStart(from);
    const until = dayStart(to, 1);
    if (since) p.set("since", since);
    if (until) p.set("until", until);
    setPage(await apiGet<Page>(`/history?${p.toString()}`));
  }, [applied, mode, status, from, to, offset]);

  useEffect(() => {
    load().catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load your history."));
  }, [load]);

  async function remove(item: HistoryItem) {
    setError(null);
    try {
      const out = await apiDelete<Deleted>(`/sessions/${item.id}?confirm=true`);
      setNotice(`Session deleted, with ${out.deleted_recordings} recording(s).`);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not delete the session.");
    }
  }

  const filtered = Boolean(applied.trim() || mode || status || from || to);
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">History</h1>
      <form
        className="filters"
        role="search"
        aria-label="Filter sessions"
        onSubmit={(e) => {
          e.preventDefault();
          setOffset(0);
          setApplied(query);
        }}
      >
        <label>
          Search question text
          <Input type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <label>
          Mode
          <NativeSelect
            value={mode}
            onChange={(e) => {
              setOffset(0);
              setMode(e.target.value);
            }}
          >
            <option value="">All modes</option>
            {modes.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </NativeSelect>
        </label>
        <label>
          Status
          <NativeSelect
            value={status}
            onChange={(e) => {
              setOffset(0);
              setStatus(e.target.value);
            }}
          >
            <option value="">Any status</option>
            <option value="ACTIVE">In progress</option>
            <option value="PAUSED">Paused</option>
            <option value="COMPLETED">Finished</option>
          </NativeSelect>
        </label>
        <label>
          From
          <Input
            type="date"
            value={from}
            onChange={(e) => {
              setOffset(0);
              setFrom(e.target.value);
            }}
          />
        </label>
        <label>
          To
          <Input
            type="date"
            value={to}
            onChange={(e) => {
              setOffset(0);
              setTo(e.target.value);
            }}
          />
        </label>
        <Button type="submit">Search</Button>
      </form>

      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p aria-live="polite" className={notice ? "notice" : "sr-only"}>
        {notice ?? ""}
      </p>

      {page === null && !error && <p>Loading…</p>}
      {page !== null && page.total === 0 && (
        <p className="muted">
          {filtered ? (
            "No sessions match these filters."
          ) : (
            <>
              You have no practice sessions yet. <Link to="/practice/new">Start one</Link>.
            </>
          )}
        </p>
      )}
      {page !== null && page.total > 0 && (
        <>
          <p className="muted">
            {page.total} session{page.total === 1 ? "" : "s"}
            {page.total > PAGE_SIZE ? `, showing ${offset + 1} to ${offset + page.items.length}` : ""}. Each score
            belongs to one answer; scores from different rubrics are not averaged together.
          </p>
          <ul className="plain">
            {page.items.map((item) => (
              <li key={item.id} className="criterion">
                <h2 className="item-title">
                  {item.mode_label} · {when(item.created_at)}
                </h2>
                <p>{item.first_question}</p>
                <p className="muted">
                  {STATUS[item.status] ?? item.status} · {item.turn_count} question{item.turn_count === 1 ? "" : "s"},{" "}
                  {item.answered_count} answered · Scores: {feedback(item)}
                  {item.is_fixture ? " · sample data, not an assessment" : ""}
                </p>
                <div className="row">
                  {item.status !== "COMPLETED" && <Link to={`/practice/${item.id}`}>Resume</Link>}
                  <Link to={`/reports/${item.id}`}>Report</Link>
                  {!(item.feedback_policy === "end" && item.status !== "COMPLETED") && (
                    <>
                      <a href={`/api/v1/sessions/${item.id}/export?format=md`} download>
                        Export Markdown
                      </a>
                      <a href={`/api/v1/sessions/${item.id}/export?format=json`} download>
                        Export JSON
                      </a>
                    </>
                  )}
                  <ConfirmButton
                    label="Delete"
                    question="Delete this session with its recordings, transcripts, measurements and feedback? This cannot be undone."
                    confirmLabel="Delete session permanently"
                    onConfirm={() => remove(item)}
                  />
                </div>
              </li>
            ))}
          </ul>
          {page.total > PAGE_SIZE && (
            <div className="row">
              <Button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
                Newer
              </Button>
              <Button
                type="button"
                disabled={offset + PAGE_SIZE >= page.total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Older
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
