"use client";

import { useSyncExternalStore } from "react";

import { HowItWorks } from "@/components/HowItWorks";
import { RentCheckForm } from "@/components/RentCheckForm";
import { RunView } from "@/components/RunView";
import { keepRunId, readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

export function AskScreen() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  if (runId === null) {
    return (
      <div className="mx-auto max-w-search">
        <h1 className="text-display">Is this rent fair?</h1>
        <p className="mt-md text-ink-muted">Compare a weekly rent with rents recorded nearby.</p>
        <RentCheckForm onStarted={keepRunId} />
        <HowItWorks />
      </div>
    );
  }
  return <RunView key={runId} runId={runId} onDone={() => keepRunId(null)} />;
}
