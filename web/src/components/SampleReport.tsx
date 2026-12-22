// A still picture of the product for the landing page: made-up figures, labelled so.
import { Badge, type Verdict } from "@/components/Badge";
import { RangeBar } from "@/components/RangeBar";
import sample from "@/lib/sample.json";

export function SampleReport() {
  return (
    <figure aria-label="Example report" className="w-full min-w-0 rounded-feature bg-canvas p-snug shadow-raised">
      <div className="flex items-center justify-between gap-base">
        <p className="text-tag text-ink-muted uppercase">Example</p>
        <Badge verdict={sample.verdict as Verdict} />
      </div>
      <p className="mt-xxs text-title">{sample.subject}</p>
      <p className="mt-md text-headline">{sample.headline}</p>
      <p className="text-caption text-ink-muted">{sample.detail}</p>
      <RangeBar range={sample.range} verdict={sample.verdict as Verdict} large />
      <dl className="mt-md grid grid-cols-3 gap-base border-t border-hairline pt-md">
        {sample.stats.map(([figure, what]) => (
          <div key={what} className="flex flex-col-reverse justify-end">
            <dt className="text-micro text-ink-muted">{what}</dt>
            <dd className="text-subtitle">{figure}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-sm text-micro text-ink-muted">Made-up figures, to show what a report looks like.</p>
    </figure>
  );
}
