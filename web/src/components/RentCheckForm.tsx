"use client";

import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { DemoNote } from "@/components/DemoNote";
import { Notice } from "@/components/Notice";
import { usePublic } from "@/components/PublicMode";
import { StateCard } from "@/components/StateCard";
import { ExampleMeanwhile } from "@/components/RecordedExample";
import {
  check,
  type Errors,
  FIELDS,
  type Field,
  PROBLEMS,
  type Refusal,
  startRun,
  type Values,
} from "@/lib/ask";
import { OUTLINE } from "@/lib/styles";
import { unreachable, WAKING, whileWaking } from "@/lib/waking";

const EMPTY: Values = {
  area_text: "",
  bedrooms: "",
  dwelling_type: "",
  asking_weekly_rent_aud: "",
};

const EXAMPLE: Values = {
  area_text: "2300",
  bedrooms: "2",
  dwelling_type: "unit",
  asking_weekly_rent_aud: "650",
};

// the ring goes round the whole segment: round the input alone it would cut through the label
const SEGMENT =
  "group flex min-h-pill min-w-0 flex-col justify-center border-b border-hairline px-md md:odd:border-r wide:shrink-0 wide:first:rounded-l-pill wide:border-r wide:border-b-0 wide:px-base wide:first:shrink wide:first:grow hover:bg-surface-soft focus-within:bg-selected-tint focus-within:hover:bg-selected-tint has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary";
const INPUT =
  "min-h-touch bg-transparent wide:text-caption text-body text-ink placeholder:text-ink-muted focus-visible:shadow-none focus-visible:outline-none";

export function RentCheckForm({ onStarted }: { onStarted: (runId: string) => void }) {
  const id = useId();
  const isPublic = usePublic();
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState<Errors>({});
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const [sending, setSending] = useState(false);
  const [waking, setWaking] = useState(false);
  const left = useRef<AbortController | null>(null); // stops the retries with the form
  useEffect(() => () => left.current?.abort(), []);
  const inputs = useRef<Partial<Record<Field, HTMLInputElement | HTMLSelectElement | null>>>({});
  const busy = useRef(false); // state lags a second submit in the same tick
  const attempt = useRef<{ values: string; key: string } | null>(null);

  function mark(found: Errors) {
    setErrors(found);
    const first = FIELDS.find((name) => found[name]);
    if (first) inputs.current[first]?.focus();
  }

  // fills only: nothing is sent until the button is pressed, and nothing goes in the URL
  function fillExample() {
    setValues(EXAMPLE);
    setErrors({});
    setRefusal(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy.current) return;
    setRefusal(null);
    const { errors: found, request } = check(values);
    mark(found);
    if (!request) return;
    // the same values retried keep their key, so a lost answer never starts a second run
    const same = JSON.stringify(request);
    if (attempt.current?.values !== same) {
      attempt.current = { values: same, key: crypto.randomUUID() };
    }
    busy.current = true;
    setSending(true);
    const { key } = attempt.current;
    const ask = (signal?: AbortSignal) => startRun(request, key, isPublic, signal);
    left.current = new AbortController();
    const { signal } = left.current;
    let started = isPublic
      ? await whileWaking(
          ask,
          (answer) => "refusal" in answer && answer.refusal.code === "API_DOWN",
          setWaking,
          signal,
        )
      : await ask();
    if (signal.aborted) return;
    if (isPublic && "refusal" in started) {
      const { refusal: no } = started;
      started = { refusal: { ...no, message: unreachable(no.code, no.message) } };
    }
    busy.current = false;
    setSending(false);
    if ("runId" in started) return onStarted(started.runId);
    setRefusal(started.refusal);
    mark(Object.fromEntries(started.refusal.fields.map((name) => [name, PROBLEMS[name]])));
  }

  const control = (name: Field) => ({
    id: `${id}-${name}`,
    value: values[name],
    className: `${INPUT} w-full`,
    "aria-invalid": errors[name] ? true : undefined,
    "aria-describedby":
      [
        name === "asking_weekly_rent_aud" && `${id}-rent-unit`,
        errors[name] && `${id}-${name}-error`,
      ]
        .filter(Boolean)
        .join(" ") || undefined,
    ref: (element: HTMLInputElement | HTMLSelectElement | null) => {
      inputs.current[name] = element;
    },
    onChange: (event: { target: { value: string } }) => {
      setValues((old) => ({ ...old, [name]: event.target.value }));
      setErrors((old) => ({ ...old, [name]: undefined }));
    },
  });
  const label = (name: Field, text: string) => (
    <label htmlFor={`${id}-${name}`} className="text-label text-ink-muted group-hover:text-ink group-focus-within:text-ink">
      {text}
    </label>
  );

  return (
    // no field has a name and the method is post: before the script loads, nothing is sent
    <form id="check" method="post" noValidate onSubmit={submit} aria-busy={sending} className="mt-xl">
      <div className="grid grid-cols-1 gap-xxs rounded-feature border border-border-control bg-canvas p-base shadow-raised md:grid-cols-2 wide:flex wide:items-center wide:rounded-pill">
        <div className={SEGMENT}>
          {label("area_text", "Area")}
          <input
            {...control("area_text")}
            autoComplete="off"
            placeholder="Suburb or postcode"
          />
        </div>
        <div className={SEGMENT}>
          {label("bedrooms", "Bedrooms")}
          <select {...control("bedrooms")}>
            <option value="">Choose</option>
            <option value="0">Studio</option>
            {[1, 2, 3, 4, 5, 6].map((count) => (
              <option key={count} value={count}>
                {count}
              </option>
            ))}
          </select>
        </div>
        <div className={SEGMENT}>
          {label("dwelling_type", "Type")}
          <select {...control("dwelling_type")}>
            <option value="">Choose</option>
            <option value="house">House</option>
            <option value="unit">Unit</option>
            <option value="other">Other</option>
          </select>
        </div>
        <div className={SEGMENT}>
          {label("asking_weekly_rent_aud", "Weekly rent")}
          <div className="flex items-center gap-xxs">
            <span aria-hidden="true" className="text-ink-muted">
              $
            </span>
            {/* sized in characters, so the units beside it cannot squeeze the figure out of sight */}
            <input
              {...control("asking_weekly_rent_aud")}
              size={4}
              inputMode="numeric"
              autoComplete="off"
              className={`${INPUT} w-auto grow`}
            />
            <span aria-hidden="true" className="text-ink-muted">
              /week
            </span>
            <span id={`${id}-rent-unit`} className="sr-only">
              in dollars per week
            </span>
          </div>
        </div>
        <button
          type="submit"
          disabled={sending}
          className="col-span-full mt-xxs flex h-control w-full wide:mt-[0px] wide:ml-base wide:w-auto wide:shrink-0 wide:px-md items-center justify-center gap-base rounded-pill bg-primary text-label text-on-primary hover:bg-primary-hover active:bg-primary-active disabled:bg-primary-disabled disabled:text-on-primary-disabled"
        >
          <svg aria-hidden="true" viewBox="0 0 16 16" width="20" height="20" className="wide:hidden">
            <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="2" />
            <path d="M10.5 10.5 14 14" fill="none" stroke="currentColor" strokeWidth="2" />
          </svg>
          <span>Check rent</span>
        </button>
      </div>
      <div className="mt-md flex flex-wrap items-center gap-sm">
      <button
        type="button"
        onClick={fillExample}
        className="inline-flex min-h-touch items-center rounded-pill border border-hairline bg-canvas px-md text-left text-label text-ink hover:underline"
      >
        Try: 2-bed unit in 2300 at $650
      </button>
        <DemoNote />
      </div>
      {FIELDS.map(
        (name) =>
          errors[name] && (
            <p key={name} id={`${id}-${name}-error`} className="mt-base text-caption text-error-ink">
              {errors[name]}
            </p>
          ),
      )}
      {/* always present, so that what appears in it is read out */}
      <div aria-live="polite">
        {sending && (
          <div className="mt-md">
            <p className="text-ink-muted">{waking ? WAKING : "Starting the check…"}</p>
            <div aria-hidden="true" className="mt-base h-control rounded-card bg-surface-soft" />
          </div>
        )}
      </div>
      {refusal?.runId ? (
        <StateCard card={{ label: refusal.message, icon: "clock" }} role="alert">
          <button type="button" onClick={() => onStarted(refusal.runId!)} className={`mt-md ${OUTLINE}`}>
            View
          </button>
        </StateCard>
      ) : (
        refusal && <Notice code={refusal.code} message={refusal.message} />
      )}
      {isPublic && refusal?.code === "API_DOWN" && <ExampleMeanwhile />}
    </form>
  );
}
