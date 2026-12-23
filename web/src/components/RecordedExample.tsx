// The recorded example (SPEC 15): on its own page, and inside a page whose machine stopped
// answering (AC-141). Built in, so showing it asks nothing of the server.
import { useId } from "react";

import { Report } from "@/components/Report";
import example from "@/lib/example.json";
import type { View } from "@/lib/run";

export function RecordedExample() {
  return (
    <>
      <p className="mt-md">
        This is a recording, not a live check. Made-up figures: the rents below are invented. The
        negotiation points were written by the model {example.model} when the recording was made, for
        the question “{example.request}” This public demo has no AI model, so your own checks have no
        negotiation points.
      </p>
      <Report view={example.view as View} />
    </>
  );
}

export function ExampleMeanwhile() {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="mt-xl">
      <h2 id={heading} className="text-headline">
        Meanwhile, a recorded example
      </h2>
      <RecordedExample />
    </section>
  );
}
