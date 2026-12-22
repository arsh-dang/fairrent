const STEPS = [
  ["Describe the home", "Enter the area, size, type and weekly rent."],
  ["See how it compares", "FairRent compares it with rents recorded for similar homes."],
  ["Review the report", "Nothing is final until you approve it."],
] as const;

export function HowItWorks() {
  return (
    <section className="mt-section">
      <h2 id="how" className="text-title">
        How it works
      </h2>
      <ol aria-labelledby="how" className="mt-lg grid gap-lg md:grid-cols-3">
        {STEPS.map(([title, text], index) => (
          <li key={title} className="border-t border-hairline pt-md">
            <span aria-hidden="true" className="text-label text-ink-muted">
              {index + 1}
            </span>
            <h3 className="mt-xxs text-label">{title}</h3>
            <p className="mt-xxs text-ink-muted">{text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
