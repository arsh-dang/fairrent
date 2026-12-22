const STEPS = [
  ["Describe the home", "Enter the area, size, type and weekly rent."],
  ["See how it compares", "FairRent compares it with rents recorded for similar homes."],
  ["Review the report", "Nothing is final until you approve it."],
] as const;

export function HowItWorks() {
  return (
    // the surface colour sets it apart; it reaches both edges by undoing the page's gutters
    <section
      aria-labelledby="how"
      className="-mx-md -mb-section mt-section bg-surface-soft px-md py-band md:-mx-xl md:px-xl lg:-mx-xxl lg:px-xxl"
    >
      <div className="mx-auto max-w-search">
        <h2 id="how" className="text-title">
          How it works
        </h2>
        <ol aria-labelledby="how" className="mt-lg grid gap-xl md:grid-cols-3">
          {STEPS.map(([title, text], index) => (
            <li key={title}>
              <span aria-hidden="true" className="text-label text-primary-active">
                {index + 1}
              </span>
              <h3 className="mt-xxs text-label">{title}</h3>
              <p className="mt-xxs text-ink-muted">{text}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
