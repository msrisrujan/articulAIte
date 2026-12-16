import { useCallback, useEffect, useRef, useState } from "react";

export type RecorderState = "idle" | "requesting" | "recording" | "stopped" | "error";

/** Hands-free listening: end the recording by itself once the speaker pauses. */
export interface AutoStop {
  pauseMs: number; // silence after speech that ends the answer
  noSpeechMs: number; // give up if nothing is heard for this long
}

/** Why the last recording ended. */
export type EndReason = "button" | "pause" | "no_speech" | "limit";

const FRAME_MS = 100;
const SPEECH_TO_COUNT_MS = 600; // this much voiced sound before a pause can end the answer
const CALIBRATE_MS = 400;

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm", "audio/ogg;codecs=opus"];
export const MAX_RECORDING_S = 20 * 60;

/** Microphone recording with MediaRecorder. Nothing leaves the browser until the user submits. */
export function useRecorder() {
  const [state, setState] = useState<RecorderState>("idle");
  const [seconds, setSeconds] = useState(0);
  const [blob, setBlob] = useState<Blob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [heard, setHeard] = useState(false); // speech detected in this recording
  const [quietMs, setQuietMs] = useState(0); // silence since the speaker last spoke
  const [endReason, setEndReason] = useState<EndReason | null>(null);
  const [autoStopping, setAutoStopping] = useState(false); // pause detection is running
  const recorder = useRef<MediaRecorder | null>(null);
  const listener = useRef<{ ctx: AudioContext; timer: number } | null>(null);
  const reason = useRef<EndReason>("button");
  const chunks = useRef<Blob[]>([]);
  const timer = useRef<number | null>(null);
  const discard = useRef(false);

  const cleanup = useCallback(() => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
    if (listener.current) {
      window.clearInterval(listener.current.timer);
      void listener.current.ctx.close().catch(() => undefined);
      listener.current = null;
    }
    setAutoStopping(false);
    recorder.current?.stream.getTracks().forEach((t) => t.stop());
    recorder.current = null;
  }, []);

  useEffect(() => cleanup, [cleanup]);

  const stop = useCallback(() => {
    if (recorder.current && recorder.current.state !== "inactive") recorder.current.stop();
  }, []);

  /** Watch the microphone level and end the recording on a pause after speech. */
  const listen = useCallback(
    (stream: MediaStream, auto: AutoStop) => {
      const Ctx =
        window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) return; // no level meter: the speaker ends the answer with the button
      const ctx = new Ctx();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const frame = new Float32Array(analyser.fftSize);
      const startedAt = Date.now();
      let floor = Infinity;
      let voiced = 0;
      let heardSpeech = false;
      let lastVoice = startedAt;
      const tick = () => {
        analyser.getFloatTimeDomainData(frame);
        let sum = 0;
        for (const v of frame) sum += v * v;
        const rms = Math.sqrt(sum / frame.length);
        const now = Date.now();
        if (now - startedAt < CALIBRATE_MS) {
          floor = Math.min(floor, rms);
          return;
        }
        // Louder than the room by a margin counts as speech.
        const threshold = Math.max(0.01, (Number.isFinite(floor) ? floor : 0) * 3);
        if (rms > threshold) {
          voiced += FRAME_MS;
          lastVoice = now;
          if (!heardSpeech && voiced >= SPEECH_TO_COUNT_MS) {
            heardSpeech = true;
            setHeard(true);
          }
        }
        setQuietMs(heardSpeech ? now - lastVoice : 0);
        if (heardSpeech && now - lastVoice >= auto.pauseMs) {
          reason.current = "pause";
          stop();
        } else if (!heardSpeech && now - startedAt >= auto.noSpeechMs) {
          reason.current = "no_speech";
          discard.current = true;
          stop();
        }
      };
      void ctx.resume().catch(() => undefined);
      listener.current = { ctx, timer: window.setInterval(tick, FRAME_MS) };
      setAutoStopping(true);
    },
    [stop],
  );

  const start = useCallback(async (auto?: AutoStop) => {
    setError(null);
    setBlob(null);
    setSeconds(0);
    setHeard(false);
    setQuietMs(0);
    setEndReason(null);
    reason.current = "button";
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("This browser cannot record audio. Upload a file or type your answer instead.");
      setState("error");
      return;
    }
    setState("requesting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const mimeType = MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m));
      const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      chunks.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.current.push(e.data);
      };
      rec.onstop = () => {
        setEndReason(reason.current);
        if (discard.current) {
          chunks.current = [];
          setSeconds(0);
          setState("idle");
        } else {
          setBlob(new Blob(chunks.current, { type: rec.mimeType || "audio/webm" }));
          setState("stopped");
        }
        cleanup();
      };
      discard.current = false;
      recorder.current = rec;
      rec.start(1000);
      setState("recording");
      const startedAt = Date.now();
      timer.current = window.setInterval(() => {
        const s = Math.floor((Date.now() - startedAt) / 1000);
        setSeconds(s);
        if (s >= MAX_RECORDING_S) {
          reason.current = "limit";
          stop();
        }
      }, 250);
      if (auto) listen(stream, auto);
    } catch {
      cleanup();
      setError("Microphone access was blocked. Allow it in the browser, or upload a file or type your answer.");
      setState("error");
    }
  }, [cleanup, stop, listen]);

  /** Stop and throw the recording away. */
  const cancel = useCallback(() => {
    reason.current = "button";
    discard.current = true;
    stop();
  }, [stop]);

  const reset = useCallback(() => {
    cleanup();
    setBlob(null);
    setSeconds(0);
    setError(null);
    setEndReason(null);
    setState("idle");
  }, [cleanup]);

  return { state, seconds, blob, error, heard, quietMs, endReason, autoStopping, start, stop, cancel, reset };
}

export function clock(totalSeconds: number): string {
  const m = Math.floor(totalSeconds / 60);
  const s = Math.floor(totalSeconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}
