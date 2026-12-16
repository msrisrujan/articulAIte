import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useSpeech } from "./useSpeech";

// jsdom has no audio playback or speech engine; these stand in for the browser's.
let plays: string[] = [];
let failPlay = false;
const spoken: string[] = [];

beforeEach(() => {
  plays = [];
  failPlay = false;
  spoken.length = 0;
  vi.spyOn(window.HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    plays.push(this.src);
    if (failPlay) return Promise.reject(new Error("blocked"));
    queueMicrotask(() => this.dispatchEvent(new Event("playing")));
    return Promise.resolve();
  });
  vi.spyOn(window.HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  class Utterance {
    onstart: (() => void) | null = null;
    onend: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(public text: string) {}
  }
  vi.stubGlobal("SpeechSynthesisUtterance", Utterance);
  vi.stubGlobal("speechSynthesis", {
    speaking: false,
    pending: false,
    cancel: () => undefined,
    getVoices: () => [],
    speak: (u: Utterance) => {
      spoken.push(u.text);
      queueMicrotask(() => {
        u.onstart?.();
        u.onend?.();
      });
    },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("useSpeech", () => {
  it("plays the natural voice clip and settles when it ends", async () => {
    const { result } = renderHook(() => useSpeech());
    let done = false;
    await act(async () => {
      void result.current
        .speak("Tell me about a hard call.", { audioUrl: "/api/v1/turns/t1/question-audio" })
        .then(() => (done = true));
    });
    expect(plays.at(-1)).toContain("/api/v1/turns/t1/question-audio");
    expect(result.current.speaking).toBe(true);
    expect(spoken).toEqual([]);
    const audio = vi.mocked(window.HTMLMediaElement.prototype.play).mock.contexts.at(-1) as HTMLMediaElement;
    await act(async () => {
      audio.dispatchEvent(new Event("ended"));
    });
    expect(done).toBe(true);
    expect(result.current.speaking).toBe(false);
  });

  it("falls back to the browser's voice when the clip cannot play", async () => {
    failPlay = true;
    const { result } = renderHook(() => useSpeech());
    await act(async () => {
      await result.current.speak("Tell me about a hard call.", { audioUrl: "/api/v1/turns/t1/question-audio" });
    });
    expect(spoken).toEqual(["Tell me about a hard call."]);
    expect(result.current.speaking).toBe(false);
  });

  it("uses the browser's voice when no clip is offered", async () => {
    const { result } = renderHook(() => useSpeech());
    await act(async () => {
      await result.current.speak("Hello.");
    });
    expect(spoken).toEqual(["Hello."]);
    expect(plays).toEqual([]);
  });
});
