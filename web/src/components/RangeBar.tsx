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

export function RangeBar({ range, verdict }: { range: Range; verdict: Verdict }) {
  return (
    <figure className="mt-lg">
      <figcaption className="text-caption text-ink-muted">{range.label}</figcaption>
      <svg aria-hidden="true" width="100%" height="32" className="mt-base overflow-visible">
        <rect y="12" width="100%" height="8" rx="4" className="fill-surface-soft" />
        <rect x={`${range.low_at}%`} y="10" width={`${range.high_at - range.low_at}%`} height="12" rx="6" strokeWidth="1" className="fill-hairline stroke-border-control" />
        <line x1={`${range.median_at}%`} x2={`${range.median_at}%`} y1="6" y2="26" strokeWidth="3" className="stroke-ink" />
        <circle cx={`${range.asking_at}%`} cy="16" r="9" strokeWidth="3" className={`stroke-canvas ${MARKER[verdict ?? "within"]}`} />
      </svg>
      <p className="mt-base text-caption">{range.text}</p>
    </figure>
  );
}
