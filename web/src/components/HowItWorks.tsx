import { GUTTER } from "@/lib/gutter";

const STEPS = [
  ["Describe the home", "Enter the area, size, type and weekly rent.", "M4 11l8-7 8 7M6 10v10h12V10"],
  ["See how it compares", "FairRent compares it with rents recorded for similar homes.", "M5 20v-7M12 20V5M19 20v-10"],
  ["Review the report", "Nothing is final until you approve it.", "M5 13l4 4L19 7"],
] as const;

export function HowItWorks() {
  return (
    <section id="how" aria-labelledby="how-title" className={`bg-surface-soft py-band ${GUTTER}`}>
      <div className="mx-auto max-w-stage">
        <h2 id="how-title" className="text-display">
          How it works
        </h2>
        <ol aria-labelledby="how-title" className="mt-xl grid gap-xxl md:grid-cols-3">
          {STEPS.map(([title, text, icon], index) => (
            <li key={title} className="relative rounded-card bg-canvas p-lg">
              {/* the connector from the card before: across, or down when the cards are stacked */}
              {index > 0 && (
                <>
                  <svg aria-hidden="true" viewBox="0 0 48 16" width="48" height="16" className="absolute top-xxl -left-xxl hidden text-border-control md:block">
                    <path d="M0 8h46M40 3l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="1.5" />
                  </svg>
                  <svg aria-hidden="true" viewBox="0 0 16 48" width="16" height="48" className="absolute -top-xxl left-xxl text-border-control md:hidden">
                    <path d="M8 0v46M3 40l5 6 5-6" fill="none" stroke="currentColor" strokeWidth="1.5" />
                  </svg>
                </>
              )}
              <div className="flex items-center gap-md">
                <span aria-hidden="true" className="flex size-xxl items-center justify-center rounded-pill bg-primary text-step text-on-primary">
                  {index + 1}
                </span>
                <svg aria-hidden="true" viewBox="0 0 24 24" width="32" height="32" className="text-primary-active">
                  <path d={icon} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <h3 className="mt-md text-step">{title}</h3>
              <p className="mt-xxs text-ink-muted">{text}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
