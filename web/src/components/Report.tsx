// The draft or report from `view`: every figure arrives formatted, and is drawn as text in the
// order given. Nothing is computed, sorted or read as HTML here (SPEC 14).
import { Badge } from "@/components/Badge";
import { Credit } from "@/components/Credit";
import { RangeBar } from "@/components/RangeBar";
import type { View } from "@/lib/run";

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
  const figures = [
    ["Asking rent", view.asking],
    ["Median", view.median],
    ["Recent leases", view.records],
    ["Percentile", view.percentile],
    ["Typical range", view.fair_range],
  ].filter((figure): figure is [string, string] => Boolean(figure[1]));
  const baseline = view.nearby_baseline ? `${view.nearby_baseline}'s median` : "this area's median";
  return (
    <article className="mt-lg min-w-0 rounded-card bg-canvas p-lg shadow-raised">
      <h2 className="text-headline">{view.subject}</h2>
      <div className="mt-md">
        <Badge verdict={view.verdict} />
      </div>
      <p className="mt-md">{view.verdict_text}</p>
      {view.range && <RangeBar range={view.range} verdict={view.verdict} />}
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
                <li key={row.area} className="flex flex-col gap-x-md border-b border-hairline py-sm md:flex-row md:justify-between">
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
            <Credit line={line} />
          </p>
        ))}
      </footer>
    </article>
  );
}
