// A still picture of the product for the landing page: made-up figures, labelled so.
import { Badge, type Verdict } from "@/components/Badge";
import { RangeBar } from "@/components/RangeBar";
import sample from "@/lib/sample.json";

export function SampleReport() {
  return (
    <figure aria-label="Example report" className="w-full max-w-sample rounded-card bg-canvas p-xl shadow-raised xl:w-sample xl:shrink-0">
      <p className="text-label text-ink-muted">Example</p>
      <p className="mt-xxs text-headline">{sample.subject}</p>
      <div className="mt-md">
        <Badge verdict={sample.verdict as Verdict} />
      </div>
      <RangeBar range={sample.range} verdict={sample.verdict as Verdict} large />
      <p className="mt-md text-caption text-ink-muted">Made-up figures, to show what a report looks like.</p>
    </figure>
  );
}
