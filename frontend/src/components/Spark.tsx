import { useEffect, useRef, useState } from "react";

interface Props {
  values: (number | null)[];
  labels: string[]; // one per value, shown in the tooltip
  format: (v: number) => string;
  width?: number;
  height?: number;
  zero?: boolean; // draw the zero line (and shade below it)
  marks?: number[]; // indices to mark with a dot (e.g. publishes)
  ariaLabel: string;
  fill?: boolean; // take the width of the container
}

/** Single-series trend line: 2px line, recessive zero line, crosshair + tooltip on hover. */
export function Spark({ values, labels, format, width: fixed = 220, height = 48, zero = false, marks = [], ariaLabel, fill = false }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState<number | null>(null);
  useEffect(() => {
    if (!fill || !box.current) return;
    const el = box.current;
    const ro = new ResizeObserver(() => setMeasured(el.clientWidth));
    ro.observe(el);
    setMeasured(el.clientWidth);
    return () => ro.disconnect();
  }, [fill]);
  const width = fill ? measured ?? fixed : fixed;
  const pts = values.map((v, i) => ({ v, i })).filter((p) => p.v !== null) as { v: number; i: number }[];
  if (pts.length === 0) return <div ref={box} className="note">no data yet</div>;
  const pad = 4;
  let lo = Math.min(...pts.map((p) => p.v));
  let hi = Math.max(...pts.map((p) => p.v));
  if (zero) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 0);
  }
  if (hi === lo) {
    hi += 1;
    lo -= zero ? 0 : 1;
  }
  const n = Math.max(values.length - 1, 1);
  const x = (i: number) => pad + (i / n) * (width - 2 * pad);
  const y = (v: number) => pad + (1 - (v - lo) / (hi - lo)) * (height - 2 * pad);
  const d = pts.map((p, k) => `${k ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  const h = hover !== null ? pts.reduce((a, p) => (Math.abs(p.i - hover) < Math.abs(a.i - hover) ? p : a), pts[0]) : null;
  return (
    <div ref={box} className="spark" style={{ width: fill ? "100%" : width, display: fill ? "block" : undefined }}>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={ariaLabel}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          setHover(Math.round(((e.clientX - r.left - pad) / (width - 2 * pad)) * n));
        }}
        onMouseLeave={() => setHover(null)}
      >
        {zero && lo < 0 && <rect x={0} y={y(0)} width={width} height={height - y(0)} className="spark-neg" />}
        {zero && <line x1={0} x2={width} y1={y(0)} y2={y(0)} className="spark-zero" />}
        <path d={d} className="spark-line" />
        {marks.filter((i) => values[i] != null).map((i) => (
          <circle key={i} cx={x(i)} cy={y(values[i]!)} r={3} className="spark-mark" />
        ))}
        {h && (
          <>
            <line x1={x(h.i)} x2={x(h.i)} y1={0} y2={height} className="spark-cross" />
            <circle cx={x(h.i)} cy={y(h.v)} r={4} className="spark-dot" />
          </>
        )}
        <rect x={0} y={0} width={width} height={height} fill="transparent" />
      </svg>
      {h && (
        <div className="spark-tip" style={{ left: Math.min(Math.max(x(h.i) - 60, 0), width - 120) }}>
          <b>{format(h.v)}</b>
          <span>{labels[h.i]}</span>
        </div>
      )}
    </div>
  );
}
