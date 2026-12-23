import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RecordedExample } from "@/components/RecordedExample";
import { publicMode } from "@/lib/guard";
import { GUTTER } from "@/lib/gutter";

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
        <RecordedExample />
      </div>
    </main>
  );
}
