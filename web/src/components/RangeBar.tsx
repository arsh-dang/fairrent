// The range bar (DESIGN.md). Every position arrives worked out (AC-116). They go into SVG
// attributes, not styles, which the security policy would block.
import type { Verdict } from "@/components/Badge";
import type { Range } from "@/lib/run";

const MARKER: Record<NonNullable<Verdict>, string> = {
  below: "fill-below-ink",
  within: "fill-ink",
  above: "fill-above-ink",
  unusually_low: "fill-above-ink",
};

// `large` is the landing card's drawing: the figures sit on the bar, and the words are for
// screen readers, since the card says the same above it
export function RangeBar({ range, verdict, large }: { range: Range; verdict: Verdict; large?: boolean }) {
  const [top, height] = large ? [23, 14] : [10, 12];
  const middle = top + height / 2;
  const figure = (at: number, y: number, text: string, look = "fill-ink-muted text-caption") => (
    <text x={`${at}%`} y={y} textAnchor="middle" className={`${look} tabular-nums`}>
      {text}
    </text>
  );
  return (
    <figure className="mt-lg">
      <figcaption className={large ? "sr-only" : "text-caption text-ink-muted"}>{range.label}</figcaption>
      <svg aria-hidden="true" width="100%" height={large ? 58 : 32} className="mt-base overflow-visible">
        <rect y={middle - 4} width="100%" height="8" rx="4" className="fill-surface-soft" />
        <rect x={`${range.low_at}%`} y={top} width={`${range.high_at - range.low_at}%`} height={height} rx={height / 2} strokeWidth="1" className="fill-hairline stroke-border-control" />
        <line x1={`${range.median_at}%`} x2={`${range.median_at}%`} y1={top - 4} y2={top + height + 4} strokeWidth="3" className="stroke-ink" />
        <circle cx={`${range.asking_at}%`} cy={middle} r={large ? 10 : 9} strokeWidth="3" className={`stroke-canvas ${MARKER[verdict ?? "within"]}`} />
        {large && figure(range.median_at, 12, `median ${range.median}`)}
        {large && figure(range.asking_at, 12, range.asking, `${MARKER[verdict ?? "within"]} text-label`)}
        {large && figure(range.low_at, 56, range.low)}
        {large && figure(range.high_at, 56, range.high)}
      </svg>
      <p className={large ? "sr-only" : "mt-base text-caption"}>{range.text}</p>
    </figure>
  );
}
