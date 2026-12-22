import { GUTTER } from "@/lib/gutter";

const POINTS = [
  ["Real lease records, not ads", "Figures come from rental bond records, not from advertised prices."],
  ["Maths in code, not AI", "Medians, ranges and gaps are worked out by code. The AI model never works out a number."],
  ["Nothing final until you approve", "Every report is a draft until you say otherwise."],
] as const;

export function WhyTrust() {
  return (
    <section aria-labelledby="trust" className={`py-band ${GUTTER}`}>
      <div className="mx-auto max-w-stage">
        <h2 id="trust" className="text-display">
          Why trust it
        </h2>
        <ul className="mt-xl grid gap-xl md:grid-cols-3">
          {POINTS.map(([title, text]) => (
            <li key={title}>
              <h3 className="text-step">{title}</h3>
              <p className="mt-xxs text-ink-muted">{text}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
