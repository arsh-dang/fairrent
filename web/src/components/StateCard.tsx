// The states of DESIGN.md for a request or run that cannot go on: red only for what went wrong,
// neutral otherwise. Each has its icon and words, so none reads by colour alone.
import type { ReactNode } from "react";

const PATHS = {
  clock: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM8 4.5V8l2.5 1.5",
  cross: "M4 4l8 8M12 4l-8 8",
  info: "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM8 7v4M8 4.5v1",
  question: "M5.5 6a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .8-1 1.7M8 12v1.5",
  empty: "M2 4h12v9H2zM2 8h12",
  alert: "M8 1.5 15 14H1L8 1.5ZM8 6v4M8 11.5v1",
  pause: "M6 4v8M10 4v8",
  unplugged: "M2 14l3-3M11 5l3-3M5 7l4 4-1.5 1.5-4-4ZM7 5l1.5-1.5 4 4L11 9",
};

export type Card = { label: string; icon: keyof typeof PATHS; error?: boolean };

type Props = { card: Card; role?: "alert"; children?: ReactNode };

export function StateCard({ card, role, children }: Props) {
  const surface = card.error ? "bg-error-surface text-error-ink" : "bg-surface-soft text-ink";
  return (
    <div role={role} className={`mt-lg flex gap-sm rounded-card p-lg ${surface}`}>
      <svg aria-hidden="true" viewBox="0 0 16 16" width="20" height="20" className="shrink-0">
        <path d={PATHS[card.icon]} fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      <div>
        <p className="text-label">{card.label}</p>
        {children}
      </div>
    </div>
  );
}
