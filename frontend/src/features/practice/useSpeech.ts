import { useCallback, useEffect, useRef, useState } from "react";

export interface SpeechOptions {
  voice?: string;
  rate?: number;
  /** The same words as natural-voice audio made on this computer (ADR 0010). When it
   * cannot play, the browser's own voice reads `text` instead. */
  audioUrl?: string;
}

// One audio element for the whole app. Safari only lets a page play sound from an
// element that once played during a click or key press, so the first gesture on the
// page plays a moment of silence through it; later questions can then play by themselves.
let shared: HTMLAudioElement | null = null;
function player(): HTMLAudioElement | null {
  if (typeof window === "undefined" || typeof Audio === "undefined") return null;
  if (!shared) {
    shared = new Audio();
    shared.preload = "auto";
    const unlock = () => {
      window.removeEventListener("pointerdown", unlock, true);
      window.removeEventListener("keydown", unlock, true);
      const audio = shared;
      if (!audio || audio.src) return;
      audio.src = URL.createObjectURL(silence());
      audio.play()?.catch(() => undefined);
    };
    window.addEventListener("pointerdown", unlock, true);
    window.addEventListener("keydown", unlock, true);
  }
  return shared;
}

function silence(): Blob {
  const rate = 8000;
  const frames = rate / 20; // 50 ms
  const view = new DataView(new ArrayBuffer(44 + frames * 2));
  const text = (at: number, value: string) => [...value].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + frames * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, frames * 2, true);
  return new Blob([view.buffer], { type: "audio/wav" });
}

/**
 * Reads question text aloud: with the natural voice made on this computer when one is
 * set up (`audioUrl`), otherwise with the browser's own voices (on a Mac these are the
 * system voices). `speaking` is true only while audio is actually playing, so the
 * microphone can be held back until the question has finished.
 */
export function useSpeech() {
  const synthesis = typeof window !== "undefined" && "speechSynthesis" in window;
  const supported = synthesis || (typeof window !== "undefined" && typeof Audio !== "undefined");
  const [speaking, setSpeaking] = useState(false);
  const watch = useRef<number | null>(null);
  const finished = useRef<(() => void) | null>(null);
  const current = useRef(0); // which utterance is the live one; older ones' events are ignored

  const clearWatch = useCallback(() => {
    if (watch.current !== null) window.clearInterval(watch.current);
    watch.current = null;
  }, []);

  const settle = useCallback(() => {
    const resolve = finished.current;
    finished.current = null;
    resolve?.();
  }, []);

  const silenceAudio = useCallback(() => {
    const audio = shared;
    if (audio && !audio.paused) audio.pause();
  }, []);

  const stop = useCallback(() => {
    current.current += 1;
    clearWatch();
    if (synthesis) window.speechSynthesis.cancel();
    silenceAudio();
    setSpeaking(false);
    settle();
  }, [clearWatch, settle, silenceAudio, synthesis]);

  const speakWithBrowser = useCallback(
    (text: string, options: SpeechOptions, id: number) => {
      if (!synthesis) {
        if (current.current === id) {
          setSpeaking(false);
          settle();
        }
        return;
      }
      const synth = window.speechSynthesis;
      const utterance = new SpeechSynthesisUtterance(text);
      const voice = options.voice ? synth.getVoices().find((v) => v.name === options.voice) : undefined;
      if (voice) utterance.voice = voice;
      if (options.rate) utterance.rate = options.rate;
      let started = false;
      const end = () => {
        if (current.current !== id) return; // a later question replaced this one
        clearWatch();
        setSpeaking(false);
        settle();
      };
      utterance.onstart = () => {
        if (current.current !== id) return;
        started = true;
        setSpeaking(true);
        // Some browsers never fire `end` (for example when no voice is installed), so
        // also watch the engine's own state and never leave the microphone blocked.
        const startedAt = Date.now();
        clearWatch();
        watch.current = window.setInterval(() => {
          const stuck = Date.now() - startedAt > 120_000;
          if (stuck || (!synth.speaking && !synth.pending)) end();
        }, 300);
      };
      utterance.onend = end;
      utterance.onerror = end;
      synth.speak(utterance);
      // A browser with no voice may never start; do not wait for it.
      window.setTimeout(() => {
        if (!started) end();
      }, 4000);
    },
    [clearWatch, settle, synthesis],
  );

  /** Read text aloud. The promise settles when reading ends, is stopped, or never starts. */
  const speak = useCallback(
    (text: string, options: SpeechOptions = {}): Promise<void> => {
      if (!supported || !text.trim()) return Promise.resolve();
      if (synthesis) window.speechSynthesis.cancel();
      silenceAudio();
      clearWatch();
      settle();
      const done = new Promise<void>((resolve) => {
        finished.current = resolve;
      });
      const id = ++current.current;
      const audio = options.audioUrl ? player() : null;
      if (!audio || !options.audioUrl) {
        speakWithBrowser(text, options, id);
        return done;
      }
      let fellBack = false;
      const fallBack = () => {
        if (current.current !== id || fellBack) return;
        fellBack = true;
        audio.onplaying = audio.onended = audio.onerror = null;
        setSpeaking(false);
        speakWithBrowser(text, options, id);
      };
      let playing = false;
      audio.onplaying = () => {
        if (current.current !== id) return;
        playing = true;
        setSpeaking(true);
      };
      audio.onended = () => {
        if (current.current !== id) return;
        audio.onplaying = audio.onended = audio.onerror = null;
        setSpeaking(false);
        settle();
      };
      audio.onerror = fallBack;
      audio.src = options.audioUrl;
      audio.play()?.catch(fallBack);
      // The first question can take a few seconds while the voice model loads; after
      // that, if nothing has started, read with the browser's voice instead.
      window.setTimeout(() => {
        if (!playing) fallBack();
      }, 15_000);
      return done;
    },
    [clearWatch, settle, silenceAudio, speakWithBrowser, supported, synthesis],
  );

  useEffect(() => stop, [stop]);

  return { supported, speaking, speak, stop };
}

/** Names of the voices this browser offers, for the Settings page. */
export function useVoices(): string[] {
  const [voices, setVoices] = useState<string[]>([]);
  useEffect(() => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    const synth = window.speechSynthesis;
    const load = () =>
      setVoices(
        synth
          .getVoices()
          .filter((v) => v.lang.toLowerCase().startsWith("en"))
          .map((v) => v.name),
      );
    load();
    synth.addEventListener?.("voiceschanged", load);
    return () => synth.removeEventListener?.("voiceschanged", load);
  }, []);
  return voices;
}
