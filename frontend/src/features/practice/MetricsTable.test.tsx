// "Your usual": the speaker's own earlier answers as the reference for delivery (spec 5.3).
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import type { Metric, MetricsView } from "../../types/practice";
import { MetricsTable } from "./MetricsTable";

const metric = (id: string, label: string, value: number | null, unit: string, reason: string | null = null): Metric => ({
  id, label, value, unit, formula: "how it is measured", reason,
});

function view(over: Partial<MetricsView> = {}): MetricsView {
  return {
    version: "1.0.0", low_evidence: [], speech_intervals: [], quality: { stt: { provider: "faster-whisper" } },
    usual: {}, usual_min_answers: 3,
    metrics: {
      gross_wpm: metric("gross_wpm", "Pace (gross)", 171.2, "words/min"),
      pitch_range: metric("pitch_range", "Pitch variation", 3.1, "semitones"),
      pause_ratio: metric("pause_ratio", "Pause ratio", null, "ratio", "no speech detected"),
      energy_range: metric("energy_range", "Loudness variation", 21.4, "dB"),
    },
    ...over,
  };
}

afterEach(cleanup);

describe("delivery measurements", () => {
  it("shows your usual under the value of each measure that has one, and nothing where there is none", () => {
    render(
      <MetricsTable
        data={view({
          usual: { gross_wpm: { median: 148, count: 5 }, pitch_range: { median: 4.6, count: 4 },
            pause_ratio: { median: 0.18, count: 5 } },
        })}
      />,
    );
    const table = within(screen.getByRole("table"));
    const value = (name: string) =>
      within(table.getByRole("row", { name: new RegExp(`^${name}`) })).getAllByRole("cell")[0].textContent;
    expect(value("Pace")).toBe("171.2 words/minYour usual: 148 words/min (from 5 earlier answers)");
    expect(value("Pitch variation")).toBe("3.1 semitonesYour usual: 4.6 semitones (from 4 earlier answers)");
    // Not measured in this answer: the value still says why, and the usual is still there to read.
    expect(value("Pause ratio")).toBe(
      "Not available (no speech detected)Your usual: 0.18 ratio (from 5 earlier answers)",
    );
    expect(value("Loudness variation")).toBe("21.4 dB"); // loudness depends on the microphone: no usual
    expect(screen.getByText(/It is a personal reference, not a target, and nothing here is compared with other people/)).toBeTruthy();
    expect(screen.queryByText(/sample speech/)).toBeNull();
  });

  it("says so when the usual comes from sample speech", () => {
    render(
      <MetricsTable
        data={view({ quality: { stt: { provider: "fixture" } }, usual: { gross_wpm: { median: 152.1, count: 3 } } })}
      />,
    );
    expect(screen.getByText(/here from sample speech only/)).toBeTruthy();
  });

  it("shows no usual until enough earlier answers exist", () => {
    render(<MetricsTable data={view()} />);
    expect(screen.queryByText(/Your usual:/)).toBeNull();
    expect(screen.getByText(/Your usual values appear here once 3 earlier spoken answers have been measured/)).toBeTruthy();
  });
});
