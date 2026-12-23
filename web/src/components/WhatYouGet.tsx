"use client";

// What a report holds, beside a preview made of the hero card's made-up home. No real places.
import { Icon, ICON_TILE } from "@/components/Icon";
import { usePublic } from "@/components/PublicMode";
import { WRAP } from "@/lib/gutter";
import sample from "@/lib/sample.json";

const POINTS = [
  ["A clear verdict", "Below, about or above typical, with a warning when a rent looks too good to be true.", "M12 3a9 9 0 100 18 9 9 0 000-18M12 7v5l3 2"],
  ["Cheaper areas nearby", "Neighbouring postcodes with lower medians, named by suburb.", "M12 21s-7-6.500-7-12a7 7 0 0114 0c0 5.500-7 12-7 12zM12 6.500a2.500 2.500 0 100 5 2.500 2.500 0 000-5"],
  ["Negotiation points", "When the rent is above typical, short talking points, checked before you see them.", "M4 5h16v11H8l-4 4z"],
] as const;

export function WhatYouGet() {
  const isPublic = usePublic();
  // negotiation points are written by a model, which public mode does not have (AC-134)
  const points = isPublic ? POINTS.filter(([title]) => title !== "Negotiation points") : POINTS;
  return (
    <section aria-labelledby="get-title" className={`${WRAP} grid gap-section pb-section split:grid-cols-2 split:items-center md:pb-chapter`}>
      <div>
        <h2 id="get-title" className="text-heading">
          What you get
        </h2>
        <p className="mt-sm text-intro text-ink-muted">
          A short report you can take into a conversation with the agent or landlord.
        </p>
        <ul className="mt-lg">
          {points.map(([title, text, icon]) => (
            <li key={title} className="flex gap-md border-b border-hairline py-md last:border-b-0">
              <span className={ICON_TILE}>
                <Icon d={icon} />
              </span>
              <div>
                <h3 className="text-subtitle">{title}</h3>
                <p className="mt-xxs text-ink-muted">{text}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
      <div className="rounded-mini bg-hero-tint p-lg md:p-xl">
        <div className="rounded-feature bg-canvas p-snug shadow-raised">
          <h3 className="text-tag text-ink-muted uppercase">Cheaper areas nearby</h3>
          <p className="mt-xxs text-micro text-ink-muted">
            Made-up figures, for the {sample.subject} in the example above.
          </p>
          <ul>
            {sample.cheaper.map(({ area, median, below }) => (
              <li key={area} className="flex justify-between gap-md border-b border-hairline py-sm">
                <span>{area}</span>
                <span className="text-right">
                  <span className="block text-subtitle">{median}</span>
                  <span className="block text-caption text-ink-muted">{below}</span>
                </span>
              </li>
            ))}
          </ul>
          {!isPublic && (
            <div className="mt-md rounded-card bg-surface-soft p-md text-caption">
              <p className="text-label">Negotiation points</p>
              <p className="mt-xxs text-ink-muted">
                Ask for a reduction based on how the rent compares with recent leases.
              </p>
              <p className="mt-xxs text-ink-muted">Compare it with the cheaper areas listed above.</p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
