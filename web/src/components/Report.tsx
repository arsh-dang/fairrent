// The draft or report from `view`: every figure arrives formatted, and is drawn as text in the
// order given. Nothing is computed, sorted or read as HTML here (SPEC 14).
import type { View } from "@/lib/run";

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

function Lines({ title, lines }: { title: string; lines: string[] }) {
  if (!lines.length) return null;
  return (
    <section className="mt-xl">
      <h3 className="text-title">{title}</h3>
      {lines.map((line, index) => (
        <p key={index} className="mt-base">
          {line}
        </p>
      ))}
    </section>
  );
}

export function Report({ view }: { view: View }) {
  const badge = BADGES[view.verdict ?? "none"];
  const figures = [
    ["Asking rent", view.asking],
    ["Median", view.median],
    ["Recent leases", view.records],
    ["Percentile", view.percentile],
    ["Typical range", view.fair_range],
  ].filter((figure): figure is [string, string] => Boolean(figure[1]));
  const baseline = view.nearby_baseline ? `${view.nearby_baseline}'s median` : "this area's median";
  return (
    <article className="mt-lg rounded-card bg-canvas p-lg shadow-raised">
      <h2 className="text-headline">{view.subject}</h2>
      <p
        className={`mt-md inline-flex items-center gap-base rounded-pill px-md py-base text-label ${badge.surface}`}
      >
        <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16">
          <path d={badge.path} fill="none" stroke="currentColor" strokeWidth="2" />
        </svg>
        {badge.label}
      </p>
      <p className="mt-md">{view.verdict_text}</p>
      <dl className="mt-xl grid gap-md md:grid-cols-3">
        {figures.map(([name, value]) => (
          <div key={name}>
            <dt className="text-caption text-ink-muted">{name}</dt>
            <dd className="text-title tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-md text-caption text-ink-muted">Based on {view.basis_label}</p>
      {/* not offered to someone already paying less than typical */}
      {view.nearby_shown !== false && (
        <section className="mt-xl">
          <h3 id="nearby" className="text-title">
            Cheaper areas nearby
          </h3>
          {view.nearby_cheaper.length ? (
            <ul aria-labelledby="nearby" className="mt-base">
              {view.nearby_cheaper.map((row) => (
                <li key={row.area} className="flex justify-between gap-md border-b border-hairline py-sm">
                  <span>{row.area}</span>
                  <span className="tabular-nums">
                    {`median ${row.median}, ${row.cheaper_by} below ${baseline}`}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-base">
              {view.nearby_compared ? "None found." : "We couldn't compare nearby areas fairly this time."}
            </p>
          )}
        </section>
      )}
      {view.sections.map((section) => (
        <Lines key={section.title} title={section.title} lines={section.lines} />
      ))}
      <Lines title="Keep in mind" lines={view.caveats} />
      <footer className="mt-xl border-t border-hairline pt-md text-caption text-ink-muted">
        {view.sources.map((line, index) => (
          <p key={index} className="mt-xxs">
            {line}
          </p>
        ))}
      </footer>
    </article>
  );
}
