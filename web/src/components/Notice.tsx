// The states of DESIGN.md for a request or run that cannot go on: red only for what went wrong,
// neutral for limits. Each has its icon and words, so none reads by colour alone.

const PATHS = {
  alert: "M8 1.5 15 14H1L8 1.5ZM8 6v4M8 11.5v1",
  clock: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM8 4.5V8l2.5 1.5",
  pause: "M6 4v8M10 4v8",
  unplugged: "M2 14l3-3M11 5l3-3M5 7l4 4-1.5 1.5-4-4ZM7 5l1.5-1.5 4 4L11 9",
};

type State = { label: string; icon: keyof typeof PATHS; surface: string };

const ERROR: State = {
  label: "Something went wrong",
  icon: "alert",
  surface: "bg-error-surface text-error-ink",
};
const BUSY: State = { label: "Too many checks", icon: "clock", surface: "bg-surface-soft text-ink" };
const QUOTA: State = {
  label: "Daily model limit reached",
  icon: "pause",
  surface: "bg-surface-soft text-ink",
};
const DOWN: State = {
  label: "The service is not reachable",
  icon: "unplugged",
  surface: "bg-error-surface text-error-ink",
};

const STATES: Record<string, State> = {
  RATE_LIMITED: BUSY,
  SERVER_BUSY: BUSY,
  TOO_MANY_STREAMS: BUSY,
  MODEL_QUOTA: QUOTA,
  SPEND_LIMIT: QUOTA,
  API_DOWN: DOWN,
  DB_UNAVAILABLE: DOWN,
};

export function Notice({ code, message }: { code: string; message: string }) {
  const { label, icon, surface } = STATES[code] ?? ERROR;
  return (
    <div role="alert" className={`mt-md flex gap-sm rounded-card p-md ${surface}`}>
      <svg aria-hidden="true" viewBox="0 0 16 16" width="20" height="20" className="shrink-0">
        <path d={PATHS[icon]} fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      <div>
        <p className="text-label">{label}</p>
        <p>{message}</p>
        <p className="mt-xxs text-caption">Code: {code}</p>
      </div>
    </div>
  );
}
