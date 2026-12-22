// A still picture of the product for the landing page: made-up figures, labelled so.
import { Badge, type Verdict } from "@/components/Badge";
import { RangeBar } from "@/components/RangeBar";
import sample from "@/lib/sample.json";

export function SampleReport() {
  return (
    <figure aria-label="Example report" className="w-full max-w-sample rounded-card bg-canvas p-lg shadow-raised xl:w-sample xl:shrink-0">
      <p className="flex flex-wrap gap-x-base text-caption text-ink-muted">
        <span className="text-label">Example</span>
        <span>Made-up figures, to show what a report looks like.</span>
      </p>
      <div className="mt-xxs flex flex-wrap items-center justify-between gap-base">
        <p className="text-title">{sample.subject}</p>
        <Badge verdict={sample.verdict as Verdict} />
      </div>
      <RangeBar range={sample.range} verdict={sample.verdict as Verdict} large />
    </figure>
  );
}
