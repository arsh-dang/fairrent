import { Icon, ICON_TILE } from "@/components/Icon";
import { WRAP } from "@/lib/gutter";

const STEPS = [
  ["Describe the home", "Area, bedrooms, type and the weekly rent you've been quoted.", "M3 11l9-7 9 7M5 10v10h14V10"],
  ["See how it compares", "Median, typical range and percentile from recent leases, plus cheaper suburbs nearby.", "M6 20V10M12 20V4M18 20v-6"],
  ["Review and approve", "Read the draft, ask for changes, then approve. Nothing is final before that.", "M5 12l5 5 9-10"],
] as const;

export function HowItWorks() {
  return (
    <section id="how" aria-labelledby="how-title" className={`${WRAP} py-section md:py-chapter`}>
      <h2 id="how-title" className="text-heading">
        How it works
      </h2>
      <p className="mt-sm max-w-sample text-intro text-ink-muted">
        Three steps. The figures come from data, and the advice only goes out once you&apos;ve read it.
      </p>
      <ol aria-labelledby="how-title" className="mt-xxl grid gap-lg md:grid-cols-3">
        {STEPS.map(([title, text, icon], index) => (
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
