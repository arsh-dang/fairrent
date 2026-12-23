// The states of DESIGN.md for a request or run that cannot go on: red only for what went wrong,
// neutral for limits. Each has its icon and words, so none reads by colour alone.

import { type Card, StateCard } from "@/components/StateCard";

const ERROR: Card = { label: "Something went wrong", icon: "alert", error: true };
const BUSY: Card = { label: "Too many checks", icon: "clock" };
const QUOTA: Card = { label: "Daily model limit reached", icon: "pause" };
const DOWN: Card = { label: "The service is not reachable", icon: "unplugged", error: true };

export const STATES: Record<string, Card> = {
  RATE_LIMITED: BUSY,
  SERVER_BUSY: BUSY,
  TOO_MANY_STREAMS: BUSY,
  TOO_MANY_REQUESTS: BUSY,
  RUN_ACTIVE: { label: "Still working", icon: "clock" },
  OUT_OF_COVERAGE: { label: "Not covered", icon: "info" },
  AMBIGUOUS_AREA: { label: "Which suburb?", icon: "question" },
  INVALID_INPUT: { label: "Check the area", icon: "question" },
  MODEL_QUOTA: QUOTA,
  SPEND_LIMIT: QUOTA,
  API_DOWN: DOWN,
  DB_UNAVAILABLE: DOWN,
  STALE_DRAFT: { label: "The draft changed", icon: "info" },
  BUSY: { label: "Still working", icon: "clock" },
  REVISE_LIMIT: { label: "No more changes", icon: "info" },
};

export function Notice({ code, message }: { code: string; message: string }) {
  return (
    <StateCard card={STATES[code] ?? ERROR} role="alert">
      <p>{message}</p>
      <p className="mt-xxs text-caption">Code: {code}</p>
    </StateCard>
  );
}
