"use client";

import { useSyncExternalStore } from "react";

import { CallToAction } from "@/components/CallToAction";
import { HowItWorks } from "@/components/HowItWorks";
import { ProofStrip } from "@/components/ProofStrip";
import { RentCheckForm } from "@/components/RentCheckForm";
import { RunView } from "@/components/RunView";
import { SampleReport } from "@/components/SampleReport";
import { WhatYouGet } from "@/components/WhatYouGet";
import { COVERED } from "@/lib/credits";
import { GUTTER, WRAP } from "@/lib/gutter";
import { keepRunId, readRunId, watchRunId } from "@/lib/runId";

const onServer = () => null;

export function AskScreen() {
  const runId = useSyncExternalStore(watchRunId, readRunId, onServer);
  if (runId === null) {
    return (
      <>
        <div className={`${WRAP} pt-xl`}>
          <div data-hero className="grid gap-xxl rounded-panel bg-hero-tint px-lg py-roomy split:grid-cols-[1.15fr_0.85fr] wide:grid-cols-[1.75fr_1fr] wide:gap-xl wide:px-xl split:items-center split:px-broad split:py-section">
            <div className="min-w-0">
              <p className="inline-flex items-center gap-base rounded-pill bg-canvas px-sm py-xxs text-label text-primary-active">
                <span aria-hidden="true">●</span>
                <span>Covers {COVERED}</span>
              </p>
              <h1 className="mt-lg text-heading md:text-hero">Is this rent fair?</h1>
              <p className="mt-md max-w-sample text-lead text-ink-muted">
                Compare a weekly rent with real lease records for similar homes nearby.
              </p>
              <RentCheckForm onStarted={keepRunId} />
            </div>
            <SampleReport />
          </div>
          <ProofStrip />
        </div>
        <HowItWorks />
        <WhatYouGet />
        <CallToAction />
      </>
    );
  }
  return (
    <div className={`py-section ${GUTTER}`}>
      <RunView key={runId} runId={runId} onDone={() => keepRunId(null)} />
    </div>
  );
}
