import { useEffect, useId, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError, apiGet, apiPost, apiUpload } from "../../api/client";
import type { SearchResults, SourceView } from "../../types/practice";
import { CATEGORIES, CATEGORY_HELP, categoryLabel, partLabel, statusLabel, typeLabel, when } from "./labels";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";

type Category = "user_notes" | "authoritative";

/**
 * Import, review, approve and search your own sources (spec 3 and 9). Only extracted text
 * is kept. Nothing is searchable or sent to a model until you approve it.
 */
export function KnowledgePage() {
  const navigate = useNavigate();
  const location = useLocation();
  const ids = useId();
  const [sources, setSources] = useState<SourceView[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = (location.state as { status?: string } | null)?.status ?? null;

  const [how, setHow] = useState<"file" | "text">("file");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [markdown, setMarkdown] = useState(false);
  const [category, setCategory] = useState<Category>("user_notes");
  const [author, setAuthor] = useState("");
  const [published, setPublished] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [searching, setSearching] = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [reindexed, setReindexed] = useState<number | null>(null);

  useEffect(() => {
    apiGet<SourceView[]>("/sources")
      .then(setSources)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load your sources."));
  }, []);

  async function add() {
    setBusy(true);
    setImportError(null);
    try {
      let created: SourceView;
      if (how === "file") {
        if (!file) return;
        const p = new URLSearchParams({ filename: file.name, category });
        if (title.trim()) p.set("title", title.trim());
        if (author.trim()) p.set("author", author.trim());
        if (published) p.set("published", published);
        if (url.trim()) p.set("url", url.trim());
        created = await apiUpload<SourceView>(`/sources/upload?${p.toString()}`, file);
      } else {
        created = await apiPost<SourceView>("/sources/text", {
          title: title.trim(),
          text,
          markdown,
          category,
          author: author.trim(),
          published,
          url: url.trim() || null,
        });
      }
      navigate(`/knowledge/${created.id}`, { state: { status: "Imported. Review the text below, then approve it." } });
    } catch (e) {
      setImportError(e instanceof ApiError ? e.body.message : "Could not import this source.");
    } finally {
      setBusy(false);
    }
  }

  async function search() {
    if (!query.trim()) return;
    setSearching(true);
    setError(null);
    try {
      setResults(await apiGet<SearchResults>(`/sources/search?q=${encodeURIComponent(query.trim())}`));
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not search your sources.");
    } finally {
      setSearching(false);
    }
  }

  async function reindex() {
    setReindexing(true);
    setReindexed(null);
    setError(null);
    try {
      setReindexed((await apiPost<{ indexed_chunks: number }>("/sources/reindex")).indexed_chunks);
      setResults(null); // results from the old index may no longer hold
    } catch (e) {
      setError(e instanceof ApiError ? e.body.message : "Could not rebuild the search index.");
    } finally {
      setReindexing(false);
    }
  }

  const approved = sources?.filter((s) => s.approved).length ?? 0;
  const ready = how === "file" ? file !== null : title.trim().length > 0 && text.trim().length > 0;
  return (
    <section aria-labelledby="page-title">
      <h1 id="page-title">Knowledge base</h1>
      <p className="muted">
        Add your own notes and reference documents. The app keeps only the text it reads from them, on this computer;
        the file itself is not stored. Nothing is used until you approve it. Once approved, a source can be searched,
        and short excerpts of it may be sent to the model that judges your technical answers, so that it can check what
        you said against them.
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

      <h2>Your sources</h2>
      {sources === null ? (
        !error && <p>Loading…</p>
      ) : sources.length === 0 ? (
        <p className="muted">You have not added any sources yet.</p>
      ) : (
        <ul className="cards">
          {sources.map((s) => (
            <li key={s.id}>
              <Link to={`/knowledge/${s.id}`}>{s.title}</Link> <span className="tag">{statusLabel(s)}</span>
              <p className="muted">
                {typeLabel(s.source_type)} · {categoryLabel(s.category)} · added {when(s.imported_at)}
                {s.parse_status === "parsed"
                  ? ` · ${s.char_count.toLocaleString()} characters in ${s.chunk_count} part${s.chunk_count === 1 ? "" : "s"}`
                  : ""}
                {s.cited_by_reports > 0
                  ? ` · used in feedback on ${s.cited_by_reports} answer${s.cited_by_reports === 1 ? "" : "s"}`
                  : ""}
              </p>
              {s.preview && <p className="clamp">{s.preview}</p>}
            </li>
          ))}
        </ul>
      )}

      <h2>Search approved sources</h2>
      {sources !== null && approved === 0 ? (
        <p className="muted">Nothing is approved yet, so there is nothing to search.</p>
      ) : (
        <>
          <form
            className="row"
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              void search();
            }}
          >
            <label className="sr-only" htmlFor={`${ids}-q`}>
              Search approved sources
            </label>
            <Input
              id={`${ids}-q`}
              type="search"
              maxLength={200}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Button type="submit" disabled={searching || !query.trim()}>
              {searching ? "Searching…" : "Search"}
            </Button>
          </form>
          <div aria-live="polite">
            {results &&
              (results.hits.length === 0 ? (
                <p className="muted">No approved source mentions “{results.query}”.</p>
              ) : (
                <>
                  <p className="muted">
                    {results.hits.length} excerpt{results.hits.length === 1 ? "" : "s"} for “{results.query}”, best
                    match first.
                  </p>
                  <ul className="cards">
                    {results.hits.map((h) => (
                      <li key={h.id}>
                        <Link to={`/knowledge/${h.source_id}?part=${h.ordinal}`}>
                          {h.source_title}: {partLabel(h.ordinal, h.where)}
                        </Link>{" "}
                        <span className="tag">{categoryLabel(h.category)}</span>
                        <p className="pre">{h.text}</p>
                      </li>
                    ))}
                  </ul>
                </>
              ))}
          </div>
          <details>
            <summary>If a search misses something</summary>
            <p className="muted">
              Search reads an index built from your approved sources. If it misses text you can see in an approved
              source, build the index again. This changes no source and sends nothing anywhere.
            </p>
            <div className="row">
              <Button type="button" disabled={reindexing} onClick={() => void reindex()}>
                {reindexing ? "Rebuilding…" : "Rebuild the search index"}
              </Button>
            </div>
            <p role="status">
              {reindexed !== null
                ? `The search index was rebuilt: ${reindexed} part${reindexed === 1 ? "" : "s"} from ${approved} approved source${approved === 1 ? "" : "s"}.`
                : ""}
            </p>
          </details>
        </>
      )}

      <h2>Add a source</h2>
      <form
        className="stack wide"
        onSubmit={(e) => {
          e.preventDefault();
          void add();
        }}
      >
        <fieldset className="modes">
          <legend>How do you want to add it?</legend>
          <label>
            <Input type="radio" name={`${ids}-how`} checked={how === "file"} onChange={() => setHow("file")} />
            Choose a file
          </label>
          <label>
            <Input type="radio" name={`${ids}-how`} checked={how === "text"} onChange={() => setHow("text")} />
            Paste text
          </label>
        </fieldset>
        {how === "file" ? (
          <>
            <label>
              File
              <Input
                type="file"
                accept=".txt,.md,.markdown,.pdf,.docx"
                aria-describedby={`${ids}-file-help`}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <p className="muted" id={`${ids}-file-help`}>
              PDF, Word (.docx), text or Markdown, up to 10 MB. Scanned pages have no text to read, and the app does
              not do text recognition.
            </p>
          </>
        ) : (
          <>
            <label>
              Text
              <Textarea rows={10} maxLength={1500000} value={text} onChange={(e) => setText(e.target.value)} />
            </label>
            <label className="check">
              <Input type="checkbox" checked={markdown} onChange={(e) => setMarkdown(e.target.checked)} />
              This is Markdown (use its headings to label the parts)
            </label>
          </>
        )}
        <label>
          {how === "file" ? "Title (optional, defaults to the file name)" : "Title"}
          <Input type="text" maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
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
        <details>
          <summary>Author, date and link (optional)</summary>
          <div className="stack wide">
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
                aria-describedby={`${ids}-url-help`}
                onChange={(e) => setUrl(e.target.value)}
              />
            </label>
            <p className="muted" id={`${ids}-url-help`}>
              The link is kept as a label so you can find the original. The app never opens it.
            </p>
          </div>
        </details>
        {importError && (
          <p role="alert" className="error">
            {importError}
          </p>
        )}
        <div className="row">
          <Button type="submit" className="primary" disabled={busy || !ready}>
            {busy ? "Importing…" : "Import for review"}
          </Button>
        </div>
      </form>
    </section>
  );
}
