// Reading what the proxy answers (SPEC 14). Nothing from a response is shown as it is.

export type Refused = { code: string; retryAfter: string | null; fields: string[] };

const CODE = /^[A-Z_]{1,40}$/;

export async function readJson(answer: Response): Promise<Record<string, unknown>> {
  const body: unknown = await answer.json().catch(() => null);
  return body !== null && typeof body === "object" ? (body as Record<string, unknown>) : {};
}

export function refused(answer: Response, body: Record<string, unknown>): Refused {
  const error = (body.error ?? {}) as { code?: unknown; fields?: unknown };
  return {
    code: typeof error.code === "string" && CODE.test(error.code) ? error.code : "INTERNAL",
    retryAfter: answer.headers.get("retry-after"),
    fields: Array.isArray(error.fields) ? error.fields.map(String) : [],
  };
}
