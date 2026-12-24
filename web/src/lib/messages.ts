// Every word a renter sees for a code: a run's reason or a refused request (SPEC 14). An error
// screen shows the code too.
import { COVERED } from "@/lib/credits";

const MESSAGES: Record<string, string> = {
  MISSING_FIELDS: "Some details are missing. Fill in all four and try again.",
  AMBIGUOUS_AREA: "More than one suburb has that name. Enter the 4-digit postcode instead.",
  LEGAL_ADVICE: "This tool can't give legal or tenancy advice.",
  OUT_OF_SCOPE: "This tool only checks whether a weekly rent is fair.",
  IMPLAUSIBLE_VALUE: "One of the values doesn't look right. Check it and try again.",
  NO_ROWS: "There are no records for that kind of home in this area.",
  SUPPRESSED: "The publisher withholds this figure because there are too few homes behind it.",
  BELOW_MIN_N: "There are too few records to compare.",
  NOT_PUBLISHED: "No figure is published for that kind of home in this area.",
  TOO_FEW_RECORDS: "There are too few records to compare.",
  EXPIRED: "This report expired without a decision.",
  UNREADABLE_REQUEST: "The request could not be read. Try rewording it.",
  DATA_UNAVAILABLE: "The rent data could not be read. Try again later.",
  DRAFT_FAILED: "A report that passes our checks could not be written. Try again.",
  MODEL_UNAVAILABLE: "The AI model is not answering. Try again later.",
  MODEL_QUOTA: "Today's AI model limit is used up. Try again tomorrow.",
  MODEL_RATE_LIMITED: "The AI model is busy. Wait a minute and try again.",
  MODEL_BUDGET_UNREADABLE: "The model usage count could not be read. Try again later.",
  LIMIT_CALLS: "This check took too many steps and was stopped.",
  LIMIT_TOKENS: "This check used too much text and was stopped.",
  LIMIT_COST: "This check would have cost too much and was stopped.",
  LIMIT_TIME: "This check took too long and was stopped.",
  NO_RECORDING:
    "This demo replays recorded answers, and none matches this request. Run the API with --live to check it.",
  INTERNAL: "Something went wrong on our side.",
};

// a redraft that could not run: the reader's note, not their request, has no recording
const REDRAFT: Record<string, string> = {
  NO_RECORDING: "This demo can't redraft that note. Try running live.",
};

export function reasonMessage(code: string, uncoveredState?: string | null): string {
  if (code === "OUT_OF_COVERAGE") {
    return `${uncoveredState || "That area"} isn't covered yet. This version covers ${COVERED}.`;
  }
  return MESSAGES[code] ?? "The check could not be completed.";
}

/** The run is back at review with the draft it had (ADR-0022). */
export function redraftMessage(code: string): string {
  return `Your draft is unchanged. ${REDRAFT[code] ?? reasonMessage(code)}`;
}

function wait(header: string | null): string {
  const seconds = Number(header);
  if (!header || !Number.isFinite(seconds) || seconds <= 0) return "Try again later.";
  const [size, unit] =
    seconds < 60 ? [1, "second"] : seconds < 3600 ? [60, "minute"] : [3600, "hour"];
  const count = Math.ceil(seconds / size);
  return `Try again in ${count} ${unit}${count === 1 ? "" : "s"}.`;
}

/** Why public mode would not take an area (AC-129), or null for any other code. */
export function areaMessage(
  code: string,
  uncoveredState: string | null,
  candidates: string[],
): string | null {
  if (code === "OUT_OF_COVERAGE") return reasonMessage(code, uncoveredState);
  if (code === "AMBIGUOUS_AREA") {
    const which = candidates.length ? `: ${candidates.join(", ")}` : "";
    return `More than one suburb has that name${which}. Enter the full name or the 4-digit postcode.`;
  }
  if (code === "INVALID_INPUT") return "Enter a suburb name or a 4-digit postcode.";
  return null;
}

/** A request the API or the proxy refused. `fallback` says what was being tried. */
export function refusalMessage(code: string, retryAfter: string | null, fallback: string): string {
  switch (code) {
    case "RATE_LIMITED":
      return `You've reached the hourly limit for checks. ${wait(retryAfter)}`;
    case "SERVER_BUSY":
    case "TOO_MANY_STREAMS":
      return `The server is busy. ${wait(retryAfter)}`;
    case "RUN_ACTIVE":
      return `A check from your network is still running. ${wait(retryAfter)}`;
    case "TOO_MANY_REQUESTS":
      return `Too many requests. ${wait(retryAfter)}`;
    case "SPEND_LIMIT":
      return `Today's spending limit is reached. ${wait(retryAfter)}`;
    case "MODEL_QUOTA":
      return reasonMessage(code);
    case "API_DOWN":
      return "The service can't be reached. Check that it is running, then try again.";
    case "DB_UNAVAILABLE":
      return "The data service is unavailable. Try again shortly.";
    case "STALE_DRAFT":
      return "The draft changed since you read it, so nothing was decided. Here is the latest one.";
    case "BUSY":
      return "This check is still being worked on. Try again in a moment.";
    case "REVISE_LIMIT":
      return "No more changes can be requested. Approve or reject this draft.";
    default:
      return fallback;
  }
}
