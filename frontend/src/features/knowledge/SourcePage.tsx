import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, apiDelete, apiGet, apiPost, apiPut } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { ChunkView, SourceDeleted, SourceDetail, SourceView } from "../../types/practice";
import { CATEGORIES, CATEGORY_HELP, categoryLabel, partLabel, statusLabel, typeLabel, when } from "./labels";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";

const PAGE = 20;
type Category = "user_notes" | "authoritative";

/** One source: read what was extracted, approve or withdraw it, edit its label, delete it. */
export function SourcePage() {
  const { sourceId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const ids = useId();
  const partParam = params.get("part");
  const wanted = partParam !== null && /^\d+$/.test(partParam) ? Number(partParam) : null;

  const [source, setSource] = useState<SourceView | null>(null);
  const [chunks, setChunks] = useState<ChunkView[]>([]);
  const [first, setFirst] = useState(0); // ordinal of the first part shown
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>((location.state as { status?: string } | null)?.status ?? null);
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState(false);
  const [keep, setKeep] = useState(false);
  const highlight = useRef<HTMLLIElement | null>(null);

  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<Category>("user_notes");
  const [author, setAuthor] = useState("");
  const [published, setPublished] = useState("");
  const [url, setUrl] = useState("");

  const adopt = useCallback((s: SourceView) => {
    setSource(s);
    setTitle(s.title);
    setCategory(s.category === "authoritative" ? "authoritative" : "user_notes");
    setAuthor(s.author);
    setPublished(s.published);
    setUrl(s.url ?? "");
  }, []);

  useEffect(() => {
    if (!sourceId) return;
    const offset = wanted === null ? 0 : Math.floor(wanted / PAGE) * PAGE;
    apiGet<SourceDetail>(`/sources/${sourceId}?offset=${offset}&limit=${PAGE}`)
      .then((d) => {
        adopt(d);
        setChunks(d.chunks);
        setFirst(offset);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 404) setMissing(true);
        else setError(e instanceof ApiError ? e.body.message : "Could not load this source.");
      });
  }, [sourceId, wanted, adopt]);

  useEffect(() => {
    highlight.current?.scrollIntoView?.({ block: "center" });
  }, [chunks, wanted]);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  async function more(direction: "earlier" | "later") {
    if (!sourceId) return;
    const offset = direction === "later" ? first + chunks.length : Math.max(0, first - PAGE);
    await run(async () => {
      const d = await apiGet<SourceDetail>(`/sources/${sourceId}?offset=${offset}&limit=${PAGE}`);
      if (direction === "later") setChunks((c) => [...c, ...d.chunks]);
      else {
        setChunks((c) => [...d.chunks, ...c]);
        setFirst(offset);
      }
    }, "Could not load more of this source.");
  }

  if (missing) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Source</h1>
        <p>
          This source does not exist. It may have been deleted. <Link to="/knowledge">Back to the knowledge base</Link>
        </p>
      </section>
    );
  }
  if (!source) {
    return (
      <section aria-labelledby="page-title">
        <h1 id="page-title">Source</h1>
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

  const parsed = source.parse_status === "parsed";
  const safeUrl = source.url && /^https?:\/\//.test(source.url) ? source.url : null;
  const shownTo = first + chunks.length;
  const used = source.cited_by_reports;
  return (
    <section aria-labelledby="page-title">
      <p>
        <Link to="/knowledge">Knowledge base</Link>
      </p>
      <h1 id="page-title">{source.title}</h1>
      <p className="muted">
        <span className="tag">{statusLabel(source)}</span> {typeLabel(source.source_type)} ·{" "}
        {categoryLabel(source.category)} · added {when(source.imported_at)}
        {source.original_name ? ` · from ${source.original_name}` : ""}
        {source.author ? ` · by ${source.author}` : ""}
        {source.published ? ` · published ${source.published}` : ""}
        {safeUrl && (
          <>
            {" · "}
            <a href={safeUrl} target="_blank" rel="noreferrer noopener">
              Original (opens in a new tab)
            </a>
          </>
        )}
      </p>
      {status && (
        <p className="notice" role="status">
          {status}
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {source.notes.length > 0 && (
        <ul>
          {source.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}

      <h2>Approval</h2>
      {!parsed ? (
        <p>
          No text could be read from this source, so there is nothing to approve. You can delete it and try another
          copy.
        </p>
      ) : source.approved ? (
        <>
          <p>
            Approved{source.approved_at ? ` on ${when(source.approved_at)}` : ""}. This text is searchable, and short
            excerpts of it may be sent to the model that judges your technical answers.
          </p>
          <div className="row">
            <Button
              type="button"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  adopt(await apiPost<SourceView>(`/sources/${source.id}/revoke`));
                  setStatus("Approval withdrawn. This source is no longer searched or sent to a model.");
                }, "Could not withdraw the approval.")
              }
            >
              Withdraw approval
            </Button>
          </div>
        </>
      ) : (
        <>
          <p>
            Read the text below first: it is what the app took from your document. Approving it makes it searchable and
            lets the app send short excerpts of it to the model that judges your technical answers. Until then it stays
            on this computer and is not used.
          </p>
          <div className="row">
            <Button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  adopt(await apiPost<SourceView>(`/sources/${source.id}/approve`));
                  setStatus("Approved. This source can now be searched and used to check your answers.");
                }, "Could not approve this source.")
              }
            >
              Approve this text
            </Button>
          </div>
        </>
      )}

      {parsed && (
        <>
          <h2>Text taken from this source</h2>
          <p className="muted">
            {source.char_count.toLocaleString()} characters in {source.chunk_count} part
            {source.chunk_count === 1 ? "" : "s"}. Showing parts {first + 1} to {shownTo}.
          </p>
          {first > 0 && (
            <div className="row">
              <Button type="button" disabled={busy} onClick={() => void more("earlier")}>
                Show earlier parts
              </Button>
            </div>
          )}
          <ol className="plain parts">
            {chunks.map((c) => (
              <li
                key={c.id}
                ref={c.ordinal === wanted ? highlight : undefined}
                className={c.ordinal === wanted ? "part highlight" : "part"}
              >
                <p className="label">
                  {partLabel(c.ordinal, c.where)}
                  {c.ordinal === wanted && <span className="muted"> (the excerpt you followed a link to)</span>}
                </p>
                <p className="pre">{c.text}</p>
              </li>
            ))}
          </ol>
          {shownTo < source.chunk_count && (
            <div className="row">
              <Button type="button" disabled={busy} onClick={() => void more("later")}>
                Show more parts
              </Button>
            </div>
          )}
        </>
      )}

      <h2>Details</h2>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            adopt(
              await apiPut<SourceView>(`/sources/${source.id}`, {
                title: title.trim() || source.title,
                category,
                author: author.trim(),
                published,
                url: url.trim(),
              }),
            );
            setStatus("Details saved.");
          }, "Could not save the details.");
        }}
      >
        <label>
          Title
          <Input type="text" required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label>
          What is it?
          <NativeSelect
            value={category}
            aria-describedby={`${ids}-kind-help`}
            onChange={(e) => setCategory(e.target.value as Category)}
          >
            {CATEGORIES.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </NativeSelect>
        </label>
        <p className="muted" id={`${ids}-kind-help`}>
          {CATEGORY_HELP}
        </p>
        <label>
          Author
          <Input type="text" maxLength={200} value={author} onChange={(e) => setAuthor(e.target.value)} />
        </label>
        <label>
          Published on
          <Input type="date" value={published} onChange={(e) => setPublished(e.target.value)} />
        </label>
        <label>
          Link
          <Input
            type="text"
            inputMode="url"
            maxLength={2000}
            placeholder="https://"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </label>
        <div className="row">
          <Button type="submit" disabled={busy}>
            Save details
          </Button>
        </div>
      </form>

      <div className="actions">
        <ConfirmButton
          label="Delete this source"
          question={
            used > 0 ? (
              <>
                Delete this source and its text? Feedback on {used} answer{used === 1 ? "" : "s"} rests on it. That
                feedback stays readable but is marked, and it is left out of your progress and interview readiness
                until you score those answers again. This cannot be undone.
                <label className="check">
                  <Input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
                  Keep counting that feedback in my progress anyway
                </label>
              </>
            ) : (
              "Delete this source and its text? This cannot be undone."
            )
          }
          confirmLabel="Delete source permanently"
          disabled={busy}
          onConfirm={() =>
            run(async () => {
              const out = await apiDelete<SourceDeleted>(
                `/sources/${source.id}?confirm=true${used > 0 && keep ? "&keep_feedback=true" : ""}`,
              );
              navigate("/knowledge", {
                state: {
                  status:
                    out.reports_marked > 0
                      ? `Source deleted. Feedback on ${out.reports_marked} answer${out.reports_marked === 1 ? "" : "s"} was marked and left out of your progress.`
                      : "Source deleted.",
                },
              });
            }, "Could not delete this source.")
          }
        />
      </div>
    </section>
  );
}
