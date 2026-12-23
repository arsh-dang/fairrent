// Reading what the proxy answers (SPEC 14). Nothing from a response is shown as it is.

export type Refused = {
  code: string;
  retryAfter: string | null;
  fields: string[];
  uncoveredState: string | null;
  /** suburb names from the server's own list */
  candidates: string[];
};

const CODE = /^[A-Z_]{1,40}$/;

export async function readJson(answer: Response): Promise<Record<string, unknown>> {
  const body: unknown = await answer.json().catch(() => null);
  return body !== null && typeof body === "object" ? (body as Record<string, unknown>) : {};
}

export function refused(
  answer: Response,
  body: Record<string, unknown>,
  hosted = false,
): Refused {
  const error = (body.error ?? {}) as Record<string, unknown>;
  // public mode: none of our errors and one of these is the host answering for a machine that is
  // not there (AC-136)
  const unnamed = hosted && [502, 503, 504].includes(answer.status) ? "API_DOWN" : "INTERNAL";
  return {
    code: typeof error.code === "string" && CODE.test(error.code) ? error.code : unnamed,
    retryAfter: answer.headers.get("retry-after"),
    fields: Array.isArray(error.fields) ? error.fields.map(String) : [],
    uncoveredState: typeof error.uncovered_state === "string" ? error.uncovered_state : null,
    candidates: Array.isArray(error.candidates) ? error.candidates.slice(0, 10).map(String) : [],
  };
}
