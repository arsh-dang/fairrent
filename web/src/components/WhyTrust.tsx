// The one dark surface: it breaks the run of pale sections (DESIGN.md trust band).
import { GUTTER } from "@/lib/gutter";

const POINTS = [
  [
    "Real lease records, not ads",
    "Figures come from rental bond records, not from advertised prices.",
    "M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7",
  ],
  [
    "Maths in code, not AI",
    "Medians, ranges and gaps are worked out by code. The AI model never works out a number.",
    "M9 7l-5 5 5 5M15 7l5 5-5 5",
  ],
  [
    "Nothing final until you approve",
    "Every report is a draft until you say otherwise.",
    "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5",
  ],
] as const;

export function WhyTrust() {
  return (
    <section aria-labelledby="trust" className={`bg-ink py-band text-on-ink ${GUTTER}`}>
      <div className="mx-auto max-w-stage">
        <h2 id="trust" className="text-display">
          Why trust it
        </h2>
        <ul className="mt-xl grid gap-xl md:grid-cols-3">
          {POINTS.map(([title, text, icon]) => (
            <li key={title}>
              <span className="flex size-xxl items-center justify-center rounded-card bg-ink-raised">
                <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24">
                  <path d={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
              <h3 className="mt-md text-step">{title}</h3>
              <p className="mt-xxs text-on-ink-muted">{text}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
