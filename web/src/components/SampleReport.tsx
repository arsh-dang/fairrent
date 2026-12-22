// A still picture of the product for the landing page: made-up figures, labelled so.
import { Badge, type Verdict } from "@/components/Badge";
import { RangeBar } from "@/components/RangeBar";
import sample from "@/lib/sample.json";

export function SampleReport() {
  return (
    <figure aria-label="Example report" className="w-full max-w-entry rounded-card bg-canvas p-lg shadow-raised xl:w-panel xl:shrink-0">
      <p className="text-label text-ink-muted">Example</p>
      <p className="mt-xxs text-title">{sample.subject}</p>
      <div className="mt-sm">
        <Badge verdict={sample.verdict as Verdict} />
      </div>
      <p className="mt-sm">{sample.gap}</p>
      <RangeBar range={sample.range} verdict={sample.verdict as Verdict} />
      <p className="mt-sm text-caption text-ink-muted">Made-up figures, to show what a report looks like.</p>
    </figure>
  );
}
