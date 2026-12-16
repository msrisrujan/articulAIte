import { useEffect, useId, useRef, useState } from "react";
import { Slider } from "@/components/ui/slider";

export const PAUSE_MIN_S = 2;
export const PAUSE_MAX_S = 15;
export const PAUSE_STEP_S = 0.5;
export const PAUSE_DEFAULT_S = 6;
const SAVE_AFTER_MS = 400; // save once the slider rests, not on every step of a drag

export function secondsText(s: number): string {
  return `${Number.isInteger(s) ? s : s.toFixed(1)} second${s === 1 ? "" : "s"}`;
}

interface Props {
  value: number;
  onSave: (seconds: number) => void | Promise<void>;
  label?: string;
  compact?: boolean; // the session bar: label and value on one line
  disabled?: boolean;
}

/** How long a silence must last before hands-free ends the answer. */
export function PauseSlider({ value, onSave, label = "End my answer after a pause of", compact, disabled }: Props) {
  const id = useId();
  const [draft, setDraft] = useState(value);
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef(onSave);
  latest.current = onSave;

  useEffect(() => setDraft(value), [value]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  function change(next: number) {
    setDraft(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (next !== value) void latest.current(next);
    }, SAVE_AFTER_MS);
  }

  return (
    <div className={compact ? "pause-slider compact" : "pause-slider"}>
      <div className="pause-slider-head">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id} className="pause-slider-value" aria-live="off">
          {secondsText(draft)}
        </output>
      </div>
      <Slider
        id={id}
        min={PAUSE_MIN_S}
        max={PAUSE_MAX_S}
        step={PAUSE_STEP_S}
        value={draft}
        disabled={disabled}
        aria-valuetext={secondsText(draft)}
        onChange={(e) => change(Number(e.target.value))}
      />
      {!compact && (
        <div className="pause-slider-scale muted" aria-hidden="true">
          <span>{PAUSE_MIN_S} s, quick turns</span>
          <span>{PAUSE_MAX_S} s, time to think</span>
        </div>
      )}
    </div>
  );
}
