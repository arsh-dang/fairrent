"use client";

import { useSyncExternalStore } from "react";

import { HowItWorks } from "@/components/HowItWorks";
import { RentCheckForm } from "@/components/RentCheckForm";
import { RunView } from "@/components/RunView";
import { SampleReport } from "@/components/SampleReport";
import { WhyTrust } from "@/components/WhyTrust";
import { GUTTER } from "@/lib/gutter";
import { keepRunId, readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

export function AskScreen() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  if (runId === null) {
    return (
      <>
        {/* the hero has the first screen to itself */}
        <div className={`flex min-h-[80svh] flex-col justify-center py-section ${GUTTER}`}>
          <div className="mx-auto flex w-full max-w-page flex-col items-center gap-xxl xl:flex-row xl:items-center xl:justify-between">
            <div className="w-full max-w-entry">
              <h1 className="text-display md:text-hero">Is this rent fair?</h1>
              <p className="mt-md text-lead text-ink-muted">
                Compare a weekly rent with rents recorded nearby.
              </p>
              <RentCheckForm onStarted={keepRunId} />
            </div>
            <SampleReport />
          </div>
        </div>
        <HowItWorks />
        <WhyTrust />
      </>
    );
  }
  return (
    <div className={`py-section ${GUTTER}`}>
      <RunView key={runId} runId={runId} onDone={() => keepRunId(null)} />
    </div>
  );
}
