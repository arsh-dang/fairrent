"use client";

import { WRAP } from "@/lib/gutter";

// back to the form, ready to type: the first field of the one form on the page
function toForm() {
  const first = document.querySelector<HTMLInputElement>("#check input");
  first?.scrollIntoView({ block: "center" });
  first?.focus({ preventScroll: true });
}

export function CallToAction() {
  return (
    <section aria-labelledby="cta-title" className={WRAP}>
      <div className="flex flex-col items-start gap-lg rounded-panel bg-ink p-xl text-on-ink md:flex-row md:items-center md:justify-between md:p-broad">
        <div>
          <h2 id="cta-title" className="text-heading">
            Check a rent before you sign
          </h2>
          <p className="mt-base text-on-ink-muted">Free, and nothing to sign up for.</p>
        </div>
        <button type="button" onClick={toForm} className="inline-flex h-control shrink-0 items-center rounded-pill bg-primary px-lg text-label text-on-primary hover:bg-primary-hover active:bg-primary-active">
          Check rent
        </button>
      </div>
    </section>
  );
}
