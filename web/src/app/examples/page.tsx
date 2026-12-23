import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Report } from "@/components/Report";
import example from "@/lib/example.json";
import { publicMode } from "@/lib/guard";
import { GUTTER } from "@/lib/gutter";
import type { View } from "@/lib/run";

export const metadata: Metadata = { title: "Recorded example - FairRent" };

// A draft a model wrote once, replayed from a committed recording (scripts/example.py). The page
// calls nothing.
export default function Examples() {
  if (!publicMode()) notFound();
  return (
    <main className={`w-full flex-1 py-section ${GUTTER}`}>
      <div className="mx-auto max-w-report">
        <p className="text-tag text-ink-muted uppercase">Recorded example</p>
        <h1 className="mt-xs text-display">What a model adds</h1>
        <p className="mt-md">
          This is a recording, not a live check. Made-up figures: the rents below are invented. The
          negotiation points were written by the model {example.model} when the recording was made,
          for the question “{example.request}” This public demo has no AI model, so your own checks
          have no negotiation points.
        </p>
        <Report view={example.view as View} />
      </div>
    </main>
  );
}
