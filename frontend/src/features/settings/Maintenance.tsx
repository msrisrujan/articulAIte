import { useCallback, useEffect, useState } from "react";
import { ApiError, apiDelete, apiGet, apiPost } from "../../api/client";
import { ConfirmButton } from "../../components/ConfirmButton";
import type { AuditPage, BackupList, CleanupResult, UsageSummary } from "../../types/practice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.body.message : fallback;
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function size(bytes: number | null): string {
  if (bytes === null) return "size unknown";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function usd(n: number | null): string {
  return n === null ? "unknown" : `$${n.toFixed(2)}`;
}

/** Backups: made on request, kept on this computer, restored from Terminal into a new folder. */
export function BackupSection() {
  const [list, setList] = useState<BackupList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recordings, setRecordings] = useState(false);

  const load = useCallback(() => {
    apiGet<BackupList>("/backups")
      .then(setList)
      .catch((e: unknown) => setError(message(e, "Could not list backups.")));
  }, []);
  useEffect(load, [load]);

  async function make() {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const next = await apiPost<BackupList>("/backups", { include_recordings: recordings });
      setList(next);
      setStatus(`Backup ${next.backups[0]?.name ?? ""} made.`);
    } catch (e) {
      setError(message(e, "Could not make a backup."));
    } finally {
      setBusy(false);
    }
  }

  async function remove(name: string) {
    setError(null);
    try {
      await apiDelete(`/backups/${encodeURIComponent(name)}?confirm=true`);
      setStatus(`Backup ${name} deleted.`);
      load();
    } catch (e) {
      setError(message(e, "Could not delete the backup."));
    }
  }

  return (
    <section aria-labelledby="backup-title" className="stack">
      <h2 id="backup-title">Backups</h2>
      <p className="muted">
        A backup is a copy of your practice data in a folder on this computer. Nothing is uploaded. Restoring never
        overwrites the data you are using: it builds a new data folder that you can open alongside or instead.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <p className="notice" role="status">
        {status ?? ""}
      </p>
      <div className="row">
        <label className="row">
          <Input type="checkbox" checked={recordings} onChange={(e) => setRecordings(e.target.checked)} />
          Include recordings (larger)
        </label>
        <Button type="button" disabled={busy} onClick={() => void make()}>
          {busy ? "Making a backup…" : "Make a backup now"}
        </Button>
      </div>
      {list && (
        <>
          <p className="muted">
            Backups are in <code>{list.folder}</code>
          </p>
          {list.backups.length === 0 ? (
            <p className="muted">No backups yet.</p>
          ) : (
            <ul className="stack">
              {list.backups.map((b) => (
                <li key={b.name}>
                  <strong>{when(b.created_at)}</strong> ({b.name}): {size(b.bytes)}, {b.files} file(s),{" "}
                  {b.recordings_included ? "with recordings" : "without recordings"}
                  {b.recordings_missing > 0 && `, ${b.recordings_missing} recording(s) were already missing`}
                  {!b.restorable && ". This backup is incomplete and cannot be restored"}.{" "}
                  <ConfirmButton
                    label={`Delete backup ${b.name}`}
                    confirmLabel="Delete backup"
                    question={<p>Delete the backup made {when(b.created_at)}? Your current data is not affected.</p>}
                    onConfirm={() => remove(b.name)}
                  />
                </li>
              ))}
            </ul>
          )}
          <h3>Restoring a backup</h3>
          <p>
            Quit the app first (Control+C in its Terminal window). Then in Terminal, in the app&rsquo;s folder, run:
          </p>
          <pre className="pre">
            <code>{list.restore_command}</code>
          </pre>
          <p>Then start the app on the restored folder with:</p>
          <pre className="pre">
            <code>{list.start_command}</code>
          </pre>
        </>
      )}
    </section>
  );
}

/** Model calls and cost estimates by day and by role, and the guard's caps. */
export function UsageSection() {
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<UsageSummary>("/usage?days=30")
      .then(setUsage)
      .catch((e: unknown) => setError(message(e, "Could not load usage.")));
  }, []);

  return (
    <section aria-labelledby="usage-title" className="stack">
      <h2 id="usage-title">Usage in the last 30 days</h2>
      <p className="muted">
        Estimates for each call, not a bill: the Claude Agent SDK&rsquo;s own estimate, or the prices you set for a
        model API. Your plan&rsquo;s or provider&rsquo;s own limits apply separately. A call with no estimate is shown as unknown.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {usage && (
        <>
          <p>
            {usage.total.calls} model call(s), estimated {usd(usage.total.reported_usd_estimate)}
            {usage.total.calls_without_cost > 0 && ` (${usage.total.calls_without_cost} without an estimate)`}.
            {usage.total.sample_calls > 0 && ` ${usage.total.sample_calls} sample call(s) in mock mode used no model.`}{" "}
            Caps: {usd(usage.session_cap_usd_estimate)} per session, {usd(usage.day_cap_usd_estimate)} per day.
          </p>
          {usage.by_role.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption>By role</caption>
                <thead>
                  <tr>
                    <th scope="col">Role</th>
                    <th scope="col">Model calls</th>
                    <th scope="col">Sample calls</th>
                    <th scope="col">Estimated cost</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.by_role.map((r) => (
                    <tr key={r.role}>
                      <th scope="row">{r.role.replaceAll("_", " ")}</th>
                      <td>{r.calls}</td>
                      <td>{r.sample_calls}</td>
                      <td>{usd(r.reported_usd_estimate)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {usage.by_day.length > 0 && (
            <div className="table-scroll">
              <table>
                <caption>By day (UTC)</caption>
                <thead>
                  <tr>
                    <th scope="col">Day</th>
                    <th scope="col">Model calls</th>
                    <th scope="col">Sample calls</th>
                    <th scope="col">Estimated cost</th>
                    <th scope="col">Counted by the cap</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.by_day.map((d) => (
                    <tr key={d.date}>
                      <th scope="row">{d.date}</th>
                      <td>{d.calls}</td>
                      <td>{d.sample_calls}</td>
                      <td>{usd(d.reported_usd_estimate)}</td>
                      <td>{usd(d.counted_usd_estimate)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Remove files the app left behind: recordings nothing refers to and the SDK's transcripts of its own calls. */
export function CleanupSection() {
  const [result, setResult] = useState<CleanupResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function clean() {
    setBusy(true);
    setError(null);
    try {
      setResult(await apiPost<CleanupResult>("/data/cleanup"));
    } catch (e) {
      setError(message(e, "Could not clean up."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="cleanup-title" className="stack">
      <h2 id="cleanup-title">Clean up leftover files</h2>
      <p className="muted">
        Deletes recording files that no session refers to any more, and the transcripts the Claude Agent SDK keeps of
        this app&rsquo;s own model calls in your Claude folder. Spoken questions saved by the natural voice are deleted too
        and made again when needed. Your sessions, recordings in use and backups are not
        touched. Claude Code&rsquo;s other sessions are never touched.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div>
        <Button type="button" disabled={busy} onClick={() => void clean()}>
          {busy ? "Cleaning up…" : "Clean up now"}
        </Button>
      </div>
      <p role="status">
        {result &&
          `Deleted ${result.orphan_files_deleted} leftover file(s) and ${
            result.sdk_transcripts_deleted === null
              ? "an unknown number of SDK transcripts (they could not be listed)"
              : `${result.sdk_transcripts_deleted} SDK transcript(s)`
          }${result.voice_clips_deleted ? `, and ${result.voice_clips_deleted} spoken question(s)` : ""}.`}
      </p>
    </section>
  );
}

const ACTIONS: Record<string, string> = {
  "rubric.draft_created": "Rubric draft made",
  "rubric.draft_saved": "Rubric draft saved",
  "rubric.draft_deleted": "Rubric draft deleted",
  "rubric.published": "Rubric version published",
  "answer.rescored": "Answer scored again",
  "recording.deleted": "Recording deleted",
  "settings.changed": "Settings changed",
  "session.updated": "Session changed",
  "dispute.opened": "Score disputed",
  "dispute.rescored": "Dispute scored again",
  "dispute.failed": "Dispute could not be scored",
  "calibration.started": "Calibration started",
  "calibration.finished": "Calibration finished",
  "backup.created": "Backup made",
  "backup.deleted": "Backup deleted",
  "data.cleaned": "Leftover files cleaned up",
  "data.purged": "All practice data deleted",
  "session.deleted": "Session deleted",
};

const PAGE = 20;

/** What was changed and when. Ids, versions, counts and statuses only, never what you said or wrote. */
export function ActivitySection() {
  const [page, setPage] = useState<AuditPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<AuditPage>(`/audit?limit=${PAGE}&offset=${offset}`)
      .then(setPage)
      .catch((e: unknown) => setError(message(e, "Could not load the activity log.")));
  }, [offset]);

  return (
    <section aria-labelledby="activity-title" className="stack">
      <h2 id="activity-title">Activity log</h2>
      <p className="muted">
        A record of changes such as publishing a rubric, disputes, backups and deletions. It holds ids, versions, counts
        and statuses, never what you said or wrote.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {page && page.items.length === 0 && <p className="muted">Nothing recorded yet.</p>}
      {page && page.items.length > 0 && (
        <>
          <div className="table-scroll">
            <table>
              <caption className="sr-only">Activity, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">What</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((e) => (
                  <tr key={e.id}>
                    <th scope="row">{when(e.at)}</th>
                    <td>{ACTIONS[e.action] ?? e.action}</td>
                    <td>
                      {[
                        `${e.subject_type} ${e.subject_id}`,
                        ...Object.entries(e.details)
                          .filter(([, v]) => v !== null && v !== undefined)
                          .map(([k, v]) => `${k.replaceAll("_", " ")}: ${String(v)}`),
                      ].join("; ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <Button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
              Newer
            </Button>
            <span className="muted">
              {offset + 1} to {offset + page.items.length} of {page.total}
            </span>
            <Button
              type="button"
              disabled={offset + page.items.length >= page.total}
              onClick={() => setOffset(offset + PAGE)}
            >
              Older
            </Button>
          </div>
        </>
      )}
    </section>
  );
}
