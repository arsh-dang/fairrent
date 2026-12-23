"use client";

import { usePublic } from "@/components/PublicMode";

const PROOFS = [
  ["Real leases", "NSW rental bond records, not advertised prices"],
  ["Maths in code", "The AI model never works out a number"],
  ["You approve", "Every report is a draft until you say so"],
] as const;

const NO_MODEL = [
  "Maths in code",
  "No AI model reads your check; code works out every figure",
] as const;

export function ProofStrip() {
  const isPublic = usePublic();
  const proofs = isPublic ? [PROOFS[0], NO_MODEL, PROOFS[2]] : PROOFS;
  return (
    <section aria-label="Why trust it">
      <ul className="grid gap-lg border-b border-hairline py-roomy md:grid-cols-3">
        {proofs.map(([title, text]) => (
          <li key={title}>
            <p className="text-subhead">{title}</p>
            <p className="text-ink-muted">{text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
