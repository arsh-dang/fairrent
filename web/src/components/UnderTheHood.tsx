"use client";

import { usePublic } from "@/components/PublicMode";
import coverage from "@/lib/coverage.json";
import { WRAP } from "@/lib/gutter";

// written out here, not by the browser's locale, so server and browser say the same
const MONTHS = "January February March April May June July August September October November December".split(" ");
const month = (value: string) => `${MONTHS[Number(value.slice(5)) - 1]} ${value.slice(0, 4)}`;

const FIGURES = [
  [coverage.records.toLocaleString("en-AU"), "lease records in the last 24 months"],
  [String(coverage.postcodes), "NSW postcodes with data"],
  [month(coverage.latest), "latest month of data"],
] as const;

// the MCP tools (src/fairrent/mcp/server.py), in plain words
const TOOLS = [
  ["Rent statistics", "Count and median for an area, with the typical range when there are enough leases."],
  ["Compare a rent", "How your figure sits against similar homes."],
  ["Nearby areas", "Neighbouring postcodes with data."],
] as const;

export function UnderTheHood() {
  const isPublic = usePublic();
  return (
    <section id="how" aria-labelledby="how-title" className={`${WRAP} py-section md:py-chapter`}>
      <h2 id="how-title" className="text-heading">
        Under the hood
      </h2>
      <p className="mt-sm max-w-sample text-intro text-ink-muted">Real lease records, worked out in code.</p>
      <dl className="mt-xl grid gap-lg md:grid-cols-3">
        {FIGURES.map(([figure, words]) => (
          <div key={words} className="flex flex-col-reverse justify-end">
            <dt className="text-ink-muted">{words}</dt>
            <dd className="text-display tabular-nums">{figure}</dd>
          </div>
        ))}
      </dl>
      {coverage.months < 24 && (
        <p className="mt-sm text-caption text-ink-muted">
          {24 - coverage.months} of those 24 months {coverage.months === 23 ? "has" : "have"} no records.
        </p>
      )}
      <h3 className="mt-xxl text-title">Three tools the agent can use</h3>
      <ul className="mt-md grid gap-lg md:grid-cols-3">
        {TOOLS.map(([name, does]) => (
          <li key={name} className="rounded-feature border border-hairline p-snug">
            <p className="text-subtitle">{name}</p>
            <p className="mt-xxs text-ink-muted">{does}</p>
          </li>
        ))}
      </ul>
      <p className="mt-xl max-w-sample">
        <strong>Every figure is computed in code.</strong> Nothing is estimated by a model.
      </p>
      <p className="mt-sm max-w-sample">
        <strong>You approve.</strong> Read the draft, then approve or reject it.
        {!isPublic && " When run locally, you can also ask for changes."}
      </p>
    </section>
  );
}
