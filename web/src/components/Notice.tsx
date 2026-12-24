// The states of DESIGN.md for a request or run that cannot go on: red only for what went wrong,
// neutral for limits. Each has its icon and words, so none reads by colour alone.

import Link from "next/link";

import { usePublic } from "@/components/PublicMode";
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

// refused for load: a public visitor can still see what a report looks like (AC-137)
const ELSEWHERE = ["RATE_LIMITED", "SERVER_BUSY", "TOO_MANY_REQUESTS"];

export function Notice({ code, message }: { code: string; message: string }) {
  const examples = usePublic() && ELSEWHERE.includes(code);
  return (
    <StateCard card={STATES[code] ?? ERROR} role="alert">
      <p>{message}</p>
      {examples && (
        <p className="mt-xxs">
          Meanwhile, you can read a{" "}
          <Link href="/examples" className="underline">
            recorded example
          </Link>
          .
        </p>
      )}
      {/* a check still running is not a fault: nothing to quote to anyone */}
      {code !== "RUN_ACTIVE" && <p className="mt-xxs text-caption">Code: {code}</p>}
    </StateCard>
  );
}
