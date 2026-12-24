// The Ask form's values: what is valid, and starting a run (SPEC AC-100, AC-102). The bounds
// mirror the API's `FormRequest`; the API checks them again and is the one that counts.
import { readJson, refused } from "@/lib/api";
import { areaMessage, refusalMessage } from "@/lib/messages";
import { isRunId } from "@/lib/runId";

export const FIELDS = [
  "area_text",
  "bedrooms",
  "dwelling_type",
  "asking_weekly_rent_aud",
] as const;
export type Field = (typeof FIELDS)[number];
export type Values = Record<Field, string>;
export type Errors = Partial<Record<Field, string>>;
export type RentRequest = {
  area_text: string;
  bedrooms: number;
  dwelling_type: string;
  asking_weekly_rent_aud: number;
};

const AREA = /^[A-Za-z0-9 .'()-]*[A-Za-z0-9][A-Za-z0-9 .'()-]*$/;
export const AREA_MAX = 80;

export const PROBLEMS: Record<Field, string> = {
  area_text: "Area: enter a suburb name or a 4-digit postcode.",
  bedrooms: "Bedrooms: choose how many.",
  dwelling_type: "Type: choose the kind of home.",
  asking_weekly_rent_aud: "Weekly rent: enter whole dollars from 50 to 5000, digits only.",
};

export function check(values: Values): { errors: Errors; request: RentRequest | null } {
  const area = values.area_text.trim();
  const rent = /^\d{1,5}$/.test(values.asking_weekly_rent_aud.trim())
    ? Number(values.asking_weekly_rent_aud)
    : Number.NaN;
  const ok: Record<Field, boolean> = {
    area_text: area.length <= AREA_MAX && AREA.test(area),
    bedrooms: /^[0-6]$/.test(values.bedrooms),
    dwelling_type: ["house", "unit", "other"].includes(values.dwelling_type),
    asking_weekly_rent_aud: rent >= 50 && rent <= 5000,
  };
  const errors: Errors = {};
  for (const name of FIELDS) if (!ok[name]) errors[name] = PROBLEMS[name];
  if (Object.keys(errors).length) return { errors, request: null };
  return {
    errors,
    request: {
      area_text: area,
      bedrooms: Number(values.bedrooms),
      dwelling_type: values.dwelling_type,
      asking_weekly_rent_aud: rent,
    },
  };
}

// `runId`: the visitor's own check that is still running (AC-142)
export type Refusal = { code: string; message: string; fields: Field[]; runId?: string };
export type Started = { runId: string } | { refusal: Refusal };

const NOT_STARTED = "The check could not be started. Try again.";

function refusal(code: string, retryAfter: string | null = null, named: string[] = []): Started {
  const fields = FIELDS.filter((name) => named.includes(name));
  const message =
    code === "INVALID" && fields.length
      ? "Check the marked values."
      : refusalMessage(code, retryAfter, NOT_STARTED);
  return { refusal: { code, message, fields } };
}

export async function startRun(
  request: RentRequest,
  key: string,
  isPublic = false,
  signal?: AbortSignal,
): Promise<Started> {
  let answer: Response;
  try {
    answer = await fetch("/api/runs", {
      method: "POST",
      signal,
      headers: { "content-type": "application/json", "idempotency-key": key },
      // public mode takes the form's values and nothing else (AC-128)
      body: JSON.stringify(isPublic ? { request } : { request, synthetic: true }),
    });
  } catch {
    return refusal("API_DOWN");
  }
  const body = await readJson(answer);
  if (answer.ok && isRunId(body.run_id)) return { runId: body.run_id };
  const { code, retryAfter, fields, uncoveredState, candidates, runId } = refused(
    answer,
    body,
    isPublic,
  );
  if (code === "RUN_ACTIVE" && runId) {
    return { refusal: { code, message: "You already have a check running", fields: [], runId } };
  }
  const area = areaMessage(code, uncoveredState, candidates);
  if (area) return { refusal: { code, message: area, fields: ["area_text"] } };
  return refusal(code, retryAfter, fields);
}
