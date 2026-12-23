"use client";

import { Icon, ICON_TILE } from "@/components/Icon";
import { usePublic } from "@/components/PublicMode";
import { WRAP } from "@/lib/gutter";

const STEPS = [
  ["Describe the home", "Area, bedrooms, type and the weekly rent you've been quoted.", "M3 11l9-7 9 7M5 10v10h14V10"],
  ["See how it compares", "Median, typical range and percentile from recent leases, plus cheaper suburbs nearby.", "M6 20V10M12 20V4M18 20v-6"],
  ["Review and approve", "Read the draft, ask for changes, then approve. Nothing is final before that.", "M5 12l5 5 9-10"],
] as const;

// public mode has no model and no change requests (AC-134)
const PUBLIC_REVIEW = [
  "Review and approve",
  "Read the draft, then approve or reject it. Nothing is final before that.",
  STEPS[2][2],
] as const;

export function HowItWorks() {
  const isPublic = usePublic();
  const steps = isPublic ? [STEPS[0], STEPS[1], PUBLIC_REVIEW] : STEPS;
  return (
    <section id="how" aria-labelledby="how-title" className={`${WRAP} py-section md:py-chapter`}>
      <h2 id="how-title" className="text-heading">
        How it works
      </h2>
      <p className="mt-sm max-w-sample text-intro text-ink-muted">
        Three steps. The figures come from data, and a report is only final once you&apos;ve read it.
      </p>
      <ol aria-labelledby="how-title" className="mt-xxl grid gap-lg md:grid-cols-3">
        {steps.map(([title, text, icon], index) => (
          <li key={title} className="rounded-feature border border-hairline p-snug">
            <span className={ICON_TILE}>
              <Icon d={icon} />
            </span>
            <p className="mt-lg text-label text-primary-active">Step {index + 1}</p>
            <h3 className="mt-xxs text-subtitle">{title}</h3>
            <p className="mt-xxs text-ink-muted">{text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
