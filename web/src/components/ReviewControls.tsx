// Approve, Request changes or Reject (DESIGN.md approval bar). The notes are the reader's own
// words: they stay in memory and go only in the body of the decision.
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { Notice } from "@/components/Notice";
import { usePublic } from "@/components/PublicMode";
import type { Decision, Problem } from "@/lib/run";

export const NOTES_MAX = 500;
const BLANK = "Write what should change.";

const BUTTON = "h-control rounded-button px-lg text-label";
// marked, not disabled: a disabled button drops the keyboard focus
const APPROVE = `${BUTTON} bg-primary text-on-primary hover:bg-primary-hover active:bg-primary-active aria-disabled:bg-primary-disabled aria-disabled:text-on-primary-disabled`;
const CHANGE = `${BUTTON} border border-ink bg-canvas text-ink hover:bg-surface-soft aria-disabled:bg-surface-soft aria-disabled:text-ink-muted`;
const QUIET = `${BUTTON} bg-canvas text-ink-muted hover:bg-surface-soft hover:text-ink aria-disabled:bg-surface-soft aria-disabled:text-ink-muted`;

type Props = {
  revisionsLeft: number;
  /** false when the draft has nothing the model wrote */
  hasPoints: boolean;
  sending: boolean;
  refusal: Problem | null;
  notes: string;
  onNotes: (notes: string) => void;
  onDecide: (decision: Decision) => void;
};

export function ReviewControls(props: Props) {
  const { revisionsLeft, hasPoints, sending, refusal, notes, onNotes, onDecide } = props;
  const isPublic = usePublic(); // no writer there, so nothing about changes (AC-134)
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const wasWriting = useRef(false);

  useEffect(() => {
    if (writing) field.current?.focus();
    else if (wasWriting.current) opener.current?.focus();
    wasWriting.current = writing;
  }, [writing]);

  // the API can find notes blank that are not blank here (only stripped characters)
  const rejected = refusal?.code === "NOTES_BLANK";
  const shown = error ?? (rejected ? BLANK : null);
  useEffect(() => {
    if (rejected) field.current?.focus();
  }, [rejected, refusal]);

  // below 744px the bar sticks and the card sits under it in the page: show it
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (refusal && !rejected) card.current?.scrollIntoView?.({ block: "center" });
  }, [refusal, rejected]);

  /** Runs `action` unless a decision is already on its way. */
  const unlessSending = (action: () => void) => () => {
    if (!sending) action();
  };

  // counted as the API counts: characters, not UTF-16 units
  const used = [...notes].length;

  function send() {
    const problem = !notes.trim()
      ? BLANK
      : used > NOTES_MAX
        ? `Shorten the notes to ${NOTES_MAX} characters or fewer.`
        : null;
    // drawn before the focus moves, so that the box is read with its error
    flushSync(() => setError(problem));
    if (problem) return field.current?.focus();
    onDecide("revise");
  }

  return (
    <>
      {/* above the bar, not in it: a card in a stuck bar could cover the draft */}
      {refusal && !rejected && (
        <div ref={card}>
          <Notice code={refusal.code} message={refusal.message} />
        </div>
      )}
      <div
        role="group"
        aria-label="Your decision"
        className="mt-xl border-t border-hairline bg-canvas py-md max-md:sticky max-md:bottom-[0px] max-md:px-md max-md:shadow-raised"
      >
        {writing && revisionsLeft > 0 ? (
          <div className="mt-base">
            <label htmlFor="revise-notes" className="text-label">
              What should change?
            </label>
            <p id="revise-hint" className="text-caption text-ink-muted">
              Sent to a free-tier AI model. No personal details.
            </p>
            <textarea
              id="revise-notes"
              ref={field}
              rows={3}
              value={notes}
              onChange={(event) => {
                onNotes(event.target.value);
                setError(null);
              }}
              aria-invalid={shown ? true : undefined}
              aria-describedby={`revise-hint revise-count${shown ? " revise-error" : ""}`}
              className="mt-xxs w-full rounded-field border border-border-control bg-canvas p-sm text-body text-ink"
            />
            <p
              id="revise-count"
              className={`text-caption ${used > NOTES_MAX ? "text-error-ink" : "text-ink-muted"}`}
            >
              {used} / {NOTES_MAX}
            </p>
            {shown && (
              <p id="revise-error" role="alert" className="text-caption text-error-ink">
                {shown}
              </p>
            )}
            <div className="mt-sm flex flex-wrap gap-sm">
              <button
                type="button"
                aria-disabled={sending}
                onClick={() => (sending ? undefined : send())}
                className={APPROVE}
              >
                Send changes
              </button>
              <button
                type="button"
                aria-disabled={sending}
                onClick={unlessSending(() => setWriting(false))}
                className={QUIET}
              >
                Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-base flex flex-wrap items-center gap-sm split:flex-col split:items-stretch">
            <button
              type="button"
              aria-disabled={sending}
              onClick={() => onDecide("approve")} // the caller sends one at a time
              className={APPROVE}
            >
              Approve
            </button>
            {revisionsLeft > 0 && (
              <button
                type="button"
                ref={opener}
                aria-disabled={sending}
                onClick={unlessSending(() => setWriting(true))}
                className={CHANGE}
              >
                Request changes
              </button>
            )}
            <button
              type="button"
              aria-disabled={sending}
              onClick={() => onDecide("reject")}
              className={QUIET}
            >
              Reject
            </button>
          </div>
        )}
        {revisionsLeft === 0 && !isPublic && (
          <p className="mt-base text-caption text-ink-muted">
            {hasPoints ? "No more changes can be requested." : "This report has nothing to redraft."}
          </p>
        )}
        {/* seen here; read out through the run view's live region */}
        {sending && (
          <p aria-hidden="true" className="mt-base text-caption text-ink-muted">
            Sending your decision…
          </p>
        )}
      </div>
    </>
  );
}
