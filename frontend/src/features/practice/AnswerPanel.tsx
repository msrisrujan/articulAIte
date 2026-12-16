import { useEffect, useId, useMemo, useRef, useState } from "react";
import { clock, useRecorder, type AutoStop } from "./useRecorder";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

type Mode = "record" | "upload" | "text";

interface Props {
  disabled: boolean;
  /** True while the question is being read aloud: the microphone waits for it to finish. */
  speaking?: boolean;
  /** Expected answer length in seconds (a guide, never enforced). */
  targetSeconds?: number | null;
  onAudio: (blob: Blob) => Promise<void>;
  onText: (text: string) => Promise<void>;
  /** Hands-free: recordings end on a pause and are submitted without a button. */
  handsFree?: AutoStop | null;
  /** Hands-free: the question has been read, so listening may start by itself (once). */
  listen?: boolean;
}

function typingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

export function AnswerPanel({
  disabled,
  speaking = false,
  targetSeconds = null,
  onAudio,
  onText,
  handsFree = null,
  listen = false,
}: Props) {
  const [mode, setMode] = useState<Mode>("record");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const rec = useRecorder();
  const groupId = useId();
  const preview = useMemo(() => (rec.blob ? URL.createObjectURL(rec.blob) : null), [rec.blob]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  async function send(action: () => Promise<void>) {
    setSending(true);
    try {
      await action();
    } finally {
      setSending(false);
    }
  }
  const locked = disabled || sending;
  const canStart = !locked && !speaking && rec.state !== "recording" && rec.state !== "requesting";
  const begin = () => void rec.start(handsFree ?? undefined);

  // Hands-free: start listening once the question has been read, and send the answer
  // as soon as it ends. Cancelling, or hearing nothing, leaves the buttons to the speaker.
  const autoStarted = useRef(false);
  const submitted = useRef<Blob | null>(null);
  useEffect(() => {
    if (!handsFree || !listen || mode !== "record" || autoStarted.current) return;
    if (rec.state !== "idle" || !canStart) return;
    autoStarted.current = true;
    void rec.start(handsFree);
  }, [handsFree, listen, mode, rec, canStart]);
  useEffect(() => {
    if (!handsFree || mode !== "record" || rec.state !== "stopped" || !rec.blob) return;
    if (submitted.current === rec.blob || locked) return;
    submitted.current = rec.blob;
    const blob = rec.blob;
    void send(() => onAudio(blob).then(rec.reset));
  }, [handsFree, mode, rec, locked, onAudio]);

  // Keyboard shortcut: R starts and stops recording (not while typing in a field).
  useEffect(() => {
    if (mode !== "record") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "r" || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      if (typingTarget(e.target)) return;
      if (rec.state === "recording") {
        e.preventDefault();
        rec.stop();
      } else if (canStart) {
        e.preventDefault();
        begin();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const target = targetSeconds ? ` of about ${clock(targetSeconds)}` : "";
  const over = targetSeconds !== null && rec.seconds > targetSeconds;

  return (
    <div className="card">
      <fieldset className="modes">
        <legend>How do you want to answer?</legend>
        {(
          [
            ["record", "Record"],
            ["upload", "Upload audio"],
            ["text", "Type"],
          ] as const
        ).map(([value, label]) => (
          <label key={value}>
            <Input
              type="radio"
              name={groupId}
              value={value}
              checked={mode === value}
              disabled={rec.state === "recording"}
              onChange={() => setMode(value)}
            />
            {label}
          </label>
        ))}
      </fieldset>

      {mode === "record" && (
        <div className="stack">
          <p aria-live="polite" className="rec-status">
            {rec.state === "recording" && !rec.autoStopping && (
              <>
                <span className="rec-dot" aria-hidden="true" /> Recording {clock(rec.seconds)}
                {target}
                {over ? " · past the target length, wrap up when you are ready" : ""}
              </>
            )}
            {rec.state === "recording" && rec.autoStopping && (
              <>
                <span className="rec-dot" aria-hidden="true" />{" "}
                {rec.heard ? "Listening." : "Listening. Start whenever you are ready."}{" "}
                <span aria-hidden="true">
                  {clock(rec.seconds)}
                  {target}
                  {rec.heard && handsFree && rec.quietMs >= 1000
                    ? ` · pause noticed, finishing in ${Math.max(1, Math.ceil((handsFree.pauseMs - rec.quietMs) / 1000))} s`
                    : ""}
                  {over ? " · past the target length, wrap up when you are ready" : ""}
                </span>
              </>
            )}
            {rec.state === "idle" && rec.endReason === "no_speech" &&
              "Nothing was heard, so nothing was saved. Listen again when you are ready, or type your answer."}
            {rec.state === "requesting" && "Waiting for microphone permission…"}
            {rec.state === "stopped" &&
              (handsFree
                ? `Recorded ${clock(rec.seconds)}. Sending your answer…`
                : `Recorded ${clock(rec.seconds)}. Listen back, then submit or record again.`)}
            {rec.state === "idle" &&
              rec.endReason !== "no_speech" &&
              (speaking
                ? "The question is being read aloud. Recording is available when it finishes."
                : "Ready. The microphone is used only after you start recording, and the recording stays on this computer.")}
          </p>
          {rec.error && (
            <p role="alert" className="error">
              {rec.error}
            </p>
          )}
          {preview && rec.state === "stopped" && !handsFree && <audio controls src={preview} aria-label="Your recording" />}
          <div className="row">
            {rec.state !== "recording" && (
              <Button type="button" aria-keyshortcuts="r" onClick={begin} disabled={!canStart}>
                {rec.state === "stopped"
                  ? "Record again"
                  : handsFree
                    ? rec.endReason === "no_speech"
                      ? "Listen again"
                      : "Start listening"
                    : "Start recording"}{" "}
                <kbd>R</kbd>
              </Button>
            )}
            {rec.state === "recording" && (
              <>
                <Button type="button" className="primary" aria-keyshortcuts="r" onClick={rec.stop}>
                  {handsFree ? "I'm done" : "Stop"} <kbd>R</kbd>
                </Button>
                <Button type="button" onClick={rec.cancel}>
                  Cancel recording
                </Button>
              </>
            )}
            {rec.state === "stopped" && rec.blob && !handsFree && (
              <Button
                type="button"
                className="primary"
                disabled={locked}
                onClick={() => void send(() => onAudio(rec.blob as Blob).then(rec.reset))}
              >
                Submit answer
              </Button>
            )}
          </div>
        </div>
      )}

      {mode === "upload" && (
        <div className="stack">
          <label>
            Audio or video file (up to 20 minutes, 100 MB)
            <Input type="file" accept="audio/*,video/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <div>
            <Button
              type="button"
              className="primary"
              disabled={locked || !file}
              onClick={() => file && void send(() => onAudio(file).then(() => setFile(null)))}
            >
              Submit file
            </Button>
          </div>
        </div>
      )}

      {mode === "text" && (
        <div className="stack">
          <label>
            Your answer
            <Textarea rows={8} value={text} maxLength={20000} onChange={(e) => setText(e.target.value)} />
          </label>
          <p className="muted">Typed answers are not assessed for delivery.</p>
          <div>
            <Button
              type="button"
              className="primary"
              disabled={locked || text.trim().length === 0}
              onClick={() => void send(() => onText(text).then(() => setText("")))}
            >
              Submit answer
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
