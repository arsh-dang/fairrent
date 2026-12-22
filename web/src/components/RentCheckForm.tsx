"use client";

import { type FormEvent, useId, useRef, useState } from "react";

import { DemoNote } from "@/components/DemoNote";
import { Notice } from "@/components/Notice";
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
  "group flex min-h-pill flex-col justify-center rounded-pill px-md md:px-sm lg:px-md hover:bg-surface-soft focus-within:bg-selected-tint focus-within:hover:bg-selected-tint has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary";
const INPUT =
  "min-h-touch bg-transparent text-body text-ink placeholder:text-ink-muted focus-visible:shadow-none focus-visible:outline-none";

export function RentCheckForm({ onStarted }: { onStarted: (runId: string) => void }) {
  const id = useId();
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState<Errors>({});
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const [sending, setSending] = useState(false);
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
    const started = await startRun(request, attempt.current.key);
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
    <form method="post" noValidate onSubmit={submit} aria-busy={sending} className="mt-xxl">
      <div className="flex flex-col gap-xxs rounded-card border border-border-control bg-canvas shadow-raised max-md:p-base md:p-xxs md:flex-row md:items-center md:rounded-pill md:pr-base">
        <div className={`${SEGMENT} md:flex-1 lg:min-w-area`}>
          {label("area_text", "Area")}
          <input
            {...control("area_text")}
            autoComplete="off"
            placeholder="Suburb or postcode"
          />
        </div>
        <div className={`${SEGMENT} md:shrink-0`}>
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
        <div className={`${SEGMENT} md:shrink-0`}>
          {label("dwelling_type", "Type")}
          <select {...control("dwelling_type")}>
            <option value="">Choose</option>
            <option value="house">House</option>
            <option value="unit">Unit or apartment</option>
            <option value="other">Other</option>
          </select>
        </div>
        <div className={`${SEGMENT} min-w-touch`}>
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
          className="flex h-control w-full shrink-0 items-center justify-center gap-base rounded-pill bg-primary text-label text-on-primary hover:bg-primary-hover active:bg-primary-active disabled:bg-primary-disabled disabled:text-on-primary-disabled md:w-control lg:w-auto lg:px-lg"
        >
          <svg aria-hidden="true" viewBox="0 0 16 16" width="20" height="20">
            <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="2" />
            <path d="M10.5 10.5 14 14" fill="none" stroke="currentColor" strokeWidth="2" />
          </svg>
          <span className="sr-only lg:not-sr-only">Check rent</span>
        </button>
      </div>
      <div className="mt-lg flex flex-wrap items-center gap-md">
      <button
        type="button"
        onClick={fillExample}
        className="inline-flex min-h-touch items-center rounded-pill bg-surface-soft px-md text-left text-label text-ink hover:underline"
      >
        Try an example: 2-bed unit in 2300 at $650 a week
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
            <p className="text-ink-muted">Starting the check…</p>
            <div aria-hidden="true" className="mt-base h-control rounded-card bg-surface-soft" />
          </div>
        )}
      </div>
      {refusal && <Notice code={refusal.code} message={refusal.message} />}
    </form>
  );
}
