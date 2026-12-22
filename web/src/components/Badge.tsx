// The verdict as an icon and words, never colour alone (DESIGN.md verdict badge).
import type { View } from "@/lib/run";

export type Verdict = View["verdict"];

const BADGES = {
  below: { label: "Below typical", path: "M8 3v10M4 9l4 4 4-4", surface: "bg-below-surface text-below-ink" },
  within: { label: "About typical", path: "M3 6h10M3 10h10", surface: "bg-surface-soft text-ink" },
  above: { label: "Above typical", path: "M8 13V3M4 7l4-4 4 4", surface: "bg-above-surface text-above-ink" },
  unusually_low: {
    label: "Unusually low",
    path: "M8 2l6.5 11.5h-13L8 2zM8 6.5v3M8 11.5v.5",
    surface: "bg-above-surface text-above-ink",
  },
  none: {
    label: "No verdict",
    path: "M5.5 6a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .8-1 1.7M8 12v1.5",
    surface: "bg-surface-soft text-ink",
  },
};

export function Badge({ verdict }: { verdict: Verdict }) {
  const badge = BADGES[verdict ?? "none"];
  return (
    <p className={`inline-flex items-center gap-base rounded-pill px-md py-base text-label ${badge.surface}`}>
      <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16">
        <path d={badge.path} fill="none" stroke="currentColor" strokeWidth="2" />
      </svg>
      {badge.label}
    </p>
  );
}
