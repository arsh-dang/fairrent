"use client";

import { useSyncExternalStore } from "react";

import { RentCheckForm } from "@/components/RentCheckForm";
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
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-report">
      <h1 className="text-display">Your rent check</h1>
      <p role="status" tabIndex={-1} ref={(element) => element?.focus()} className="mt-md">
        Your check has started. The screen that follows it is not built yet.
      </p>
      <button
        type="button"
        onClick={() => keepRunId(null)}
        className="mt-md min-h-touch text-label text-primary underline"
      >
        Check another rent
      </button>
    </div>
  );
}
