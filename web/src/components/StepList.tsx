// The run's steps in plain words, each marked done, current or waiting by shape and word.

const STEPS: [string, string][] = [
  ["understand_request", "Reading your request"],
  ["gather_data", "Gathering rent records"],
  ["check_results", "Checking the figures"],
  ["draft_report", "Writing the draft"],
  ["human_approval", "Preparing your review"],
];

// -1 when the step is not known (no stream to say): no step is then claimed
const position = (step: string | null) => STEPS.findIndex(([name]) => name === step);

export const stepWords = (step: string | null) => STEPS[position(step)]?.[1];

export function StepList({ step }: { step: string | null }) {
  const at = position(step);
  return (
    <ol className="mt-lg flex flex-col gap-base">
      {STEPS.map(([name, words], index) => {
        const state = index < at ? "Done" : index === at ? "Now" : "Waiting";
        return (
          <li
            key={name}
            aria-current={index === at ? "step" : undefined}
            className={index > at ? "flex gap-sm text-ink-muted" : "flex gap-sm text-ink"}
          >
            <svg aria-hidden="true" viewBox="0 0 16 16" width="20" height="20" className="shrink-0">
              {index < at ? (
                <path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="currentColor" strokeWidth="2" />
              ) : (
                <circle
                  cx="8"
                  cy="8"
                  r="5"
                  fill={index === at ? "currentColor" : "none"}
                  stroke="currentColor"
                  strokeWidth="1.5"
                />
              )}
            </svg>
            <span className="sr-only">{state}: </span>
            <span>{words}</span>
          </li>
        );
      })}
    </ol>
  );
}
