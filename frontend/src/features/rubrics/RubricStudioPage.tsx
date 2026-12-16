import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiGet } from "../../api/client";
import type { RubricSummary } from "../../types/practice";
import { dateTime, modeList, originLabel, versionStatus } from "./labels";

/** Every rubric with its versions. Published versions are read-only; a draft is a copy. */
export function RubricStudioPage() {
  const [rubrics, setRubrics] = useState<RubricSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<RubricSummary[]>("/rubrics")
      .then(setRubrics)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.body.message : "Could not load the rubrics."));
  }, []);

  return (
    <section aria-labelledby="page-title" className="stack">
      <h1 id="page-title">Rubric studio</h1>
      <p>
        A rubric says what a good answer looks like and how much each part counts. A published version never changes, so
        every stored result keeps the exact rubric it was scored with. To change a rubric, make an editable copy, fix
        what the checks list, then publish it. New answers are scored with the newest published version.
      </p>
      <p>
        <Link to="/rubrics/calibration">Calibration</Link>: run sample answers with known expected scores through the
        judges to see how steady and how close they are.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {rubrics === null && !error && <p role="status">Loading rubrics…</p>}
      {rubrics?.map((r) => (
        <article key={r.id} className="card stack" aria-labelledby={`rubric-${r.id}`}>
          <h2 id={`rubric-${r.id}`}>{r.name}</h2>
          <p className="muted">
            Used for: {modeList(r.modes)}. In use: version {r.active_version}.
            {r.draft_version && (
              <>
                {" "}
                Open draft: <Link to={`/rubrics/${r.id}/${r.draft_version}`}>version {r.draft_version}</Link>.
              </>
            )}
          </p>
          <div className="table-scroll">
            <table>
              <caption className="sr-only">Versions of {r.name}</caption>
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Status</th>
                  <th scope="col">Made</th>
                  <th scope="col">Published</th>
                  <th scope="col">Results scored with it</th>
                  <th scope="col">Checks</th>
                </tr>
              </thead>
              <tbody>
                {r.versions.map((v) => (
                  <tr key={v.version}>
                    <th scope="row">
                      <Link to={`/rubrics/${r.id}/${v.version}`} aria-label={`${r.name} version ${v.version}`}>
                        {v.version}
                      </Link>
                    </th>
                    <td>{versionStatus(v)}</td>
                    <td>
                      {originLabel(v.origin)}
                      {v.parent_version && ` (copy of ${v.parent_version})`}
                    </td>
                    <td>{v.published_at ? dateTime(v.published_at) : "Not published"}</td>
                    <td>{v.runs}</td>
                    <td>{v.problem_count === 0 ? "All pass" : `${v.problem_count} to fix`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      ))}
    </section>
  );
}
