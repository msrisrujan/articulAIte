import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { SeriesPoint } from "../../types/practice";

interface Props {
  /** What the line shows, for assistive technology (the visible title is the figure caption). */
  label: string;
  points: SeriesPoint[];
}

const HEIGHT = 220;
const MARGIN = { top: 12, right: 46, bottom: 30, left: 34 };
const TICKS = [0, 25, 50, 75, 100];
const MANY = 40; // beyond this, only the latest and the inspected answers get a dot

function day(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function pointText(p: SeriesPoint, index: number, total: number): string {
  const flags = [
    p.baseline ? "baseline check" : "",
    p.capped ? "score was capped" : "",
    p.judge_changed ? "the judge changed before this answer" : "",
  ].filter(Boolean);
  return `Answer ${index + 1} of ${total}, ${day(p.at)}: ${p.final.toFixed(0)} out of 100${flags.length ? ` (${flags.join(", ")})` : ""}`;
}

/**
 * One comparable series as a line: score (0 to 100, fixed axis) for each answer in order.
 * One series, so one colour and no legend. Hover, or focus and use the arrow keys, to read
 * an answer in the line above the plot (it never covers the data); every value is also in
 * the table next to the chart. A dashed vertical rule marks where the judge changed between
 * two answers (the caption next to the chart says what the rule means).
 */
export function TrendChart({ label, points }: Props) {
  const box = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(640);
  const [active, setActive] = useState<number | null>(null);
  const [spoken, setSpoken] = useState("");

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const w = Math.floor(entries[0].contentRect.width);
      if (w > 0) setWidth(Math.max(280, w));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const n = points.length;
  const plotW = width - MARGIN.left - MARGIN.right;
  const plotH = HEIGHT - MARGIN.top - MARGIN.bottom;
  const x = (i: number) => MARGIN.left + (n > 1 ? (i * plotW) / (n - 1) : plotW / 2);
  const y = (score: number) => MARGIN.top + plotH - (Math.max(0, Math.min(100, score)) / 100) * plotH;
  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.final).toFixed(1)}`).join(" ");
  const step = Math.max(1, Math.ceil(n / 8));
  const xTicks = points.map((_, i) => i).filter((i) => i === 0 || i === n - 1 || ((i + 1) % step === 0 && n - 1 - i >= step / 2));

  function nearest(e: PointerEvent<SVGRectElement>): number {
    const left = e.currentTarget.getBoundingClientRect().left;
    const ratio = plotW > 0 ? (e.clientX - left) / plotW : 0;
    return Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
  }

  function move(to: number) {
    const i = Math.max(0, Math.min(n - 1, to));
    setActive(i);
    setSpoken(pointText(points[i], i, n));
  }

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    const at = active ?? n - 1;
    if (e.key === "ArrowLeft") move(at - 1);
    else if (e.key === "ArrowRight") move(at + 1);
    else if (e.key === "Home") move(0);
    else if (e.key === "End") move(n - 1);
    else if (e.key === "Escape") setActive(null);
    else return;
    e.preventDefault();
  }

  if (n === 0) return null;
  const last = points[n - 1];
  const at = active ?? n - 1;
  const shown = points[at];
  return (
    <div
      ref={box}
      className="chart"
      tabIndex={0}
      role="group"
      aria-label={`${label}. ${n} answers, latest ${last.final.toFixed(0)} out of 100. Use the left and right arrow keys to read each answer. The table below has the same values.`}
      onKeyDown={onKey}
      onFocus={() => {
        if (active === null) move(n - 1);
      }}
      onBlur={() => setActive(null)}
    >
      <p className="chart-readout" aria-hidden="true">
        <strong>{shown.final.toFixed(0)}</strong> out of 100
        <span className="muted">
          {" "}
          · answer {at + 1} of {n}
          {active === null ? " (latest)" : ""} · {day(shown.at)}
          {shown.baseline ? " · baseline check" : ""}
          {shown.capped ? " · score was capped" : ""}
          {shown.judge_changed ? " · the judge changed before this answer" : ""}
        </span>
      </p>
      <svg width={width} height={HEIGHT} viewBox={`0 0 ${width} ${HEIGHT}`} aria-hidden="true" focusable="false">
        {TICKS.map((t) => (
          <g key={t}>
            <line
              x1={MARGIN.left}
              x2={width - MARGIN.right}
              y1={y(t)}
              y2={y(t)}
              className={t === 0 ? "chart-axis" : "chart-grid"}
            />
            <text x={MARGIN.left - 8} y={y(t) + 4} textAnchor="end" className="chart-tick">
              {t}
            </text>
          </g>
        ))}
        {xTicks.map((i) => (
          <text key={i} x={x(i)} y={HEIGHT - 10} textAnchor="middle" className="chart-tick">
            {i + 1}
          </text>
        ))}
        {points.map((p, i) =>
          p.judge_changed && i > 0 ? (
            <line
              key={`judge-${p.attempt_id}`}
              x1={(x(i - 1) + x(i)) / 2}
              x2={(x(i - 1) + x(i)) / 2}
              y1={MARGIN.top}
              y2={MARGIN.top + plotH}
              className="chart-change"
            />
          ) : null,
        )}
        {active !== null && (
          <line x1={x(active)} x2={x(active)} y1={MARGIN.top} y2={MARGIN.top + plotH} className="chart-crosshair" />
        )}
        <path d={path} className="chart-line" />
        {points.map((p, i) =>
          n <= MANY || i === n - 1 || i === active ? (
            <circle key={p.attempt_id} cx={x(i)} cy={y(p.final)} r={i === active ? 5 : 4} className="chart-dot" />
          ) : null,
        )}
        <text x={x(n - 1) + 9} y={y(last.final) + 4} className="chart-value">
          {last.final.toFixed(0)}
        </text>
        <rect
          x={MARGIN.left}
          y={MARGIN.top}
          width={Math.max(0, plotW)}
          height={plotH}
          fill="transparent"
          onPointerMove={(e) => setActive(nearest(e))}
          onPointerDown={(e) => setActive(nearest(e))}
          onPointerLeave={() => setActive(null)}
        />
      </svg>
      <p className="sr-only" role="status">
        {spoken}
      </p>
    </div>
  );
}
