"use client";

import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/Badge";
import { Notice, STATES } from "@/components/Notice";
import { Report } from "@/components/Report";
import { ReviewControls } from "@/components/ReviewControls";
import { type Card, StateCard } from "@/components/StateCard";
import { ProgressView, progressWords } from "@/components/ProgressView";
import { usePublic } from "@/components/PublicMode";
import { ExampleMeanwhile } from "@/components/RecordedExample";
import { reasonMessage, redraftMessage } from "@/lib/messages";
import { decide, type Decision, type Problem, type Run, UNCONFIRMED } from "@/lib/run";
import { useRun } from "@/lib/useRun";
import { useWide } from "@/lib/useWide";
import { WAKING } from "@/lib/waking";
import { OUTLINE } from "@/lib/styles";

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

// a press this soon after "Review the new draft" is the second tap of a double tap
const DOUBLE_TAP_MS = 500;

// the run has moved on from the draft in front of the reader: show how it is now
const MOVED = ["EXPIRED", "NOT_AWAITING", "NOT_FOUND"];

const notCovered = (run: Run) => run.reason_code === "OUT_OF_COVERAGE";

/** What the live region says about a run that has been read. */
function announce(run: Run): string {
  if (run.status === "awaiting_approval" && run.redraft_error) {
    return redraftMessage(run.redraft_error);
  }
  const said = SPOKEN[run.status];
  if (said) return said;
  const why =
    run.reason_code && run.status !== "expired"
      ? reasonMessage(run.reason_code, run.uncovered_state)
      : "";
  if (notCovered(run)) return why; // one message, without the card's usual heading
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
      </>
    );
  }
  const code = run.reason_code;
  if (code && notCovered(run)) {
    return <StateCard card={{ label: reasonMessage(code, run.uncovered_state), icon: "info" }} />;
  }
  return (
    <StateCard card={cardFor(run)}>
      {code && run.status !== "expired" && (
        <p className="mt-xxs">{reasonMessage(code)}</p>
      )}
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
  const isPublic = usePublic();
  const { run, progress, problem, retry, reload, waking } = useRun(runId, pollMs, isPublic);
  // held here, so a refused or stale decision does not lose what was written
  const [notes, setNotes] = useState("");
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<Problem | null>(null);
  const busy = useRef(false); // state lags a second press in the same tick
  const [leftWhenSent, setLeftWhenSent] = useState<number | null>(null);
  // the note sent for redraft, given back if the redraft fails
  const sentNotes = useRef("");
  // The draft version the controls are for. A newer one that the reader did not ask for gets no
  // control until they ask to review it, however it arrived: it must not be decided unread.
  const [seen, setSeen] = useState<number | null>(null);
  const releasedAt = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  // once, when the view opens: after that the focus is the reader's
  useEffect(() => heading.current?.focus({ preventScroll: true }), []);
  const working = run?.status === "running" && !problem;

  const awaiting = run?.status === "awaiting_approval";
  if (awaiting && seen === null && run.draft_version != null) setSeen(run.draft_version);
  const held = awaiting && seen !== null && run.draft_version !== seen;

  // once the run shows what happened, "it may not have been recorded" is no longer true
  const tried = (run?.revisions_left ?? null) !== leftWhenSent; // a lost revise did arrive
  if (refusal && UNCONFIRMED.includes(refusal.code) && run && (!awaiting || held || tried)) {
    setRefusal(null);
  }
  useEffect(() => {
    if (run?.status !== "awaiting_approval" || !sentNotes.current) return;
    const sent = sentNotes.current;
    sentNotes.current = "";
    if (run.redraft_error) setNotes((now) => now || sent);
  }, [run]);
  // the controls can go without a press (a re-read): the focus must not fall off the page
  const controls = awaiting && !held;
  const hadControls = useRef(false);
  useEffect(() => {
    if (!controls && hadControls.current && document.activeElement === document.body) {
      heading.current?.focus({ preventScroll: true });
    }
    hadControls.current = controls;
  }, [controls]);

  async function submit(decision: Decision) {
    if (busy.current || run?.draft_version == null) return;
    if (Date.now() - releasedAt.current < DOUBLE_TAP_MS) return;
    busy.current = true;
    setSending(true);
    setRefusal(null);
    setLeftWhenSent(run.revisions_left ?? null);
    const sent = await decide(runId, decision, run.draft_version, notes);
    busy.current = false;
    setSending(false);
    if ("problem" in sent) {
      const { code } = sent.problem;
      if (UNCONFIRMED.includes(code)) {
        // it may have gone through: look, keeping the draft and notes on screen meanwhile
        setRefusal(sent.problem);
        return retry();
      }
      if (code !== "STALE_DRAFT" && !MOVED.includes(code)) return setRefusal(sent.problem);
      if (code === "STALE_DRAFT") setRefusal(sent.problem);
    } else if (decision === "revise") {
      sentNotes.current = notes;
      setNotes("");
      setSeen(null); // the reader asked for the next draft
    }
    heading.current?.focus(); // the controls are about to go
    reload();
  }
  const asRefused = refusal?.code === "STALE_DRAFT" ? refusal : null;
  const newer = { code: "STALE_DRAFT", message: "This is a newer draft. Read it before you decide." };
  const stale = asRefused ?? (held ? newer : null);
  // nothing is claimed about the run until it has been read
  const spoken = waking
    ? WAKING
    : run
    ? announce(run)
    : problem
      ? ""
      : "Reading your check…";
  // a draft or report drawn from its view has a panel beside it (AC-118)
  const view =
    run && (run.status === "awaiting_approval" || run.status === "approved") ? run.view : null;
  const wide = useWide();
  return (
    <div className={view ? "max-w-report split:max-w-none" : working ? "" : "max-w-report"}>
      <h1 ref={heading} tabIndex={-1} className="text-display">
        {working ? "Checking your rent" : "Your rent check"}
      </h1>
      {/* the one live region: always present, so that changes in it are read out */}
      <p
        role="status"
        aria-atomic="true"
        // the card or the steps below show it: read out here, not shown twice
        className={!waking && (working || (run && notCovered(run))) ? "sr-only" : "mt-md"}
      >
        {spoken}
        {working && progressWords(progress, isPublic) && (
          <span className="sr-only"> {progressWords(progress, isPublic)}</span>
        )}
        {sending && <span className="sr-only"> Sending your decision…</span>}
      </p>
      {working && <ProgressView progress={progress} />}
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
          className={`mt-md ${OUTLINE}`}
        >
          Try again
        </button>
      )}
      {/* never beside the reader's own draft: these figures are invented */}
      {isPublic && (!run || run.status === "running") && problem?.code === "API_DOWN" && <ExampleMeanwhile />}
      {stale && <Notice code={stale.code} message={stale.message} />}
      <div className={view ? "split:grid split:grid-cols-[minmax(0,1fr)_var(--container-panel)] split:gap-lg" : ""}>
      <div className="contents split:block">
      {run && run.status !== "running" && <Outcome run={run} />}
      {held && (
        <button
          type="button"
          onClick={() => {
            heading.current?.focus(); // this button is about to go
            releasedAt.current = Date.now();
            setSeen(run.draft_version);
            setRefusal(null);
          }}
          className={`mt-xl ${OUTLINE}`}
        >
          Review the new draft
        </button>
      )}
      </div>
      {/* below two columns it is not a box, so the bar can stick to the window as before */}
      <aside aria-label="Verdict and decision" className="contents split:sticky split:top-band split:mt-lg split:block split:self-start">
        {view && wide && (
          <div className="rounded-card bg-canvas p-lg shadow-raised">
            <Badge verdict={view.verdict} />
            <p className="mt-md text-display tabular-nums">{view.asking}</p>
            <p className="text-caption text-ink-muted">asking, a week</p>
            {view.median && <p className="mt-sm">Median {view.median}</p>}
          </div>
        )}
      {awaiting && !held && (
        <ReviewControls
          revisionsLeft={run.revisions_left ?? 0}
          // unknown without a view: keep the plainer "no more changes"
          hasPoints={run.view?.sections.some((s) => s.title === "Negotiation points") ?? true}
          sending={sending}
          refusal={stale ? null : refusal}
          notes={notes}
          onNotes={(text) => {
            setNotes(text);
            if (refusal?.code === "NOTES_BLANK") setRefusal(null);
          }}
          onDecide={submit}
        />
      )}
      </aside>
      </div>
      <button
        type="button"
        onClick={onDone}
        className={`mt-xl ${OUTLINE}`}
      >
        Check another rent
      </button>
    </div>
  );
}
