// Reading one run through the proxy: its state, and the steps as they happen (SPEC 14, AC-103).
import { readJson, refused } from "@/lib/api";
import { refusalMessage } from "@/lib/messages";

export type View = {
  subject: string;
  asking: string;
  basis_label: string;
  records: string | null;
  median: string | null;
  gap: string | null;
  verdict: "below" | "within" | "above" | "unusually_low" | null;
  verdict_text: string;
  percentile: string | null;
  fair_range: string | null;
  nearby_cheaper: { area: string; median: string; cheaper_by: string }[];
  nearby_compared: boolean;
  nearby_baseline?: string | null;
  nearby_shown?: boolean; // absent in older stored views: shown
  sections: { title: string; lines: string[] }[];
  caveats: string[];
  sources: string[];
  range?: Range | null; // absent in older stored views
};

export type Range = {
  label: string;
  text: string;
  low: string;
  high: string;
  median: string;
  asking: string;
  low_at: number;
  high_at: number;
  median_at: number;
  asking_at: number;
};

export type Run = {
  status: string;
  reason_code: string | null;
  /** set when the last redraft failed and this is still the draft from before it */
  redraft_error?: string | null;
  missing: string[];
  uncovered_state?: string | null;
  draft: string | null;
  draft_version: number | null;
  revisions_left: number | null;
  view: View | null;
  report: string | null;
  approval_stamp: string | null;
};

/** One event: where the run is, and the facts code built about it so far (AC-121). */
export type Progress = {
  status: string;
  step: string | null;
  subject?: string | null;
  asking?: string | null;
  /** individual leases found; null for median data and before the data step ends */
  records?: number | null;
  widening?: "months" | "areas" | null;
  range?: Range | null;
  rewriting?: boolean;
  checks?: { figures: boolean; verdict: boolean; points: boolean } | null;
};
export type Problem = { code: string; message: string };
export type Read = { run: Run } | { problem: Problem };

// an event is under 1 KB; more than this with no end is not our API
const MAX_PENDING = 4096;
const NOT_READ = "The check could not be read. Try again.";

const problem = (code: string, retryAfter: string | null = null): Read => ({
  problem: {
    code,
    message:
      code === "NOT_FOUND"
        ? "This check is no longer available."
        : refusalMessage(code, retryAfter, NOT_READ),
  },
});

export async function getRun(
  runId: string,
  signal: AbortSignal,
  isPublic = false,
): Promise<Read> {
  let answer: Response;
  try {
    answer = await fetch(`/api/runs/${runId}`, { signal, cache: "no-store" });
  } catch {
    return problem("API_DOWN");
  }
  const body = await readJson(answer);
  if (answer.ok && typeof body.status === "string") return { run: body as unknown as Run };
  const { code, retryAfter } = refused(answer, body, isPublic);
  return problem(code, retryAfter);
}

/** Reads the event stream to its end. Any failure just ends it: the caller then asks `getRun`. */
export async function watchSteps(
  runId: string,
  onProgress: (progress: Progress) => void,
  signal: AbortSignal,
): Promise<void> {
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  try {
    const answer = await fetch(`/api/runs/${runId}/events`, { signal, cache: "no-store" });
    const isStream = answer.headers.get("content-type")?.startsWith("text/event-stream");
    if (!answer.ok || !isStream || !answer.body) return;
    reader = answer.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      const events = (pending + decoder.decode(value, { stream: true })).split("\n\n");
      pending = events.pop() ?? "";
      for (const event of events) {
        for (const line of event.split("\n")) {
          if (!line.startsWith("data: ")) continue; // heartbeats are comments
          onProgress(JSON.parse(line.slice("data: ".length)) as Progress);
        }
      }
      if (pending.length > MAX_PENDING) return;
    }
  } catch {
    // dropped, aborted or unreadable
  } finally {
    // however reading ends, let the connection (and the API's stream slot) go
    void reader?.cancel().catch(() => {});
  }
}

export type Decision = "approve" | "revise" | "reject";

/** Sends a decision on the draft of this version; the notes go only with `revise`. */
export async function decide(
  runId: string,
  decision: Decision,
  draftVersion: number,
  notes: string,
): Promise<{ accepted: true } | { problem: Problem }> {
  let answer: Response;
  try {
    answer = await fetch(`/api/runs/${runId}/decision`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        decision,
        draft_version: draftVersion,
        ...(decision === "revise" ? { notes } : {}),
      }),
    });
  } catch {
    return refusedDecision("API_DOWN");
  }
  if (answer.ok) return { accepted: true };
  const { code, retryAfter, fields } = refused(answer, await readJson(answer));
  if (code === "INVALID" && fields.includes("notes")) return refusedDecision("NOTES_BLANK");
  return refusedDecision(code, retryAfter);
}

/** Replies that do not prove the decision was refused: it may have been saved first. */
export const UNCONFIRMED = ["API_DOWN", "DB_UNAVAILABLE", "INTERNAL"];

const refusedDecision = (code: string, retryAfter: string | null = null) => ({
  problem: {
    code,
    message: UNCONFIRMED.includes(code)
      ? "We couldn't confirm your decision: it may not have been recorded. Check how the report stands before trying again."
      : refusalMessage(code, retryAfter, "Your decision was not recorded. Try again."),
  },
});
