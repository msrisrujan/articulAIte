import { useEffect, useRef, useState } from "react";
import type { Segment } from "../../types/practice";
import { timecode } from "./format";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

interface Props {
  segments: Segment[];
  origin: string;
  revision: number;
  canPlay: boolean;
  canEdit: boolean;
  highlight: string | null;
  onSeek: (ms: number) => void;
  onSave: (edits: { id: string; text: string }[]) => Promise<void>;
}

export function TranscriptPanel({ segments, origin, revision, canPlay, canEdit, highlight, onSeek, onSave }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const refs = useRef(new Map<string, HTMLLIElement>());

  useEffect(() => {
    if (highlight) refs.current.get(highlight)?.scrollIntoView?.({ block: "center", behavior: "smooth" });
  }, [highlight]);

  function begin() {
    setDraft(Object.fromEntries(segments.map((s) => [s.id, s.text])));
    setEditing(true);
  }

  async function save() {
    const edits = segments.filter((s) => draft[s.id] !== undefined && draft[s.id].trim() !== s.text);
    setSaving(true);
    try {
      if (edits.length > 0) await onSave(edits.map((s) => ({ id: s.id, text: draft[s.id] })));
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  const label =
    origin === "asr" ? "as recognized" : origin === "user_edit" ? `corrected by you (revision ${revision})` : "typed";

  return (
    <section aria-label="Transcript">
      <h3>
        Transcript <span className="muted">({label})</span>
      </h3>
      <ol className="transcript">
        {segments.map((s) => (
          <li
            key={s.id}
            ref={(el) => {
              if (el) refs.current.set(s.id, el);
              else refs.current.delete(s.id);
            }}
            className={highlight === s.id ? "highlight" : undefined}
          >
            {canPlay && s.start_ms !== null && (
              <Button
                type="button"
                className="link time"
                onClick={() => onSeek(s.start_ms as number)}
                aria-label={`Play from ${timecode(s.start_ms)}`}
              >
                {timecode(s.start_ms)}
              </Button>
            )}
            {editing ? (
              <Textarea
                aria-label={`Segment at ${timecode(s.start_ms) || s.id}`}
                rows={2}
                value={draft[s.id] ?? ""}
                onChange={(e) => setDraft((d) => ({ ...d, [s.id]: e.target.value }))}
              />
            ) : (
              <span>
                {s.text}
                {s.edited && <span className="muted"> (corrected)</span>}
              </span>
            )}
          </li>
        ))}
      </ol>
      {canEdit && !editing && (
        <Button type="button" onClick={begin}>
          Correct transcript
        </Button>
      )}
      {editing && (
        <div className="row">
          <Button type="button" className="primary" disabled={saving} onClick={() => void save()}>
            Save correction
          </Button>
          <Button type="button" disabled={saving} onClick={() => setEditing(false)}>
            Cancel
          </Button>
          <span className="muted">Corrections never change the recording or the delivery measurements.</span>
        </div>
      )}
    </section>
  );
}
