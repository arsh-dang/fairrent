import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { publicMode } from "@/lib/guard";
import { GUTTER } from "@/lib/gutter";

export const metadata: Metadata = { title: "Privacy - FairRent" };

// SPEC 15, AC-134. Every sentence here is a claim about the running code: change both together.
const NOTES = [
  [
    "What is collected",
    "The suburb or postcode, bedrooms, type of home and weekly rent you send, one cookie that lets you (and nobody else) read your own report, and a scrambled form of your network address, used only to limit how often one address can ask. The address itself is also held in memory for about a minute, to count requests, and is not written down.",
  ],
  [
    "Who holds it",
    "The site runs on Fly.io and its database is at Neon, in Sydney. Both hold this data. Fly.io, which your connection goes to, also sees your network address.",
  ],
  ["AI", "No AI model reads your check. Code works out every figure and writes the report."],
  [
    "How long",
    "A check can't be read after 24 hours, and it is deleted at the next clean-up: when the server starts, and hourly while it is running. The database host keeps a restore history of about 6 hours, so what was deleted can still be recovered from it for about that long afterwards.",
  ],
  ["Please", "Don't enter personal details. There is no account and nothing to sign up for."],
  [
    "Not advice",
    "A report is general information about recent rents. It is not legal or financial advice.",
  ],
] as const;

export default function Privacy() {
  if (!publicMode()) notFound();
  return (
    <main className={`w-full flex-1 py-section ${GUTTER}`}>
      <div className="mx-auto max-w-report">
        <h1 className="text-display">Privacy</h1>
        {NOTES.map(([title, said]) => (
          <section key={title} className="mt-xl">
            <h2 className="text-title">{title}</h2>
            <p className="mt-base">{said}</p>
          </section>
        ))}
      </div>
    </main>
  );
}
