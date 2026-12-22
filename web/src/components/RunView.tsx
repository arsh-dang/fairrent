"use client";

import { useEffect, useRef } from "react";

import { Notice, STATES } from "@/components/Notice";
import { Report } from "@/components/Report";
import { type Card, StateCard } from "@/components/StateCard";
import { StepList, stepWords } from "@/components/StepList";
import { reasonMessage } from "@/lib/messages";
import type { Run } from "@/lib/run";
import { useRun } from "@/lib/useRun";

const ENDS: Record<string, Card> = {
  rejected_by_human: { label: "Rejected. No report was made", icon: "cross" },
  expired: { label: "Expired without a decision", icon: "clock" },
  rejected_request: { label: "Not something this tool answers", icon: "info" },
  needs_clarification: { label: "A few details are missing", icon: "question" },
  insufficient_data: { label: "Not enough data to compare", icon: "empty" },
};
const FAILED: Card = { label: "Something went wrong", icon: "alert", error: true };

// a run stopped by a model limit is a wait, not a failure
const LIMITS: Record<string, Card> = {
  MODEL_QUOTA: STATES.MODEL_QUOTA!,
  MODEL_RATE_LIMITED: STATES.RATE_LIMITED!,
};

const FIELD_NAMES: Record<string, string> = {
  area_text: "Area",
  bedrooms: "Bedrooms",
  dwelling_type: "Type",
  asking_weekly_rent_aud: "Weekly rent",
};

const AGAIN = 'Use "Check another rent" to try again or change the details.';
const NEXT: Record<string, string> = {
  rejected_by_human: "Start a new check if you still want a report.",
  expired: "Run the check again for a fresh draft.",
  rejected_request: AGAIN,
  needs_clarification: AGAIN,
  insufficient_data: AGAIN,
  error: AGAIN,
};

const cardFor = (run: Run): Card =>
  (run.status === "error" && LIMITS[run.reason_code ?? ""]) || (ENDS[run.status] ?? FAILED);

/** What the live region says about a run that has been read. */
function announce(run: Run): string {
  const said = SPOKEN[run.status];
  if (said) return said;
  const why = run.reason_code && run.status !== "expired" ? reasonMessage(run.reason_code) : "";
  return `${cardFor(run).label}. ${why}`.trim();
}

const SPOKEN: Record<string, string> = {
  running: "Your check has started.",
  awaiting_approval: "The draft is ready for your review.",
  approved: "The report is approved.",
};

function Outcome({ run }: { run: Run }) {
  if (run.status === "awaiting_approval" || run.status === "approved") {
    const plain = run.status === "approved" ? run.report : run.draft;
    return (
      <>
        {run.approval_stamp && <p className="mt-md text-label">{run.approval_stamp}</p>}
        {run.view ? (
          <Report view={run.view} />
        ) : (
          <pre className="mt-lg whitespace-pre-wrap font-sans">{plain}</pre>
        )}
        {run.status === "awaiting_approval" && (
          <p className="mt-xl text-ink-muted">
            This is a draft. The approval controls are not built yet.
          </p>
        )}
      </>
    );
  }
  const code = run.reason_code;
  return (
    <StateCard card={cardFor(run)}>
      {code && run.status !== "expired" && <p className="mt-xxs">{reasonMessage(code)}</p>}
      {run.missing.length > 0 && <p className="mt-base">{run.missing.map((name) => FIELD_NAMES[name] ?? name).join(", ")}</p>}
      {NEXT[run.status] && <p className="mt-xxs">{NEXT[run.status]}</p>}
      {code && run.status === "error" && <p className="mt-xxs text-caption">Code: {code}</p>}
    </StateCard>
  );
}

export function RunView({
  runId,
  onDone,
  pollMs = 2000,
}: {
  runId: string;
  onDone: () => void;
  pollMs?: number;
}) {
  const { run, step, problem, retry } = useRun(runId, pollMs);
  const heading = useRef<HTMLHeadingElement>(null);
  // once, when the view opens: after that the focus is the reader's
  useEffect(() => heading.current?.focus({ preventScroll: true }), []);
  const working = run?.status === "running" && !problem;
  // nothing is claimed about the run until it has been read
  const spoken = run
    ? announce(run)
    : problem
      ? ""
      : "Reading your check…";
  return (
    <div className="mx-auto max-w-report">
      <h1 ref={heading} tabIndex={-1} className="text-display">
        Your rent check
      </h1>
      {/* the one live region: always present, so that changes in it are read out */}
      <p role="status" aria-atomic="true" className="mt-md">
        {spoken}
        {working && stepWords(step) && <span className="sr-only"> Now: {stepWords(step)}.</span>}
      </p>
      {working && <StepList step={step} />}
      {!run && !problem && (
        <div aria-hidden="true" className="mt-lg h-control rounded-card bg-surface-soft" />
      )}
      {problem && <Notice code={problem.code} message={problem.message} />}
      {problem && problem.code !== "NOT_FOUND" && (
        <button
          type="button"
          onClick={() => {
            heading.current?.focus(); // this button is about to go
            retry();
          }}
          className="mt-md min-h-touch text-label text-primary underline"
        >
          Try again
        </button>
      )}
      {run && run.status !== "running" && <Outcome run={run} />}
      <button
        type="button"
        onClick={onDone}
        className="mt-xl block min-h-touch text-label text-primary underline"
      >
        Check another rent
      </button>
    </div>
  );
}
