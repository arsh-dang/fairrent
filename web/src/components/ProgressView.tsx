// The wait (AC-121): steps and scenes drawn from the run's own events. Nothing moves on a timer,
// and nothing is shown that an event did not carry; the moving dots are decoration only.
import { Icon } from "@/components/Icon";
import { usePublic } from "@/components/PublicMode";
import { RangeBar } from "@/components/RangeBar";
import type { Progress } from "@/lib/run";

const STEPS = [
  ["understand_request", "Reading your request", "Area, size and rent"],
  ["gather_data", "Gathering lease records", "NSW rental bond data"],
  ["check_results", "Checking the figures", "Worked out in code"],
  ["draft_report", "Writing the draft", "Then checking it"],
  ["human_approval", "Ready for your review", "Nothing is final until you approve"],
] as const;
const [GATHERING, CHECKING, WRITING, READY] = [1, 2, 3, 4];

// the public demo has no model: nothing is written or draft-checked (AC-143)
const PUBLIC_WRITING = ["draft_report", "Preparing your report", "From the figures, by code"] as const;
const stepsFor = (isPublic: boolean) =>
  isPublic ? STEPS.map((step, index) => (index === WRITING ? PUBLIC_WRITING : step)) : STEPS;

const WIDENED = { areas: "Widening to nearby areas", months: "Looking back further" };

const CHECKS = [
  ["figures", "Figures come from the data"],
  ["verdict", "Verdict matches the calculation"],
  ["points", "No figures in negotiation points"],
] as const;

const TICK = "M5 12l5 5 9-10";

// -1 when the step is not known (no stream to say): no step is then claimed
const position = (step: string | null | undefined) => STEPS.findIndex(([name]) => name === step);

export function progressWords(progress: Progress | null, isPublic = false): string {
  const words = stepsFor(isPublic)[position(progress?.step)]?.[1];
  if (!words) return "";
  const widened = progress?.widening ? ` ${WIDENED[progress.widening]}.` : "";
  return `Now: ${words}.${widened}`;
}

function Steps({ at, widening }: { at: number; widening: Progress["widening"] }) {
  const steps = stepsFor(usePublic());
  return (
    <ol aria-label="Progress">
      {steps.map(([name, words, detail], index) => {
        const done = index < at;
        const now = index === at;
        return (
          <li key={name} aria-current={now ? "step" : undefined} className="relative flex gap-md pb-lg last:pb-[0px]">
            {index < STEPS.length - 1 && (
              <span aria-hidden="true" className="absolute top-xl bottom-[0px] left-md w-[2px] -translate-x-[1px] bg-hairline">
                <span className={`block size-full origin-top bg-primary transition-transform duration-500 ${done ? "scale-y-100" : "scale-y-[0]"}`} />
              </span>
            )}
            <span
              aria-hidden="true"
              className={`z-[1] flex size-xl shrink-0 items-center justify-center rounded-pill border-2 text-label ${
                done
                  ? "border-primary bg-primary text-on-primary"
                  : now
                    ? "ring-now border-primary bg-canvas text-primary-active"
                    : "border-hairline bg-canvas text-ink-muted"
              }`}
            >
              {done ? <Icon d={TICK} size={16} /> : index + 1}
            </span>
            <div>
              <span className="sr-only">{done ? "Done" : now ? "Now" : "Waiting"}: </span>
              <p className={`text-subtitle ${index <= at ? "text-ink" : "text-ink-muted"}`}>{words}</p>
              <p className="text-caption text-ink-muted">{detail}</p>
              {index === GATHERING && widening && (
                <p className="mt-base inline-block rounded-pill bg-above-surface px-sm py-xxs text-label text-above-ink">
                  {WIDENED[widening]}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

const DOTS = [20, 80, 140, 200, 260, 320]; // their delays are in globals.css

// records being gathered: dots falling, with no figures and no shape to read anything from
function Gathering() {
  return (
    <svg aria-hidden="true" viewBox="0 0 340 140" width="100%" height="140" className="mt-lg">
      {DOTS.map((x) => (
        <circle key={x} cx={x} cy="10" r="5" className="fall fill-primary" />
      ))}
      <rect y="132" width="340" height="4" rx="2" className="fill-surface-soft" />
    </svg>
  );
}

const Lines = () => (
  <div aria-hidden="true" className="mt-lg flex flex-col gap-md">
    {["w-[70%]", "w-[92%]", "w-[84%]", "w-[55%]"].map((width) => (
      <div key={width} className={`h-sm rounded-pill bg-surface-soft ${width}`} />
    ))}
  </div>
);

// the figures arrive as the next step starts: code checks them in an instant, so they are seen
// mostly while the draft is being written
function Figures({ progress }: { progress: Progress }) {
  const { records, range, widening } = progress;
  if (records == null && !range) return null;
  return (
    <>
      <p className="text-caption text-ink-muted">Not a report yet</p>
      {records != null && (
        <p className="mt-md text-headline tabular-nums">
          {records} lease {records === 1 ? "record" : "records"}
          {widening === "areas" && ", nearby areas included"}
        </p>
      )}
      {range && <RangeBar range={range} verdict={null} />}
    </>
  );
}

function Scene({ at, progress }: { at: number; progress: Progress | null }) {
  const { rewriting, checks } = progress ?? {};
  const isPublic = usePublic();
  const title = <p className="text-title">{stepsFor(isPublic)[at]?.[1] ?? "Checking your rent"}</p>;
  if (at === GATHERING) {
    return (
      <>
        {title}
        <Gathering />
      </>
    );
  }
  if (at === READY) {
    return (
      <>
        <span aria-hidden="true" className="rise flex size-xxl items-center justify-center rounded-pill bg-primary text-on-primary">
          <Icon d={TICK} size={28} />
        </span>
        <p className="mt-md text-title">{checks ? "Your draft is ready" : "Preparing your review"}</p>
        {checks && !isPublic && (
          <ul aria-label="Checks on the draft" className="mt-md flex flex-wrap gap-base">
            {CHECKS.filter(([name]) => checks[name]).map(([name, words]) => (
              <li key={name} className="rise inline-flex items-center gap-xxs rounded-pill bg-below-surface px-sm py-xxs text-label text-below-ink">
                <Icon d={TICK} size={14} />
                {words}
              </li>
            ))}
          </ul>
        )}
      </>
    );
  }
  return (
    <>
      {title}
      {at === WRITING && rewriting && !isPublic && (
        <p className="text-caption text-ink-muted">Writing it again: a check did not pass.</p>
      )}
      {(at === CHECKING || at === WRITING) && progress && <Figures progress={progress} />}
      {at !== CHECKING && <Lines />}
    </>
  );
}

export function ProgressView({ progress }: { progress: Progress | null }) {
  const at = position(progress?.step);
  return (
    <>
      {progress?.subject && (
        <p className="mt-base text-label text-primary-active">
          {progress.subject} · {progress.asking} a week
        </p>
      )}
      <p className="mt-base text-ink-muted">You can reload this tab.</p>
      <div className="mt-lg grid gap-xl rounded-panel bg-hero-tint p-lg split:grid-cols-[var(--container-panel)_1fr] split:p-roomy">
        <Steps at={at} widening={progress?.widening} />
        <div className="min-h-[340px] min-w-0 rounded-feature bg-canvas p-lg shadow-raised md:p-xl">
          <Scene at={at} progress={progress} />
        </div>
      </div>
    </>
  );
}
