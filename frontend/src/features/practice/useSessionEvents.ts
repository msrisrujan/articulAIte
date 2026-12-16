import { useEffect, useRef, useState } from "react";

const TYPES = [
  "job.started",
  "job.failed",
  "transcript.ready",
  "metrics.ready",
  "question.ready",
  "evaluation.scored",
  "evaluation.ready",
  "report.ready",
  "session.updated",
];

/**
 * Live updates for one session over server-sent events. Events only say that
 * something changed; the caller re-reads state from the API. Returns whether the
 * stream is connected, so callers can poll less often (and keep polling when it is not).
 */
export function useSessionEvents(sessionId: string, after: number | null, onEvent: () => void): boolean {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onEvent);
  handler.current = onEvent;
  const ready = after !== null;
  const start = useRef(0);
  if (after !== null && start.current === 0) start.current = after;

  useEffect(() => {
    if (!sessionId || !ready || typeof EventSource === "undefined") return;
    const source = new EventSource(`/api/v1/sessions/${sessionId}/events?after=${start.current}`);
    let timer: number | undefined;
    const listener = () => {
      // Several events often arrive together (transcript + metrics); refresh once.
      if (timer !== undefined) window.clearTimeout(timer);
      timer = window.setTimeout(() => handler.current(), 120);
    };
    TYPES.forEach((t) => source.addEventListener(t, listener));
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false); // the browser reconnects with Last-Event-ID
    return () => {
      if (timer !== undefined) window.clearTimeout(timer);
      source.close();
      setConnected(false);
    };
  }, [sessionId, ready]);

  return connected;
}
